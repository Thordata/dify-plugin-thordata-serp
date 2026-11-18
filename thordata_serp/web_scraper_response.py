"""Parse Web Scraper results, validate download URLs, and sanitize errors."""

import json
import re
from collections.abc import Mapping
from urllib.parse import parse_qsl, quote, quote_plus, urlsplit

from .json_safety import validate_json_tree

DOWNLOAD_URL = "https://scraperapi.thordata.com/download"
TASK_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,200}\Z")
_SENSITIVE = re.compile(
    r"^(api[_-]?key|token|access[_-]?token|authorization|sign|password|secret)$", re.I
)
_MESSAGES = {
    "invalid_parameters": "Invalid Web Scraper parameters.",
    "schema_invalid": "Web Scraper schema is incompatible.",
    "schema_unavailable": "Web Scraper schema is unavailable.",
    "product_unavailable": "This Web Scraper product is unavailable.",
    "submission_unknown": "Submission outcome is unknown. Check Thordata tasks before retrying.",
    "submission_failed": "Web Scraper submission was rejected.",
    "poll_failed": "Web Scraper task status could not be verified.",
    "scrape_failed": "Web Scraper task or all returned records failed.",
    "download_url_invalid": "Invalid Web Scraper download address.",
    "download_failed": "Web Scraper results could not be downloaded.",
    "invalid_result": "Invalid Web Scraper JSON records.",
    "wait_timeout": "Web Scraper wait expired. Check Thordata tasks before retrying.",
    "protocol_error": "Incompatible Web Scraper response.",
    "authentication_failed": "Web Scraper authentication failed.",
    "permission_denied": "Web Scraper permission was denied.",
    "insufficient_balance": "Web Scraper balance is insufficient.",
    "request_failed": "Web Scraper request failed.",
}


def _redact_text(value, secrets):
    text = value
    for secret in sorted({str(s) for s in secrets if s}, key=len, reverse=True):
        text = text.replace(secret, "[REDACTED]")
        for encoded in {quote(secret, safe=""), quote_plus(secret)}:
            text = re.sub(re.escape(encoded), "[REDACTED]", text, flags=re.I)
    text = re.sub(
        r"https?://[^\s\"<>]+",
        lambda match: (
            "[REDACTED URL]" if re.search(r"(?:api_key|token|sign)=", match[0], re.I) else match[0]
        ),
        text,
        flags=re.I,
    )
    return re.sub(
        r"\b(?:authorization[\"']?\s*+:\s*+Bearer\s++|"
        r"(?:api[_-]?key|access[_-]?token|sign|token|password|secret)[\"']?\s*+[:=]\s*+[\"']?)"
        r"[^\s,;\"'}]+",
        "[REDACTED]",
        text,
        flags=re.I,
    )


def redact(value, secrets, *, check=None):
    if check is not None:
        check()
    if isinstance(value, str):
        return _redact_text(value, secrets)
    if isinstance(value, list):
        return [redact(item, secrets, check=check) for item in value]
    if isinstance(value, Mapping):
        return {
            _redact_text(str(k), secrets): redact(v, secrets, check=check)
            for k, v in value.items()
            if not _SENSITIVE.fullmatch(str(k))
        }
    return value


class WebScraperError(RuntimeError):
    def __init__(
        self,
        code,
        stage,
        *,
        task_id=None,
        spider_id=None,
        reason=None,
        secrets=(),
        service_code=None,
    ):
        self.error_code = code if code in _MESSAGES else "request_failed"
        self.stage = stage
        self.task_id = (
            task_id
            if (
                isinstance(task_id, str)
                and TASK_ID_PATTERN.fullmatch(task_id)
                and not any(s in task_id for s in secrets if s)
            )
            else None
        )
        self.spider_id = (
            spider_id
            if (
                isinstance(spider_id, str)
                and TASK_ID_PATTERN.fullmatch(spider_id)
                and not any(s in spider_id for s in secrets if s)
            )
            else None
        )
        self.service_code = (
            redact(service_code, secrets) if type(service_code) in {str, int} else None
        )
        try:
            detail = str(redact(reason, secrets)) if reason is not None else ""
        except Exception:
            detail = ""
        detail = " ".join(_redact_text(detail, secrets).split())[:280]
        message = f"{_MESSAGES[self.error_code]} Stage: {stage}."
        if self.task_id:
            message += f" Task ID: {self.task_id}."
        if detail:
            message += f" {detail}"
        super().__init__(_redact_text(message, secrets)[:512])


def business_error(code, fallback="request_failed"):
    if str(code) in {"401", "10013", "10014", "10047", "10048"}:
        return "authentication_failed"
    if str(code) == "402":
        return "insufficient_balance"
    if str(code) == "403":
        return "permission_denied"
    return fallback


def decode_json(body, *, stage, task_id=None, spider_id=None, check=None):
    try:
        text = body.decode("utf-8") if isinstance(body, bytes) else body
        decoder = json.JSONDecoder()
        index, values = 0, []
        while index < len(text):
            if check is not None:
                check()
            if text[index].isspace():
                index += 1
                continue
            value, index = decoder.raw_decode(text, index)
            validate_json_tree(value, max_depth=64, check=check)
            values.append(value)
        if len(values) == 1:
            return values[0]
        if stage == "download" and values and all(isinstance(v, list) for v in values):
            return [item for value in values for item in value]
    except (ValueError, TypeError, UnicodeError, RecursionError):
        pass
    raise WebScraperError(
        "invalid_result" if stage == "download" else "protocol_error",
        stage,
        task_id=task_id,
        spider_id=spider_id,
    ) from None


def validate_download_url(value, task_id):
    valid = False
    try:
        if isinstance(value, str) and value == value.strip():
            parsed = urlsplit(value)
            pairs = parse_qsl(parsed.query, keep_blank_values=True)
            query = dict(pairs)
            valid = (
                parsed.scheme == "https"
                and parsed.netloc == "scraperapi.thordata.com"
                and parsed.path == "/download"
                and not parsed.fragment
                and not parsed.username
                and not parsed.password
                and len(query) == len(pairs)
                and set(query) <= {"task_id", "type", "api_key"}
                and query.get("task_id") == task_id
                and query.get("type") == "json"
                and not any(ord(c) < 32 for c in value)
            )
    except (ValueError, TypeError):
        pass
    if not valid:
        raise WebScraperError("download_url_invalid", "download_url", task_id=task_id)
    return value


def _meaningful(value):
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        return any(_meaningful(v) for v in value.values())
    if isinstance(value, list):
        return any(_meaningful(v) for v in value)
    return True


def failed_record(row):
    code = row.get("error_code")
    code_failed = code is not None and str(code).strip() not in {"", "0", "200", "0.0", "200.0"}
    error = row.get("error")
    return (
        row.get("success") is False
        or code_failed
        or (error is not False and error != 0 and _meaningful(error))
    )


def parse_result(payload, *, task_id, spider_id, input_keys=(), secrets=(), check=None):
    if check is not None:
        check()
    value = payload
    for _ in range(2):
        if isinstance(value, (str, bytes)):
            value = decode_json(
                value, stage="download", task_id=task_id, spider_id=spider_id, check=check
            )
    try:
        validate_json_tree(value, max_depth=64, check=check)
        safe = redact(value, secrets, check=check)
    except (ValueError, TypeError, RecursionError):
        safe = None
    context = {"task_id": task_id, "spider_id": spider_id, "secrets": secrets}
    rows = safe if isinstance(safe, list) else [safe] if isinstance(safe, dict) else None
    if rows is None or any(not isinstance(row, dict) for row in rows):
        raise WebScraperError("invalid_result", "parse", **context)
    for row in rows:
        if (
            "code" in row
            and {"msg", "message", "data"}.intersection(row)
            and str(row["code"]) not in {"0", "200"}
        ):
            raise WebScraperError(
                business_error(row["code"], "scrape_failed"),
                "parse",
                reason=row.get("msg", row.get("message")),
                service_code=row["code"],
                **context,
            )
    errors = [row for row in rows if failed_record(row)]
    if rows and len(errors) == len(rows):
        raise WebScraperError(
            "scrape_failed",
            "parse",
            reason=errors[0].get("error"),
            service_code=errors[0].get("error_code"),
            **context,
        )
    excluded = set(input_keys) | {
        "input",
        "input_url",
        "url",
        "job_url",
        "keyword",
        "success",
        "error",
        "error_code",
    }
    meaningful = any(
        _meaningful(v)
        for row in rows
        if not failed_record(row)
        for k, v in row.items()
        if k not in excluded
    )
    result = {
        "task_id": task_id,
        "spider_id": spider_id,
        "status": "partial" if errors else "completed" if meaningful else "empty",
        "record_count": len(rows),
        "result": rows,
    }
    if errors:
        result["error_record_count"] = len(errors)
    return redact(result, secrets, check=check)
