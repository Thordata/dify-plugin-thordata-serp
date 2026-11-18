import json
import time
from urllib.parse import parse_qs

import dify_plugin  # noqa: F401  # Initialize Dify's cooperative network runtime.
import gevent
import pytest
import requests
import responses
from gevent.server import StreamServer

from thordata_serp.web_scraper_client import WebScraperClient
from thordata_serp.web_scraper_response import WebScraperError

BASE = "https://api.thordata.com/api/web-scraper-api"


@responses.activate
def test_every_post_sends_string_sources_in_form_only():
    client = WebScraperClient("synthetic-key")
    calls = [
        ("submit", "https://scraperapi.thordata.com/builder", {"spider_id": "example"}),
        ("poll", BASE + "/tasks-status", {"tasks_ids": "task-1"}),
        ("download_url", BASE + "/tasks-download", {"tasks_id": "task-1", "type": "json"}),
    ]
    for stage, url, data in calls:
        responses.post(url, json={"code": 200, "data": {}}, status=200)
        client.request(stage, data, remaining=lambda: 30)
        request = responses.calls[-1].request
        form = parse_qs(request.body)
        assert form["api_source"] == ["sdk"]
        assert form["source_platform"] == ["dify"]
        assert all(
            k not in request.headers for k in ("api_source", "source_platform", "api-source")
        )
        if stage == "submit":
            assert request.headers["Authorization"] == "Bearer synthetic-key"
            assert "sign" not in request.headers
        else:
            assert request.headers["sign"] == "synthetic-key"
            assert "Authorization" not in request.headers
        assert request.headers["Content-Type"] == "application/x-www-form-urlencoded"
    client.close()


@responses.activate
def test_get_requests_do_not_forward_credentials_or_sources():
    client = WebScraperClient("synthetic-key")
    schema = "https://api.thordata.com/web-scraper/schema/operations"
    download = "https://scraperapi.thordata.com/download?task_id=task-1&type=json&api_key=file-key"
    responses.get(schema, json={"code": 0})
    responses.get(download, json=[{"name": "Company"}])
    client.fetch_schema(schema, remaining=lambda: 30)
    client.request("download", download_url=download, task_id="task-1", remaining=lambda: 30)
    for call in responses.calls:
        assert call.request.body is None
        assert all(
            k not in call.request.headers
            for k in ("Authorization", "sign", "api_source", "source_platform", "api-source")
        )


@responses.activate
def test_sources_cannot_be_overridden():
    responses.post("https://scraperapi.thordata.com/builder", json={"code": 200})
    WebScraperClient("key").request(
        "submit", {"api_source": "evil", "source_platform": "evil"}, remaining=lambda: 30
    )
    assert parse_qs(responses.calls[0].request.body)["api_source"] == ["sdk"]


@responses.activate
@pytest.mark.parametrize(
    "status,expected",
    [
        (401, "authentication_failed"),
        (500, "submission_unknown"),
        (408, "submission_unknown"),
        (403, "permission_denied"),
    ],
)
def test_http_submission_errors_never_retry(status, expected):
    responses.post("https://scraperapi.thordata.com/builder", status=status, body="key")
    with pytest.raises(WebScraperError) as captured:
        WebScraperClient("key").request("submit", {}, remaining=lambda: 30)
    assert captured.value.error_code == expected
    assert len(responses.calls) == 1
    assert captured.value.__context__ is None


@responses.activate
def test_network_error_does_not_leak_exception_chain():
    responses.post("https://scraperapi.thordata.com/builder", body=requests.Timeout("private-key"))
    with pytest.raises(WebScraperError) as captured:
        WebScraperClient("private-key").request("submit", {}, remaining=lambda: 30)
    assert captured.value.error_code == "submission_unknown"
    assert captured.value.__context__ is None
    assert "private-key" not in repr(captured.value)


@responses.activate
def test_redirect_and_response_limits(monkeypatch):
    url = "https://scraperapi.thordata.com/builder"
    responses.post(url, status=302, headers={"Location": "https://attacker.example"})
    with pytest.raises(WebScraperError):
        WebScraperClient("key").request("submit", {}, remaining=lambda: 30)
    assert len(responses.calls) == 1
    responses.reset()
    monkeypatch.setattr("thordata_serp.web_scraper_client.MAX_RESPONSE_SIZE", 32)
    responses.post(url, body=json.dumps({"result": "a" * 100}))
    with pytest.raises(WebScraperError):
        WebScraperClient("key").request("submit", {}, remaining=lambda: 30)


def test_slow_continuous_body_obeys_total_deadline():
    def serve(sock, address):
        sock.recv(4096)
        sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
        try:
            for _ in range(100):
                sock.sendall(b" ")
                gevent.sleep(0.03)
        except OSError:
            pass
        finally:
            sock.close()

    server = StreamServer(("127.0.0.1", 0), serve)
    server.start()
    session = requests.Session()
    original = session.request

    def local_request(method, url, **kwargs):
        return original(method, f"http://127.0.0.1:{server.server_port}", **kwargs)

    session.request = local_request
    started = time.monotonic()
    try:
        with pytest.raises(WebScraperError) as captured:
            WebScraperClient("key", session=session).request("submit", {}, remaining=lambda: 0.2)
        assert captured.value.error_code == "submission_unknown"
        assert time.monotonic() - started < 0.8
    finally:
        server.stop()
        session.close()


@responses.activate
@pytest.mark.parametrize("body", ["not-json", "x" * 100])
def test_unreadable_submit_response_is_unknown_outcome(body, monkeypatch):
    monkeypatch.setattr("thordata_serp.web_scraper_client.MAX_RESPONSE_SIZE", 32)
    responses.post("https://scraperapi.thordata.com/builder", body=body)
    with pytest.raises(WebScraperError) as captured:
        WebScraperClient("key").request("submit", {}, remaining=lambda: 30)
    assert captured.value.error_code == "submission_unknown"
    assert captured.value.__context__ is None


@responses.activate
def test_poll_total_expiration_has_timeout_category():
    deadline = time.monotonic() + 0.1

    def remaining():
        value = deadline - time.monotonic()
        if value <= 0:
            raise WebScraperError("wait_timeout", "poll", task_id="task-1")
        return value

    def slow(_request):
        gevent.sleep(1)
        return 200, {}, "{}"

    responses.add_callback(responses.POST, BASE + "/tasks-status", callback=slow)
    with pytest.raises(WebScraperError) as captured:
        WebScraperClient("key").request(
            "poll", {"tasks_ids": "task-1"}, task_id="task-1", remaining=remaining
        )
    assert captured.value.error_code == "wait_timeout"
    assert captured.value.task_id == "task-1"
    assert captured.value.__context__ is None
