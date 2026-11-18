import json
import time
from urllib.parse import quote

import pytest

from thordata_serp.web_scraper_response import (
    WebScraperError,
    decode_json,
    parse_result,
    redact,
    validate_download_url,
)

SPIDER = "linkedin_company_information_by-url"


def parse(value):
    return parse_result(value, task_id="task-1", spider_id=SPIDER, secrets=("secret/key",))


@pytest.mark.parametrize(
    "value,status,count",
    [
        ([{"name": "Company"}], "completed", 1),
        ({"name": "Company"}, "completed", 1),
        ([], "empty", 0),
        ([{"url": "https://example.com"}], "empty", 1),
        ([{"name": "Company"}, {"error": "unavailable"}], "partial", 2),
    ],
)
def test_result_envelope(value, status, count):
    result = parse(value)
    assert result["status"] == status
    assert result["record_count"] == count
    assert result["task_id"] == "task-1"
    assert result["spider_id"] == SPIDER
    assert ("error_record_count" in result) is (status == "partial")


@pytest.mark.parametrize(
    "value", [[{"success": False}], [{"error_code": "404"}], [{"error": "secret/key failed"}]]
)
def test_all_failed_records_raise_safe_error(value):
    with pytest.raises(WebScraperError) as captured:
        parse(value)
    assert captured.value.error_code == "scrape_failed"
    assert "secret/key" not in str(captured.value)


@pytest.mark.parametrize("value", [True, None, 5, ["x"], {"code": 403, "message": "denied"}])
def test_bad_result_rejected(value):
    with pytest.raises(WebScraperError):
        parse(value)


def test_concatenated_arrays_and_encoded_json_are_supported():
    value = decode_json(b'[{"a":1}]\n[{"b":2}]', stage="download")
    assert parse(value)["record_count"] == 2
    assert parse(json.dumps({"name": "Company"}))["status"] == "completed"


@pytest.mark.parametrize(
    "body", [b"NaN", b'[{"n":Infinity}]', b"[1", b"\xff", b"[" * 300 + b"]" * 300]
)
def test_unsafe_json_rejected(body):
    with pytest.raises(WebScraperError):
        decode_json(body, stage="download")


def test_redaction_removes_secrets_and_signed_urls_recursively():
    secret = "secret/key"
    data = {
        secret: [secret, quote(secret, safe=""), "https://example.com/?api_key=abc"],
        "token": "other-private-value",
        "name": "Company",
    }
    safe = redact(data, (secret,))
    assert secret not in repr(safe)
    assert "other-private-value" not in repr(safe)
    assert "api_key=abc" not in repr(safe)
    assert safe["name"] == "Company"


@pytest.mark.parametrize("suffix", ["&task_id=task-2", "&other=value", "#fragment"])
def test_download_url_rejects_duplicates_unknown_fields_fragment(suffix):
    with pytest.raises(WebScraperError):
        validate_download_url(
            "https://scraperapi.thordata.com/download?task_id=task-1&type=json" + suffix, "task-1"
        )


@pytest.mark.parametrize(
    "url",
    [
        "http://scraperapi.thordata.com/download?task_id=task-1&type=json",
        "https://attacker.example/download?task_id=task-1&type=json",
        "https://scraperapi.thordata.com/other?task_id=task-1&type=json",
        "https://scraperapi.thordata.com/download?task_id=task-2&type=json",
        "https://user@ scraperapi.thordata.com/download?task_id=task-1&type=json",
    ],
)
def test_untrusted_download_url_rejected(url):
    with pytest.raises(WebScraperError):
        validate_download_url(url, "task-1")


def test_valid_download_url_and_bounded_error():
    url = "https://scraperapi.thordata.com/download?task_id=task-1&type=json&api_key=download-key"
    assert validate_download_url(url, "task-1") == url
    error = WebScraperError("scrape_failed", "poll", task_id="task-1", reason="x" * 900)
    assert len(str(error)) <= 512
    assert "task-1" in str(error)


def test_repeated_url_text_redacts_in_linear_time():
    started = time.monotonic()
    text = "https://a" * 5000
    assert redact(text, ("private-key",)) == text
    assert time.monotonic() - started < 1


def test_credential_label_with_trailing_whitespace_is_linear():
    started = time.monotonic()
    text = "token" + " " * 20000
    assert redact(text, ("private-key",)) == text
    assert time.monotonic() - started < 1


@pytest.mark.parametrize(
    "payload", [{"code": 403, "data": None}, [{"code": 403, "message": "denied"}]]
)
def test_business_errors_are_not_completed_records(payload):
    with pytest.raises(WebScraperError) as captured:
        parse(payload)
    assert captured.value.error_code == "permission_denied"
    assert captured.value.service_code == 403


def test_result_processing_checks_deadline():
    def expired():
        raise WebScraperError("wait_timeout", "parse")

    with pytest.raises(WebScraperError, match="wait expired"):
        parse_result([{"name": "Company"}], task_id="task-1", spider_id=SPIDER, check=expired)


def test_mapping_error_reason_redacts_sensitive_keys_before_stringification():
    error = WebScraperError("scrape_failed", "poll", reason={"api_key": "unconfigured-secret"})
    assert "unconfigured-secret" not in str(error)


def test_decode_checks_budget_during_tree_validation():
    from thordata_serp.json_safety import validate_json_tree

    calls = []

    def budget():
        calls.append(True)
        if len(calls) > 2:
            raise WebScraperError("wait_timeout", "parse")

    with pytest.raises(WebScraperError):
        validate_json_tree([{}] * 10000, check=budget)
    calls.clear()
    with pytest.raises(WebScraperError):
        decode_json(json.dumps([{}] * 10000).encode(), stage="download", check=budget)
