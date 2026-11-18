"""Orchestrate a single Web Scraper submission, status polling, and result download."""

import json
import time
from collections.abc import Mapping
from urllib.parse import parse_qsl, urlsplit

from .web_scraper_client import WebScraperClient
from .web_scraper_response import (
    TASK_ID_PATTERN,
    WebScraperError,
    business_error,
    decode_json,
    failed_record,
    parse_result,
    validate_download_url,
)
from .web_scraper_schema import PRODUCTS, WebScraperSchemaRepository, validate_parameters

_REPOSITORY = WebScraperSchemaRepository()


def _reason(payload):
    if not isinstance(payload, Mapping):
        return None
    return payload.get("msg") or payload.get("message") or payload.get("error")


class WebScraperService:
    def __init__(
        self, api_key, *, client=None, repository=None, clock=time.monotonic, sleep=time.sleep
    ):
        if not isinstance(api_key, str) or not api_key.strip():
            raise WebScraperError("invalid_parameters", "validate", reason="API key is required.")
        self._key = api_key.strip()
        self._client = client if client is not None else WebScraperClient(self._key)
        self._repository = repository if repository is not None else _REPOSITORY
        self._clock, self._sleep = clock, sleep

    def get_schema(self, spider_id):
        deadline = self._clock() + 15

        def remaining():
            seconds = deadline - self._clock()
            if seconds <= 0:
                raise WebScraperError("wait_timeout", "schema", secrets=(self._key,))
            return seconds

        try:
            return self._repository.get(
                spider_id,
                lambda url: self._client.fetch_schema(url, remaining=remaining),
                remaining=remaining,
            )
        finally:
            self._client.close()

    def scrape(self, spider_id, parameters, max_wait_seconds=300, include_errors=True):
        try:
            return self._scrape(spider_id, parameters, max_wait_seconds, include_errors)
        finally:
            self._client.close()

    def _scrape(self, spider_id, parameters, max_wait_seconds, include_errors):
        if (
            type(max_wait_seconds) not in {int, float}
            or not 1 <= max_wait_seconds <= 300
            or int(max_wait_seconds) != max_wait_seconds
            or type(include_errors) is not bool
        ):
            raise WebScraperError(
                "invalid_parameters",
                "validate",
                reason="max_wait_seconds must be 1-300; include_errors must be boolean.",
            )
        validate_parameters(spider_id, parameters)
        deadline = self._clock() + max_wait_seconds
        task_id = None
        stage = "schema"

        def remaining():
            seconds = deadline - self._clock()
            if seconds <= 0:
                raise WebScraperError(
                    "wait_timeout",
                    stage,
                    task_id=task_id,
                    spider_id=spider_id,
                    secrets=(self._key,),
                )
            return seconds

        def error(code, *, payload=None, service_code=None, secrets=()):
            return WebScraperError(
                code,
                stage,
                task_id=task_id,
                spider_id=spider_id,
                reason=_reason(payload),
                service_code=service_code,
                secrets=(self._key, *secrets),
            )

        def request(next_stage, fields=None, **kwargs):
            nonlocal stage
            stage = next_stage
            remaining()
            return self._client.request(
                stage, fields, task_id=task_id, spider_id=spider_id, remaining=remaining, **kwargs
            )

        schema = self._repository.get(
            spider_id,
            lambda url: self._client.fetch_schema(url, remaining=remaining),
            remaining=remaining,
        )
        parameters = validate_parameters(spider_id, parameters, schema)
        submission = request(
            "submit",
            {
                "spider_name": PRODUCTS[spider_id]["spider_name"],
                "spider_id": spider_id,
                "spider_parameters": json.dumps(
                    [parameters], ensure_ascii=False, separators=(",", ":")
                ),
                "spider_errors": str(include_errors).lower(),
                "file_name": "{{TasksID}}",
            },
        )
        if not isinstance(submission, Mapping) or str(submission.get("code")) != "200":
            code = submission.get("code") if isinstance(submission, Mapping) else None
            fallback = "submission_unknown" if code is None else "submission_failed"
            raise error(business_error(code, fallback), payload=submission, service_code=code)
        data = submission.get("data")
        candidate = data.get("task_id") if isinstance(data, Mapping) else None
        if not (
            isinstance(candidate, str)
            and TASK_ID_PATTERN.fullmatch(candidate)
            and self._key not in candidate
        ):
            raise error("submission_unknown")
        task_id = candidate
        remaining()
        while True:
            try:
                poll = request("poll", {"tasks_ids": task_id})
            except WebScraperError as poll_error:
                # Retry HTTP 404 for the same task while it reaches the status service.
                # The overall deadline still bounds retries; never submit another task.
                if poll_error.error_code == "poll_failed" and poll_error.service_code == 404:
                    self._sleep(min(5, remaining()))
                    continue
                raise
            if not isinstance(poll, Mapping) or str(poll.get("code")) != "200":
                code = poll.get("code") if isinstance(poll, Mapping) else None
                raise error(business_error(code, "poll_failed"), payload=poll, service_code=code)
            rows = poll.get("data")
            matches = (
                [r for r in rows if isinstance(r, Mapping) and r.get("task_id") == task_id]
                if isinstance(rows, list)
                else []
            )
            status = matches[0].get("status") if len(matches) == 1 else None
            if not isinstance(status, str) or status not in {"Running", "Ready", "Failed"}:
                raise error("protocol_error")
            last = matches[0]
            if last["status"] != "Running":
                break
            self._sleep(min(5, remaining()))
        failure = error("scrape_failed", payload=last, service_code=last.get("error_code"))
        failed = last["status"] == "Failed"
        if failed and not include_errors:
            raise failure
        result = None
        download_failure = None
        try:
            address = request("download_url", {"tasks_id": task_id, "type": "json"})
            if not isinstance(address, Mapping) or str(address.get("code")) != "200":
                code = address.get("code") if isinstance(address, Mapping) else None
                raise error(
                    business_error(code, "download_failed"), payload=address, service_code=code
                )
            data = address.get("data")
            if not isinstance(data, Mapping) or data.get("tasks_ids") != task_id:
                raise error("protocol_error")
            url = validate_download_url(data.get("download"), task_id)
            download_key = dict(parse_qsl(urlsplit(url).query)).get("api_key", "")
            payload = request("download", download_url=url)
            if failed:
                if isinstance(payload, (str, bytes)):
                    payload = decode_json(payload, stage="download", task_id=task_id)
                rows = payload if isinstance(payload, list) else [payload]
                first = next(
                    (row for row in rows if isinstance(row, Mapping) and failed_record(row)), {}
                )
                if first:
                    failure = WebScraperError(
                        "scrape_failed",
                        "poll",
                        task_id=task_id,
                        spider_id=spider_id,
                        reason=first.get("error") or _reason(last),
                        service_code=first.get("error_code") or last.get("error_code"),
                        secrets=(self._key, download_key),
                    )
            else:
                stage = "parse"
                result = parse_result(
                    payload,
                    task_id=task_id,
                    spider_id=spider_id,
                    input_keys=parameters,
                    secrets=(self._key, download_key),
                    check=remaining,
                )
                remaining()
        except WebScraperError as caught:
            download_failure = caught
        if failed:
            raise failure from None
        if download_failure is not None:
            raise download_failure from None
        return result


def build_web_scraper_service(api_key):
    return WebScraperService(api_key)
