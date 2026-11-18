import json
from copy import deepcopy
from pathlib import Path
from urllib.parse import parse_qs

import dify_plugin  # noqa: F401
import pytest
import responses

from thordata_serp.web_scraper_response import WebScraperError
from thordata_serp.web_scraper_service import WebScraperService

SPIDER = "linkedin_company_information_by-url"
PARAMETERS = {"url": "https://www.linkedin.com/company/example"}
ROOT = Path(__file__).resolve().parents[1]


def schema(spider=SPIDER):
    data = json.loads((ROOT / "thordata_serp/web-scraper-schema.snapshot.json").read_text("utf-8"))
    return data["parameters"][spider]["data"]


class Repository:
    def get(self, spider_id, fetch, *, remaining=None):
        return schema(spider_id)


class Clock:
    value = 0

    def now(self):
        return self.value

    def sleep(self, seconds):
        self.value += seconds


class Client:
    def __init__(self, *, statuses=("Running", "Ready"), records=None):
        self.statuses = iter(statuses)
        self.records = records if records is not None else [{"name": "Company"}]
        self.calls = []
        self.closed = False

    def fetch_schema(self, *args, **kwargs):
        pytest.fail("Repository stub must supply schema")

    def request(self, stage, fields=None, **kwargs):
        self.calls.append((stage, fields, kwargs))
        if stage == "submit":
            return {"code": 200, "data": {"task_id": "task-1"}}
        if stage == "poll":
            return {"code": 200, "data": [{"task_id": "task-1", "status": next(self.statuses)}]}
        if stage == "download_url":
            return {
                "code": 200,
                "data": {
                    "tasks_ids": "task-1",
                    "download": "https://scraperapi.thordata.com/download?task_id=task-1&type=json&api_key=file-key",
                },
            }
        return deepcopy(self.records)

    def close(self):
        self.closed = True


def service(client=None, clock=None):
    clock = clock or Clock()
    return WebScraperService(
        "private-key",
        client=client or Client(),
        repository=Repository(),
        clock=clock.now,
        sleep=clock.sleep,
    )


def test_lifecycle_returns_envelope_and_correct_request_fields():
    client, clock = Client(), Clock()
    result = service(client, clock).scrape(SPIDER, PARAMETERS)
    assert result["status"] == "completed"
    assert result["result"] == [{"name": "Company"}]
    assert clock.value == 5
    assert [c[0] for c in client.calls] == ["submit", "poll", "poll", "download_url", "download"]
    form = client.calls[0][1]
    assert form["spider_id"] == SPIDER
    assert json.loads(form["spider_parameters"]) == [PARAMETERS]
    assert form["file_name"] == "{{TasksID}}"
    assert form["spider_errors"] == "true"
    assert client.calls[1][1] == {"tasks_ids": "task-1"}
    assert client.calls[3][1] == {"tasks_id": "task-1", "type": "json"}
    assert client.closed


@pytest.mark.parametrize("wait", [0, 301, True, 1.5, float("nan"), "300"])
def test_invalid_wait_rejected_before_client_requests(wait):
    client = Client()
    with pytest.raises(WebScraperError):
        service(client).scrape(SPIDER, PARAMETERS, max_wait_seconds=wait)
    assert client.calls == []


def test_running_task_times_out_without_resubmission():
    client = Client(statuses=("Running", "Running"))
    with pytest.raises(WebScraperError) as captured:
        service(client).scrape(SPIDER, PARAMETERS, max_wait_seconds=1)
    assert captured.value.error_code == "wait_timeout"
    assert captured.value.task_id == "task-1"
    assert [c[0] for c in client.calls].count("submit") == 1
    assert client.closed


def test_poll_not_found_is_retried_until_task_appears():
    class EventuallyVisible(Client):
        missing = True

        def request(self, stage, fields=None, **kwargs):
            if stage == "poll" and self.missing:
                self.missing = False
                raise WebScraperError(
                    "poll_failed", "poll", task_id="task-1", spider_id=SPIDER, service_code=404
                )
            return super().request(stage, fields, **kwargs)

    clock = Clock()
    client = EventuallyVisible()
    result = service(client, clock).scrape(SPIDER, PARAMETERS)
    assert result["status"] == "completed"
    assert [call[0] for call in client.calls] == [
        "submit",
        "poll",
        "poll",
        "download_url",
        "download",
    ]
    assert clock.value == 10


@pytest.mark.parametrize("status", [[], {}, 5])
def test_unhashable_poll_status_is_safe_protocol_error(status):
    class Broken(Client):
        def request(self, stage, fields=None, **kwargs):
            if stage == "poll":
                return {"code": 200, "data": [{"task_id": "task-1", "status": status}]}
            return super().request(stage, fields, **kwargs)

    with pytest.raises(WebScraperError) as captured:
        service(Broken()).scrape(SPIDER, PARAMETERS)
    assert captured.value.error_code == "protocol_error"
    assert captured.value.task_id == "task-1"


@pytest.mark.parametrize("include", [True, False])
def test_failed_task_is_error_even_when_diagnostics_are_downloaded(include):
    client = Client(statuses=("Failed",), records=[{"error": "private-key missing profile"}])
    with pytest.raises(WebScraperError) as captured:
        service(client).scrape(SPIDER, PARAMETERS, include_errors=include)
    assert captured.value.error_code == "scrape_failed"
    assert ("download" in [c[0] for c in client.calls]) is include
    assert "private-key" not in str(captured.value)
    assert captured.value.__context__ is None


def test_failed_task_diagnostic_error_preserves_primary_failure():
    class Broken(Client):
        def request(self, stage, fields=None, **kwargs):
            if stage == "download_url":
                raise WebScraperError("download_failed", stage)
            return super().request(stage, fields, **kwargs)

    with pytest.raises(WebScraperError) as captured:
        service(Broken(statuses=("Failed",))).scrape(SPIDER, PARAMETERS)
    assert captured.value.error_code == "scrape_failed"


def test_empty_diagnostic_details_preserve_known_failure():
    class Failed(Client):
        def request(self, stage, fields=None, **kwargs):
            result = super().request(stage, fields, **kwargs)
            if stage == "poll":
                result["data"][0].update(error="known failure reason", error_code=9876)
            return result

    with pytest.raises(WebScraperError) as captured:
        service(Failed(statuses=("Failed",), records=[{"success": False}])).scrape(
            SPIDER, PARAMETERS
        )
    assert "known failure reason" in str(captured.value)
    assert captured.value.service_code == 9876


@pytest.mark.parametrize("bad_task", [None, "bad/id", "private-key", "x" * 201])
def test_ambiguous_submission_never_retries(bad_task):
    class Bad(Client):
        def request(self, stage, fields=None, **kwargs):
            self.calls.append(stage)
            return {"code": 200, "data": {"task_id": bad_task}}

    client = Bad()
    with pytest.raises(WebScraperError) as captured:
        service(client).scrape(SPIDER, PARAMETERS)
    assert captured.value.error_code == "submission_unknown"
    assert client.calls == ["submit"]


@responses.activate
def test_real_http_lifecycle_includes_three_source_forms():
    responses.post(
        "https://scraperapi.thordata.com/builder", json={"code": 200, "data": {"task_id": "task-1"}}
    )
    responses.post(
        "https://api.thordata.com/api/web-scraper-api/tasks-status",
        json={"code": 200, "data": [{"task_id": "task-1", "status": "Ready"}]},
    )
    address = "https://scraperapi.thordata.com/download?task_id=task-1&type=json&api_key=file-key"
    responses.post(
        "https://api.thordata.com/api/web-scraper-api/tasks-download",
        json={"code": 200, "data": {"tasks_ids": "task-1", "download": address}},
    )
    responses.get(address, json=[{"name": "file-key private-key"}])
    result = WebScraperService("private-key", repository=Repository()).scrape(SPIDER, PARAMETERS)
    assert "file-key" not in repr(result)
    assert "private-key" not in repr(result)
    assert len(responses.calls) == 4
    for call in responses.calls[:3]:
        assert parse_qs(call.request.body)["api_source"] == ["sdk"]
        assert parse_qs(call.request.body)["source_platform"] == ["dify"]
