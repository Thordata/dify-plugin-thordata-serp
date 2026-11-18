import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

import pytest
import requests

from thordata_serp.web_scraper_response import WebScraperError
from thordata_serp.web_scraper_schema import (
    PRODUCTS,
    WebScraperSchemaRepository,
    normalize_operations,
    normalize_schema,
    validate_parameters,
)

COMPANY = "linkedin_company_information_by-url"
KEYWORD = "youtube_video-post_by-keyword"
EXPLORE = "youtube_video-post_by-explore"
AMAZON = "amazon_product_by-category-url"
BASE = "https://api.thordata.com/web-scraper/schema"
SNAPSHOT = Path(__file__).parents[1] / "thordata_serp/web-scraper-schema.snapshot.json"


@pytest.fixture
def snapshot():
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def remote(snapshot, calls=None):
    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url == BASE + "/operations":
            return deepcopy(snapshot["operations"])
        assert url.startswith(BASE + "/parameters?spider_id=")
        return deepcopy(snapshot["parameters"][url.split("=", 1)[1]])

    return fetch


def assert_error(code, function, *args, **kwargs):
    with pytest.raises(WebScraperError) as caught:
        function(*args, **kwargs)
    assert caught.value.error_code == code
    return caught.value


def test_only_seven_products_match_snapshot(snapshot):
    assert len(PRODUCTS) == 7
    assert set(PRODUCTS) == set(snapshot["parameters"])
    assert len({p["tool_name"] for p in PRODUCTS.values()}) == 7
    assert normalize_operations(snapshot["operations"]) == frozenset(PRODUCTS)
    for spider_id, product in PRODUCTS.items():
        schema = normalize_schema(snapshot["parameters"][spider_id], spider_id)
        assert schema["spider_name"] == product["spider_name"]
        assert schema["parameters"] == product["fields"]


@pytest.mark.parametrize("value", [1, "1", "001", 9007199254740991])
def test_quantity_wire_types(value):
    assert validate_parameters(KEYWORD, {"keyword": "python", "num_of_posts": value}) == {
        "keyword": "python",
        "num_of_posts": str(int(value)),
    }
    assert validate_parameters(
        AMAZON, {"url": "https://amazon.com/books", "page_turning": value}
    ) == {"url": "https://amazon.com/books", "page_turning": int(value), "sort_by": "Best Sellers"}


@pytest.mark.parametrize(
    "value",
    [
        True,
        False,
        0,
        -1,
        1.0,
        1.5,
        float("inf"),
        float("nan"),
        "",
        "0",
        "-1",
        "1.0",
        "1e2",
        " 1",
        "+1",
        "１",
        9007199254740992,
        "9007199254740992",
        None,
        [],
        {},
    ],
)
@pytest.mark.parametrize(
    "spider_id,field,base",
    [
        (KEYWORD, "num_of_posts", {"keyword": "python"}),
        (AMAZON, "page_turning", {"url": "https://amazon.com/books"}),
    ],
)
def test_invalid_quantities_rejected(spider_id, field, base, value):
    assert_error("invalid_parameters", validate_parameters, spider_id, {**base, field: value})


@pytest.mark.parametrize("value", ["true", "flase"])
def test_all_tabs_preserves_wire_value(value):
    assert (
        validate_parameters(EXPLORE, {"url": "https://youtube.com/feed", "all_tabs": value})[
            "all_tabs"
        ]
        == value
    )


@pytest.mark.parametrize("value", [True, False, "false", "True", "", None])
def test_invalid_all_tabs_rejected(value):
    assert_error(
        "invalid_parameters",
        validate_parameters,
        EXPLORE,
        {"url": "https://youtube.com/feed", "all_tabs": value},
    )


@pytest.mark.parametrize(
    "url",
    [
        " https://linkedin.com/a",
        "https://linkedin.com/a ",
        "https://linkedin.com/a\nb",
        "https://user:pass@linkedin.com/a",
        "ftp://linkedin.com/a",
        "https:///a",
        "https://",
        "https://linkedin.com:bad/a",
        "https://[broken/a",
        "",
        None,
    ],
)
def test_invalid_urls_rejected(url):
    assert_error("invalid_parameters", validate_parameters, COMPANY, {"url": url})


@pytest.mark.parametrize(
    "parameters",
    [
        {},
        {"url": "https://linkedin.com", "api_source": "other"},
        {"url": "https://linkedin.com", "spider_id": COMPANY},
        [],
        None,
    ],
)
def test_required_unknown_and_invalid_parameter_containers(parameters):
    assert_error("invalid_parameters", validate_parameters, COMPANY, parameters)


def test_omitted_optionals_stay_omitted_and_keyword_must_have_content():
    assert validate_parameters(KEYWORD, {"keyword": "python"}) == {"keyword": "python"}
    assert validate_parameters(EXPLORE, {"url": "https://youtube.com"}) == {
        "url": "https://youtube.com"
    }
    assert_error("invalid_parameters", validate_parameters, KEYWORD, {"keyword": " \t"})
    assert_error("product_unavailable", validate_parameters, "other", {})


def test_current_options_and_defaults_are_applied(snapshot):
    payload = snapshot["parameters"][AMAZON]
    option = payload["data"]["parameters"][2]
    option["options"] = [{"label": "New sort", "value": "New sort"}]
    option["default_value"] = "New sort"
    schema = normalize_schema(payload, AMAZON)
    value = validate_parameters(AMAZON, {"url": "https://amazon.com", "page_turning": 2}, schema)
    assert value["sort_by"] == "New sort"
    assert_error(
        "invalid_parameters",
        validate_parameters,
        AMAZON,
        {**value, "sort_by": "Best Sellers"},
        schema,
    )


def test_warned_invalid_default_is_omitted(snapshot):
    payload = snapshot["parameters"][KEYWORD]
    payload["data"]["parameters"][1]["default_value"] = 100000
    schema = normalize_schema(payload, KEYWORD)
    assert schema["parameters"][1]["default_value"] is None
    assert validate_parameters(KEYWORD, {"keyword": "test"}, schema) == {"keyword": "test"}


@pytest.mark.parametrize(
    "mutation",
    [
        lambda p: p.update(code=True),
        lambda p: p["data"].update(schema_version="2"),
        lambda p: p["data"].update(resource="serp"),
        lambda p: p["data"].update(spider_name="evil.example"),
        lambda p: p["data"].update(product_type="video"),
        lambda p: p["data"].update(execution_path="https://evil.example"),
        lambda p: p["data"]["parameters"][0].update(type="object"),
        lambda p: p["data"]["parameters"][0].update(required="yes"),
        lambda p: p["data"]["parameters"][0].update(default_value=123),
        lambda p: p["data"]["parameters"].append(deepcopy(p["data"]["parameters"][0])),
        lambda p: p["data"]["parameters"][0].update(key="new_field"),
        lambda p: p["data"].update(parameters=[]),
        lambda p: p["data"].update(validation_rules=[{"type": "unknown"}]),
    ],
)
def test_incompatible_schema_is_rejected(snapshot, mutation):
    payload = snapshot["parameters"][COMPANY]
    mutation(payload)
    assert_error("schema_invalid", normalize_schema, payload, COMPANY)


def test_catalog_rejects_duplicates_but_filters_unrelated_products(snapshot):
    payload = snapshot["operations"]
    item = deepcopy(payload["data"]["operations"][0])
    item.update(value="unrelated", spider_id="unrelated")
    payload["data"]["operations"].append(item)
    assert normalize_operations(payload) == frozenset(PRODUCTS)
    payload["data"]["operations"].append(deepcopy(payload["data"]["operations"][0]))
    assert_error("schema_invalid", normalize_operations, payload)


def test_repository_ttl_and_defensive_copies(snapshot):
    now = [0.0]
    calls = []
    repository = WebScraperSchemaRepository(clock=lambda: now[0], snapshot=snapshot)
    schema = repository.get(COMPANY, remote(snapshot, calls))
    schema["parameters"].clear()
    now[0] = 299
    assert repository.get(COMPANY, remote(snapshot, calls))["parameters"]
    assert len(calls) == 2
    now[0] = 300
    repository.get(COMPANY, remote(snapshot, calls))
    assert len(calls) == 4


@pytest.mark.parametrize(
    "failure",
    [
        requests.Timeout(),
        requests.ConnectionError(),
        WebScraperError("request_failed", "schema", service_code=429),
        WebScraperError("request_failed", "schema", service_code=503),
    ],
)
def test_temporary_failure_uses_snapshot(snapshot, failure):
    def fetch(url):
        raise failure

    repository = WebScraperSchemaRepository(snapshot=snapshot)
    assert repository.get(COMPANY, fetch)["spider_id"] == COMPANY


@pytest.mark.parametrize("code", [408, 429, 500, "503"])
def test_temporary_business_code_uses_snapshot(snapshot, code):
    repository = WebScraperSchemaRepository(snapshot=snapshot)
    assert repository.get(COMPANY, lambda url: {"code": code})["spider_id"] == COMPANY


def test_temporary_failure_preserves_last_valid_defaults(snapshot):
    now = [0.0]
    repository = WebScraperSchemaRepository(clock=lambda: now[0])
    snapshot["parameters"][AMAZON]["data"]["parameters"][2]["default_value"] = "Featured"
    repository.get(AMAZON, remote(snapshot))
    now[0] = 301
    result = repository.get(AMAZON, lambda url: {"code": 503})
    assert result["parameters"][2]["default_value"] == "Featured"


@pytest.mark.parametrize(
    "payload", [{"code": 401}, {"code": 403}, {"code": 404}, {"code": 0, "data": {}}, None]
)
def test_permanent_failures_never_use_snapshot(snapshot, payload):
    repository = WebScraperSchemaRepository(snapshot=snapshot)
    with pytest.raises(WebScraperError):
        repository.get(COMPANY, lambda url: payload)


def test_removal_invalidates_other_product_cache_and_blocks_snapshot(snapshot):
    now = [0.0]
    repository = WebScraperSchemaRepository(clock=lambda: now[0], snapshot=snapshot)
    repository.get(COMPANY, remote(snapshot))
    now[0] = 301
    snapshot["operations"]["data"]["operations"] = [
        item
        for item in snapshot["operations"]["data"]["operations"]
        if item["spider_id"] != COMPANY
    ]
    repository.get(KEYWORD, remote(snapshot))
    assert_error("product_unavailable", repository.get, COMPANY, lambda url: {"code": 503})


def test_malformed_schema_invalidates_last_valid_cache(snapshot):
    now = [0.0]
    repository = WebScraperSchemaRepository(clock=lambda: now[0], snapshot=snapshot)
    repository.get(COMPANY, remote(snapshot))
    now[0] = 301
    snapshot["parameters"][COMPANY]["data"]["parameters"][0]["type"] = "object"
    assert_error("schema_invalid", repository.get, COMPANY, remote(snapshot))
    assert_error("schema_invalid", repository.get, COMPANY, lambda url: {"code": 503})


def test_concurrent_refresh_is_coalesced(snapshot):
    calls = []
    entered = threading.Event()
    release = threading.Event()
    repository = WebScraperSchemaRepository(snapshot=snapshot)

    def fetch(url):
        if url.endswith("/operations"):
            entered.set()
            assert release.wait(2)
        return remote(snapshot, calls)(url)

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(repository.get, COMPANY, fetch) for _ in range(6)]
        assert entered.wait(2)
        release.set()
        assert all(future.result(timeout=2)["spider_id"] == COMPANY for future in futures)
    assert len(calls) == 2


def test_waiting_for_refresh_is_bounded_by_remaining_budget(snapshot):
    entered = threading.Event()
    release = threading.Event()
    repository = WebScraperSchemaRepository(snapshot=snapshot)

    def fetch(url):
        entered.set()
        assert release.wait(2)
        return remote(snapshot)(url)

    with ThreadPoolExecutor(max_workers=2) as pool:
        owner = pool.submit(repository.get, COMPANY, fetch)
        assert entered.wait(2)
        started = time.monotonic()
        try:
            assert_error(
                "wait_timeout",
                repository.get,
                COMPANY,
                remote(snapshot),
                remaining=lambda: max(0, 0.05 - (time.monotonic() - started)),
            )
            assert time.monotonic() - started < 0.5
        finally:
            release.set()
        assert owner.result(timeout=2)["spider_id"] == COMPANY


def test_elapsed_budget_does_not_fallback(snapshot):
    repository = WebScraperSchemaRepository(snapshot=snapshot)
    assert_error("wait_timeout", repository.get, COMPANY, remote(snapshot), remaining=lambda: 0)


def test_prevalidation_accepts_new_sort_option_but_current_schema_rejects_unknown(snapshot):
    value = {"url": "https://amazon.com", "page_turning": 2, "sort_by": "New sort"}
    assert validate_parameters(AMAZON, value)["sort_by"] == "New sort"
    current = normalize_schema(snapshot["parameters"][AMAZON], AMAZON)
    assert_error("invalid_parameters", validate_parameters, AMAZON, value, current)


@pytest.mark.parametrize(
    "spider_id,parameters",
    [
        (KEYWORD, {"keyword": "\ud800"}),
        (COMPANY, {"url": "https://example.com/\ud800"}),
        (COMPANY, {"url": "https://example.com/\x7f"}),
    ],
)
def test_unencodable_or_control_character_input_fails_locally(spider_id, parameters):
    assert_error("invalid_parameters", validate_parameters, spider_id, parameters)


def test_invalid_warning_key_is_a_schema_error(snapshot):
    payload = snapshot["parameters"][KEYWORD]
    payload["data"]["warnings"][0]["key"] = []
    assert_error("schema_invalid", normalize_schema, payload, KEYWORD)


def test_schema_business_authentication_error_preserves_category():
    assert_error("authentication_failed", normalize_operations, {"code": 401})
    assert_error("permission_denied", normalize_operations, {"code": 403})


@pytest.mark.parametrize("required", [True, False])
def test_remote_cannot_change_installed_required_fields(snapshot, required):
    payload = snapshot["parameters"][KEYWORD]
    field = payload["data"]["parameters"][1 if required else 0]
    field["required"] = required
    assert_error("schema_invalid", normalize_schema, payload, KEYWORD)


def test_schema_requires_explicit_success_envelope(snapshot):
    assert_error("schema_invalid", normalize_operations, snapshot["operations"]["data"])
    assert_error(
        "schema_invalid", normalize_schema, snapshot["parameters"][COMPANY]["data"], COMPANY
    )


def test_url_validation_does_not_keep_secret_in_exception_context():
    error = assert_error(
        "invalid_parameters",
        validate_parameters,
        COMPANY,
        {"url": "https://example.com:private-key/path"},
    )
    assert error.__context__ is None
    assert error.__cause__ is None


def test_schema_default_validation_does_not_keep_exception_context(snapshot):
    payload = snapshot["parameters"][COMPANY]
    payload["data"]["parameters"][0]["default_value"] = "https://example.com:private-key/path"
    error = assert_error("schema_invalid", normalize_schema, payload, COMPANY)
    assert error.__context__ is None
    assert error.__cause__ is None


def test_repository_drops_fetch_exception_chain(snapshot):
    def fetch(url):
        raise ValueError("private-key")

    error = assert_error(
        "schema_invalid", WebScraperSchemaRepository(snapshot=snapshot).get, COMPANY, fetch
    )
    assert error.__context__ is None


def test_concurrent_permanent_failure_is_coalesced(snapshot):
    calls = []
    entered = threading.Event()
    release = threading.Event()
    waiting = threading.Event()
    waiting_lock = threading.Lock()
    waiting_count = 0
    repository = WebScraperSchemaRepository(snapshot=snapshot)

    def fetch(url):
        calls.append(url)
        entered.set()
        assert release.wait(2)
        return {"code": 401}

    def get():
        counted = False

        def remaining():
            nonlocal counted, waiting_count
            with waiting_lock:
                if not counted:
                    counted = True
                    waiting_count += 1
                    if waiting_count == 5:
                        waiting.set()
            return 2

        return assert_error(
            "authentication_failed", repository.get, COMPANY, fetch, remaining=remaining
        )

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(get) for _ in range(5)]
        assert entered.wait(2)
        assert waiting.wait(2)
        release.set()
        for future in futures:
            future.result(timeout=2)
    assert len(calls) == 1
