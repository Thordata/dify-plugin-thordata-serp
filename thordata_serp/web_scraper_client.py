"""Fixed Web Scraper HTTP protocol with deadlines enforced by Dify's gevent runtime."""

from contextlib import suppress
from urllib.parse import parse_qsl, urlsplit

import requests
from gevent import Timeout, monkey

from .client import RequestEncodingError, _encode_form
from .web_scraper_response import (
    WebScraperError,
    business_error,
    decode_json,
    validate_download_url,
)

SCHEMA_BASE = "https://api.thordata.com/web-scraper/schema"
BUILDER_URL = "https://scraperapi.thordata.com/builder"
TASK_BASE = "https://api.thordata.com/api/web-scraper-api"
MAX_RESPONSE_SIZE = 10 << 20
_STAGES = {
    "submit": (BUILDER_URL, 40),
    "poll": (TASK_BASE + "/tasks-status", 15),
    "download_url": (TASK_BASE + "/tasks-download", 15),
}


class _DeadlineExpired(BaseException):
    pass


class _Authentication(requests.auth.AuthBase):
    def __init__(self, key, stage):
        self.key, self.stage = key, stage

    def __call__(self, request):
        # Override netrc and session defaults; GET requests never forward account credentials.
        for name in ("Authorization", "sign", "api_source", "source_platform", "api-source"):
            request.headers.pop(name, None)
        if self.stage == "submit":
            request.headers["Authorization"] = f"Bearer {self.key}"
        elif self.stage in {"poll", "download_url"}:
            request.headers["sign"] = self.key
        return request


class WebScraperClient:
    def __init__(self, api_key, *, session=None):
        if not isinstance(api_key, str) or not api_key.strip():
            raise WebScraperError("invalid_parameters", "validate", reason="API key is required.")
        self._key = api_key.strip()
        self._session = session if session is not None else requests.Session()
        self._session.trust_env = False

    def close(self):
        self._session.close()

    def fetch_schema(self, url, *, remaining=lambda: 5):
        parsed = urlsplit(url)
        allowed = (
            parsed.scheme == "https"
            and parsed.netloc == "api.thordata.com"
            and not parsed.fragment
            and (
                parsed.path == "/web-scraper/schema/operations"
                and not parsed.query
                or parsed.path == "/web-scraper/schema/parameters"
                and len(parse_qsl(parsed.query)) == 1
                and parse_qsl(parsed.query)[0][0] == "spider_id"
            )
        )
        if not allowed:
            raise WebScraperError("schema_invalid", "schema")
        return self._request("GET", url, "schema", None, 5, remaining)

    def request(
        self,
        stage,
        fields=None,
        *,
        task_id=None,
        spider_id=None,
        download_url=None,
        remaining=lambda: 300,
    ):
        if stage == "download":
            url = validate_download_url(download_url, task_id)
            return self._request("GET", url, stage, None, 60, remaining, task_id, spider_id)
        if stage not in _STAGES:
            raise WebScraperError("invalid_parameters", "validate")
        url, cap = _STAGES[stage]
        # Source identifiers are fixed form strings and cannot be overridden by caller input.
        form = {**(fields or {}), "api_source": "sdk", "source_platform": "dify"}
        body = None
        with suppress(RequestEncodingError, ValueError, TypeError):
            body = _encode_form(form)
        if body is None:
            raise WebScraperError("invalid_parameters", "validate", task_id=task_id)
        return self._request("POST", url, stage, body, cap, remaining, task_id, spider_id)

    def _request(self, method, url, stage, body, cap, remaining, task_id=None, spider_id=None):
        context = {"task_id": task_id, "spider_id": spider_id, "secrets": (self._key,)}
        budget = remaining()
        seconds = min(cap, budget)
        if seconds <= 0:
            raise WebScraperError("wait_timeout", stage, **context)
        if not monkey.is_module_patched("socket"):
            raise WebScraperError(
                "request_failed",
                stage,
                reason="Initialize the Dify cooperative runtime before HTTP calls.",
                **context,
            )
        failure = None
        timed_out = False
        transport_error = {
            "submit": "submission_unknown",
            "poll": "poll_failed",
            "download_url": "download_failed",
            "download": "download_failed",
        }.get(stage, "request_failed")
        headers = {"Accept": "application/json"}
        if method == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        try:
            # Interrupt slow continuous reads and header waits, including non-idle sockets.
            with (
                Timeout(seconds, _DeadlineExpired),
                self._session.request(
                    method,
                    url,
                    headers=headers,
                    data=body,
                    auth=_Authentication(self._key, stage),
                    timeout=seconds,
                    stream=True,
                    allow_redirects=False,
                ) as response,
            ):
                if not 200 <= response.status_code < 300:
                    fallback = (
                        "submission_unknown"
                        if stage == "submit"
                        and (response.status_code == 408 or response.status_code >= 500)
                        else "submission_failed"
                        if stage == "submit"
                        else transport_error
                    )
                    failure = WebScraperError(
                        business_error(response.status_code, fallback),
                        stage,
                        service_code=response.status_code,
                        **context,
                    )
                else:
                    try:
                        length = int(response.headers.get("Content-Length", "0"))
                    except (ValueError, TypeError):
                        length = 0
                    if length > MAX_RESPONSE_SIZE:
                        raise WebScraperError(
                            "invalid_result",
                            stage,
                            reason="Response exceeds 10 MiB.",
                            **context,
                        )
                    chunks, size = [], 0
                    for chunk in response.iter_content(chunk_size=65536):
                        remaining()
                        size += len(chunk)
                        if size > MAX_RESPONSE_SIZE:
                            raise WebScraperError(
                                "invalid_result",
                                stage,
                                reason="Response exceeds 10 MiB.",
                                **context,
                            )
                        chunks.append(chunk)
                    payload = decode_json(
                        b"".join(chunks),
                        stage=stage,
                        task_id=task_id,
                        spider_id=spider_id,
                        check=remaining,
                    )
                    remaining()
                    return payload
        except _DeadlineExpired:
            code = "wait_timeout" if stage != "submit" and budget <= cap else transport_error
            failure = WebScraperError(code, stage, service_code=408, **context)
        except requests.Timeout:
            timed_out = True
            failure = WebScraperError(transport_error, stage, service_code=408, **context)
        except requests.RequestException:
            failure = WebScraperError(transport_error, stage, service_code=503, **context)
        except WebScraperError as caught:
            failure = (
                WebScraperError("submission_unknown", stage, **context)
                if stage == "submit"
                else caught
            )
        if timed_out and stage != "submit":
            remaining()
        if failure is not None:
            raise failure from None
        raise WebScraperError("request_failed", stage, **context)
