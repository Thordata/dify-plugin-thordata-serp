"""Validate fixed Web Scraper products, cache public schemas, and handle temporary failures."""

import json
import math
import re
import threading
import time
from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

import requests

from .json_safety import validate_json_tree
from .web_scraper_response import WebScraperError, business_error

SCHEMA_BASE_URL = "https://api.thordata.com/web-scraper/schema"
MAX_INTEGER = 9007199254740991
SNAPSHOT_PATH = Path(__file__).with_name("web-scraper-schema.snapshot.json")
_PRODUCT_DEFINITIONS = (
    ("linkedin_company_information_by-url", "linkedin_company", "linkedin.com"),
    ("linkedin_job_listings_information_by-job-url", "linkedin_job", "linkedin.com"),
    ("youtube_video-post_by-keyword", "youtube_keyword", "youtube.com"),
    ("facebook_profile_by-profiles-url", "facebook_profile", "facebook.com"),
    ("youtube_video-post_by-explore", "youtube_explore", "youtube.com"),
    ("twitter_profile_by-profileurl", "twitter_profile", "x.com"),
    ("amazon_product_by-category-url", "amazon_category", "amazon.com"),
)
_FIELDS = {
    "linkedin_company_information_by-url": {"url": ("string", True)},
    "linkedin_job_listings_information_by-job-url": {"job_url": ("string", True)},
    "youtube_video-post_by-keyword": {
        "keyword": ("string", True),
        "num_of_posts": ("string", False),
    },
    "facebook_profile_by-profiles-url": {"url": ("string", True)},
    "youtube_video-post_by-explore": {"url": ("string", True), "all_tabs": ("options", False)},
    "twitter_profile_by-profileurl": {"url": ("string", True)},
    "amazon_product_by-category-url": {
        "url": ("string", True),
        "page_turning": ("number", True),
        "sort_by": ("options", False),
    },
}
PRODUCTS: dict[str, dict[str, Any]] = {
    spider_id: {"tool_name": f"web_scraper_{tool}", "spider_name": host, "fields": []}
    for spider_id, tool, host in _PRODUCT_DEFINITIONS
}


class WebScraperSchemaTemporaryError(WebScraperError):
    """A temporary public-schema transport failure without the raw response."""

    def __init__(self, service_code: int | None = None) -> None:
        super().__init__("schema_unavailable", "schema", service_code=service_code)


def _error(code: str, spider_id: str | None = None) -> WebScraperError:
    return WebScraperError(code, "schema", spider_id=spider_id)


def _product(spider_id: str) -> dict[str, Any]:
    if not isinstance(spider_id, str) or spider_id not in PRODUCTS:
        raise _error("product_unavailable")
    return PRODUCTS[spider_id]


def _temporary_code(code: Any) -> bool:
    if type(code) is str and re.fullmatch(r"[0-9]{3}", code):
        code = int(code)
    return type(code) is int and (code in (408, 429) or 500 <= code <= 599)


def _document(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise _error("schema_invalid")
    invalid = False
    try:
        validate_json_tree(payload)
    except (ValueError, TypeError, RecursionError):
        invalid = True
    if invalid:
        raise _error("schema_invalid")
    if "code" not in payload:
        raise _error("schema_invalid")
    if "code" in payload:
        code = payload["code"]
        if _temporary_code(code):
            raise WebScraperSchemaTemporaryError(int(code))
        if type(code) not in (int, str) or code not in (0, "0"):
            if code in (404, 410, "404", "410"):
                raise _error("product_unavailable")
            raise WebScraperError(
                business_error(code, "schema_invalid"), "schema", service_code=code
            )
    document = payload.get("data")
    if not isinstance(document, dict):
        raise _error("schema_invalid")
    if document.get("schema_version") != "1" or document.get("resource") != "web_scraper":
        raise _error("schema_invalid")
    return document


def _validate_identity(item: dict[str, Any], spider_id: str) -> None:
    if (
        item.get("spider_name") != _product(spider_id)["spider_name"]
        or item.get("product_type") != "text"
        or item.get("execution_path") != "/builder"
    ):
        raise _error("schema_invalid", spider_id)


def normalize_operations(payload: Any) -> frozenset[str]:
    """Validate the catalog and return only the seven installed products."""
    operations = _document(payload).get("operations")
    if not isinstance(operations, list):
        raise _error("schema_invalid")
    seen: set[str] = set()
    for operation in operations:
        if not isinstance(operation, dict):
            raise _error("schema_invalid")
        spider_id = operation.get("spider_id")
        if (
            not isinstance(spider_id, str)
            or not spider_id.strip()
            or spider_id in seen
            or operation.get("value") != spider_id
        ):
            raise _error("schema_invalid")
        seen.add(spider_id)
        if spider_id in PRODUCTS:
            _validate_identity(operation, spider_id)
    return frozenset(seen.intersection(PRODUCTS))


def _integer(value: Any) -> int:
    if type(value) is str:
        if not re.fullmatch(r"[0-9]+", value):
            raise ValueError
        # Bound significant digits before converting potentially oversized decimal strings.
        value = value.lstrip("0")
        if not value or len(value) > 16:
            raise ValueError
        value = int(value)
    if type(value) is not int or not 1 <= value <= MAX_INTEGER:
        raise ValueError
    return value


def _value(key: str, value: Any, field: dict[str, Any], *, check_options: bool) -> Any:
    if key in ("page_turning", "num_of_posts"):
        number = _integer(value)
        return str(number) if key == "num_of_posts" else number
    if not isinstance(value, str) or not value.strip():
        raise ValueError
    if key in ("url", "job_url"):
        if any(
            character.isspace() or ord(character) < 32 or ord(character) == 127
            for character in value
        ):
            raise ValueError
        url = urlsplit(value)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or "\\" in value
        ):
            raise ValueError
        _ = url.port
    if key == "all_tabs" and value not in ("true", "flase"):
        raise ValueError
    if (
        check_options
        and field["type"] == "options"
        and value not in [option["value"] for option in field["options"]]
    ):
        raise ValueError
    return value


def normalize_schema(payload: Any, spider_id: str) -> dict[str, Any]:
    """Reject incompatible field layouts while allowing compatible defaults and options."""
    product = _product(spider_id)
    schema = _document(payload)
    if schema.get("spider_id") != spider_id:
        raise _error("schema_invalid", spider_id)
    _validate_identity(schema, spider_id)
    if schema.get("general_parameters", []) != [] or schema.get("validation_rules", []) != []:
        raise _error("schema_invalid", spider_id)
    fields = schema.get("parameters")
    warnings = schema.get("warnings", [])
    if not isinstance(fields, list) or not isinstance(warnings, list):
        raise _error("schema_invalid", spider_id)
    invalid_defaults = set()
    for warning in warnings:
        if (
            not isinstance(warning, dict)
            or not isinstance(warning.get("key"), str)
            or warning["key"] not in _FIELDS[spider_id]
            or not isinstance(warning.get("message"), str)
        ):
            raise _error("schema_invalid", spider_id)
        if "invalid" in warning["message"].lower() and "default" in warning["message"].lower():
            invalid_defaults.add(warning["key"])
    normalized = []
    seen = set()
    for field in fields:
        if not isinstance(field, dict):
            raise _error("schema_invalid", spider_id)
        key = field.get("key")
        if not isinstance(key, str) or key not in _FIELDS[spider_id] or key in seen:
            raise _error("schema_invalid", spider_id)
        seen.add(key)
        expected_type, expected_required = _FIELDS[spider_id][key]
        if (
            field.get("type") != expected_type
            or type(field.get("required")) is not bool
            or field["required"] != expected_required
            or not isinstance(field.get("label"), str)
            or not field["label"].strip()
            or field.get("control")
            != {"string": "input", "number": "number", "options": "select"}[expected_type]
        ):
            raise _error("schema_invalid", spider_id)
        options = field.get("options", [])
        if not isinstance(options, list) or (expected_type == "options" and not options):
            raise _error("schema_invalid", spider_id)
        if expected_type != "options" and options:
            raise _error("schema_invalid", spider_id)
        option_values = set()
        for option in options:
            if (
                not isinstance(option, dict)
                or set(option) != {"label", "value"}
                or not isinstance(option["label"], str)
                or not option["label"].strip()
                or not isinstance(option["value"], str)
                or not option["value"].strip()
                or option["value"] in option_values
            ):
                raise _error("schema_invalid", spider_id)
            if key == "all_tabs" and option["value"] not in ("true", "flase"):
                raise _error("schema_invalid", spider_id)
            option_values.add(option["value"])
        default = None if key in invalid_defaults else field.get("default_value")
        normalized_field = {
            "key": key,
            "label": field["label"],
            "type": expected_type,
            "required": field["required"],
            "default_value": default,
            "options": deepcopy(options),
        }
        if default is not None:
            invalid = False
            try:
                if expected_type == "string" and not isinstance(default, str):
                    raise ValueError
                if expected_type == "number" and type(default) is not int:
                    raise ValueError
                normalized_field["default_value"] = _value(
                    key, default, normalized_field, check_options=True
                )
            except (ValueError, TypeError):
                invalid = True
            if invalid:
                raise _error("schema_invalid", spider_id)
        normalized.append(normalized_field)
    if seen != set(_FIELDS[spider_id]):
        raise _error("schema_invalid", spider_id)
    return {"spider_id": spider_id, "spider_name": product["spider_name"], "parameters": normalized}


def validate_parameters(
    spider_id: str, parameters: Any, schema: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Validate fixed local fields, then use the supplied schema for options and defaults."""
    product = _product(spider_id)
    if not isinstance(parameters, dict) or set(parameters) - set(_FIELDS[spider_id]):
        raise _error("invalid_parameters", spider_id)
    invalid = False
    try:
        validate_json_tree(parameters, max_depth=64)
    except (ValueError, TypeError, RecursionError):
        invalid = True
    if invalid:
        raise _error("invalid_parameters", spider_id)
    if schema is not None and (
        schema.get("spider_id") != spider_id or schema.get("spider_name") != product["spider_name"]
    ):
        raise _error("schema_invalid", spider_id)
    fields = product["fields"] if schema is None else schema["parameters"]
    result = {}
    for field in fields:
        key = field["key"]
        value = parameters.get(key)
        if key not in parameters:
            value = field["default_value"]
            if value is None:
                if field["required"] or _FIELDS[spider_id][key][1]:
                    raise _error("invalid_parameters", spider_id)
                continue
        invalid = False
        try:
            result[key] = _value(key, value, field, check_options=schema is not None)
        except (ValueError, TypeError):
            invalid = True
        if invalid:
            raise _error("invalid_parameters", spider_id)
    return result


def _snapshot(snapshot: Any) -> dict[str, Any]:
    if isinstance(snapshot, Mapping):
        return deepcopy(dict(snapshot))
    try:
        path = SNAPSHOT_PATH if snapshot is None else snapshot
        return json.loads(path.read_text(encoding="utf-8"))
    except (AttributeError, OSError, ValueError, RecursionError):
        pass
    raise _error("schema_invalid")


def _temporary(error: Exception) -> bool:
    if isinstance(
        error, (WebScraperSchemaTemporaryError, requests.Timeout, requests.ConnectionError)
    ):
        return True
    if isinstance(error, requests.HTTPError):
        return error.response is not None and _temporary_code(error.response.status_code)
    return (
        isinstance(error, WebScraperError)
        and error.error_code == "request_failed"
        and _temporary_code(error.service_code)
    )


class WebScraperSchemaRepository:
    """Bound and coalesce refreshes so stale responses cannot restore removed products."""

    def __init__(
        self,
        *,
        ttl: float = 300,
        clock: Callable[[], float] = time.monotonic,
        snapshot: Any = None,
    ) -> None:
        if type(ttl) not in (int, float) or not math.isfinite(ttl) or ttl <= 0:
            raise ValueError("ttl must be a positive finite number")
        self._ttl = ttl
        self._clock = clock
        self._snapshot = snapshot
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[dict[str, Any], float]] = {}
        self._blocked: dict[str, tuple[str, Any]] = {}
        self._generation = 0
        self._failures: dict[str, tuple[int, tuple[str, Any]]] = {}

    @staticmethod
    def _budget(remaining: Callable[[], float] | None) -> float:
        budget = remaining() if remaining is not None else 30.0
        if budget <= 0:
            raise _error("wait_timeout")
        return budget

    def _invalidate(self, spider_ids: Any, error: WebScraperError) -> None:
        for spider_id in spider_ids:
            self._cache.pop(spider_id, None)
            # Store only error categories so tracebacks cannot retain clients or credentials.
            self._blocked[spider_id] = (error.error_code, error.service_code)

    @staticmethod
    def _failure(failure: tuple[str, Any], spider_id: str) -> WebScraperError:
        return WebScraperError(failure[0], "schema", spider_id=spider_id, service_code=failure[1])

    def _fallback(self, spider_id: str) -> dict[str, Any]:
        if spider_id in self._blocked:
            raise self._failure(self._blocked[spider_id], spider_id)
        if spider_id in self._cache:
            return self._cache[spider_id][0]
        snapshot = _snapshot(self._snapshot)
        if spider_id not in normalize_operations(snapshot.get("operations")):
            raise _error("product_unavailable", spider_id)
        parameters = snapshot.get("parameters")
        if not isinstance(parameters, dict):
            raise _error("schema_invalid", spider_id)
        return normalize_schema(parameters.get(spider_id), spider_id)

    def get(
        self,
        spider_id: str,
        fetch: Callable[[str], Any],
        *,
        remaining: Callable[[], float] | None = None,
    ) -> dict[str, Any]:
        _product(spider_id)
        generation = self._generation
        if not self._lock.acquire(timeout=self._budget(remaining)):
            raise _error("wait_timeout", spider_id)
        try:
            self._budget(remaining)
            failure = self._failures.get(spider_id)
            if failure is not None and failure[0] > generation:
                raise self._failure(failure[1], spider_id)
            cached = self._cache.get(spider_id)
            if cached is not None and self._clock() - cached[1] < self._ttl:
                return deepcopy(cached[0])
            catalog_loaded = False
            remote_failure = None
            temporary_failure = False
            try:
                payload = fetch(SCHEMA_BASE_URL + "/operations")
                self._budget(remaining)
                available = normalize_operations(payload)
                self._invalidate(set(PRODUCTS) - available, _error("product_unavailable"))
                catalog_loaded = True
                if spider_id not in available:
                    raise _error("product_unavailable", spider_id)
                payload = fetch(
                    SCHEMA_BASE_URL + "/parameters?" + urlencode({"spider_id": spider_id})
                )
                self._budget(remaining)
                schema = normalize_schema(payload, spider_id)
            except Exception as error:
                temporary_failure = _temporary(error)
                remote_failure = (
                    (error.error_code, error.service_code)
                    if isinstance(error, WebScraperError)
                    else ("schema_invalid", None)
                )
            if remote_failure is not None:
                if temporary_failure:
                    self._budget(remaining)
                    schema = self._fallback(spider_id)
                else:
                    safe_failure = self._failure(remote_failure, spider_id)
                    if safe_failure.error_code != "wait_timeout":
                        self._invalidate([spider_id] if catalog_loaded else PRODUCTS, safe_failure)
                    raise safe_failure
            self._cache[spider_id] = (deepcopy(schema), self._clock())
            self._blocked.pop(spider_id, None)
            self._failures.pop(spider_id, None)
            return deepcopy(schema)
        except WebScraperError as error:
            if error.error_code != "wait_timeout":
                self._generation += 1
                self._failures[spider_id] = (
                    self._generation,
                    (error.error_code, error.service_code),
                )
            raise
        finally:
            self._lock.release()


# Validate the bundled snapshot at import time; fixed fields need no network or mutable cache.
_BUNDLED = _snapshot(None)
if normalize_operations(_BUNDLED["operations"]) != frozenset(PRODUCTS):
    raise _error("schema_invalid")
for _spider_id, _product_value in PRODUCTS.items():
    _product_value["fields"] = normalize_schema(_BUNDLED["parameters"][_spider_id], _spider_id)[
        "parameters"
    ]
del _BUNDLED, _spider_id, _product_value
