"""Regression tests for the publishing policy that keeps blocked capabilities out.

The Dify review blocked 0.2.1 because ``google_finance_markets`` exposed a
cryptocurrency market option.  One engine field can reach the wire through the
static dropdown, the runtime dropdown refresh, ``extra_parameters_json``, and a
mapped query value, so every layer is covered here.
"""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from thordata_serp.policy import (  # noqa: E402
    BLOCKED_OPTION_VALUES,
    assert_allowed,
    clean_label,
    sanitize_schema,
)
from thordata_serp.schema import SchemaRepository, validate_schema_payload  # noqa: E402
from thordata_serp.serializer import ParameterError  # noqa: E402
from thordata_serp.service import ThordataSerpService  # noqa: E402

BLOCKED_ENGINE = "google_finance_markets"
BLOCKED_FIELD = "trend"
BLOCKED_VALUE = "cryptocurrencies"
ALLOWED_VALUES = (
    "indexes",
    "most-active",
    "gainers",
    "losers",
    "climate-leaders",
    "currencies",
)
SHIPPED_SUFFIXES = frozenset({".py", ".yaml", ".yml", ".json", ".md", ".toml", ".txt"})
UNSHIPPED_PARTS = frozenset({"tests", "dist", ".git", "__pycache__", ".venv", ".pytest_cache"})


def _trend_options() -> list[dict[str, str]]:
    labels = {
        "indexes": "Indexes",
        "most-active": "Most Active",
        "gainers": "Gainers",
        "losers": "Losers",
        "climate-leaders": "Climate Leaders",
        BLOCKED_VALUE: "Cryptocurrencies",
        "currencies": "Currencies",
    }
    return [{"label": label, "value": value} for value, label in labels.items()]


def _payload(**engine_overrides: Any) -> dict[str, Any]:
    engine = {
        "key": BLOCKED_ENGINE,
        "name": "Markets",
        "query_field": BLOCKED_FIELD,
        "groups": [
            {
                "key": "parameters",
                "name": "Parameters",
                "fields": [
                    {
                        "key": BLOCKED_FIELD,
                        "label": "Search Query",
                        "type": "options",
                        "control": "select",
                        "visible": True,
                        "required": True,
                        "default_value": "indexes",
                        "options": _trend_options(),
                    }
                ],
            }
        ],
    }
    engine.update(engine_overrides)
    return {
        "code": 0,
        "msg": "ok",
        "data": {
            "schema_version": "1",
            "audience": "is_serp_old=0",
            "default_engine": BLOCKED_ENGINE,
            "categories": [{"key": "finance", "name": "Finance", "engines": [engine]}],
        },
    }


def _validated(**engine_overrides: Any) -> dict[str, Any]:
    return validate_schema_payload(_payload(**engine_overrides))


def _option_values(schema: dict[str, Any]) -> list[str]:
    engines = [
        engine for category in schema["categories"] for engine in category["engines"]
    ] + list(schema.get("engines") or [])
    for engine in engines:
        for group in engine["groups"]:
            for field in group["fields"]:
                return [str(option["value"]) for option in field["options"]]
    raise AssertionError("finance engine not found")


class _Repository:
    """Return a fresh copy, mirroring SchemaRepository's private-copy contract."""

    def __init__(self, schema: dict[str, Any], source: str = "cache") -> None:
        self.schema = schema
        self.source = source
        self.calls = 0

    def current(self) -> tuple[dict[str, Any], str]:
        self.calls += 1
        return deepcopy(self.schema), self.source


class _Client:
    api_key = "synthetic-key"

    def __init__(self) -> None:
        self.forms: list[dict[str, Any]] = []

    def request(self, form: dict[str, Any]) -> tuple[int, bytes]:
        self.forms.append(dict(form))
        return 200, b'{"data":{"markets":[{"trend":"indexes"}]}}'


class _SchemaClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def fetch(self) -> dict[str, Any]:
        return deepcopy(self.payload)


class _Snapshot:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.text = json.dumps(payload)

    def read_text(self, *, encoding: str) -> str:
        assert encoding == "utf-8"
        return self.text


def _service(schema: dict[str, Any] | None = None, **kwargs: Any) -> ThordataSerpService:
    return ThordataSerpService(
        "synthetic-key",
        schema_repository=_Repository(schema if schema is not None else _validated()),
        serp_client=_Client(),
        **kwargs,
    )


def test_sanitize_schema_drops_blocked_option_and_keeps_the_default() -> None:
    schema = _validated()

    sanitize_schema(schema)

    assert _option_values(schema) == list(ALLOWED_VALUES)
    field = schema["categories"][0]["engines"][0]["groups"][0]["fields"][0]
    assert field["default_value"] == "indexes"
    assert field["required"] is True


def test_sanitize_schema_is_idempotent_and_leaves_other_engines_untouched() -> None:
    schema = _validated()
    other = deepcopy(schema["categories"][0]["engines"][0])
    other.update({"key": "google", "name": "Search", "query_field": "trend"})
    schema["engines"] = [other]

    sanitize_schema(schema)
    sanitize_schema(schema)

    assert _option_values(schema) == list(ALLOWED_VALUES)
    assert _option_values({"categories": [], "engines": [other]}) == [
        option["value"] for option in _trend_options()
    ]


def test_sanitize_schema_cleans_placeholder_option_and_field_labels() -> None:
    schema = _validated()
    field = schema["categories"][0]["engines"][0]["groups"][0]["fields"][0]
    field["options"][0]["label"] = "Audiobooks - undefined"
    field["options"][1]["label"] = "Comics - undefined"
    field["label"] = "Books - undefined"

    sanitize_schema(schema)

    assert field["options"][0]["label"] == "Audiobooks"
    assert field["options"][1]["label"] == "Comics"
    assert field["label"] == "Books"


def test_clean_label_keeps_real_hierarchy_and_untouched_labels() -> None:
    assert clean_label("Books - Travel - undefined") == "Books - Travel"
    assert clean_label("Books - Travel - Europe") == "Books - Travel - Europe"
    assert clean_label("undefined") == "undefined"
    assert clean_label(None) is None


def test_policy_table_only_blocks_one_engine_field() -> None:
    assert {BLOCKED_ENGINE: {BLOCKED_FIELD: {BLOCKED_VALUE}}} == BLOCKED_OPTION_VALUES


def test_service_schema_exit_never_exposes_the_blocked_option() -> None:
    schema = _validated()
    service = ThordataSerpService(
        "synthetic-key",
        schema_repository=_Repository(schema),
        serp_client=_Client(),
    )

    result = service.get_engine_schema(BLOCKED_ENGINE)

    field = result["engine"]["groups"][0]["fields"][0]
    assert [option["value"] for option in field["options"]] == list(ALLOWED_VALUES)
    # The repository copy is sanitized, not the caller's validated document.
    assert BLOCKED_VALUE in _option_values(schema)


def test_schema_repository_refresh_is_sanitized_at_the_service_boundary() -> None:
    payload = _payload()
    repository = SchemaRepository(_SchemaClient(payload), _Snapshot(payload))
    service = ThordataSerpService(
        "synthetic-key",
        schema_repository=repository,
        serp_client=_Client(),
    )

    remote = service.get_engine_schema(BLOCKED_ENGINE)
    cached = service.get_engine_schema(BLOCKED_ENGINE)

    for result in (remote, cached):
        field = result["engine"]["groups"][0]["fields"][0]
        assert BLOCKED_VALUE not in [option["value"] for option in field["options"]]


@pytest.mark.parametrize(
    "value",
    [BLOCKED_VALUE, "Cryptocurrencies", " cryptocurrencies ", "CRYPTOCURRENCIES"],
)
def test_extra_parameters_json_cannot_inject_the_blocked_value(value: str) -> None:
    service = _service()

    with pytest.raises(ParameterError, match="not available in this plugin"):
        service.search_fixed_engine(
            engine=BLOCKED_ENGINE,
            extra_parameters_json=json.dumps({BLOCKED_FIELD: value}),
        )


@pytest.mark.parametrize(
    "value",
    [BLOCKED_VALUE, "Cryptocurrencies", " cryptocurrencies "],
)
def test_mapped_query_value_cannot_inject_the_blocked_value(value: str) -> None:
    service = _service()

    with pytest.raises(ParameterError, match="not available in this plugin"):
        service.search(engine=BLOCKED_ENGINE, query=value)


def test_default_engine_injection_is_blocked_by_the_serializer() -> None:
    service = _service()

    with pytest.raises(ParameterError, match="not available in this plugin"):
        service.search(engine="", query=BLOCKED_VALUE)


def test_assert_allowed_rejects_variants_and_ignores_other_values() -> None:
    with pytest.raises(ParameterError, match="not available in this plugin"):
        assert_allowed(BLOCKED_ENGINE, {BLOCKED_FIELD: " Cryptocurrencies "})
    with pytest.raises(ParameterError):
        assert_allowed(BLOCKED_ENGINE, {BLOCKED_FIELD: [BLOCKED_VALUE]})

    assert_allowed("google", {BLOCKED_FIELD: BLOCKED_VALUE})
    assert_allowed(BLOCKED_ENGINE, {BLOCKED_FIELD: "indexes"})
    assert_allowed(BLOCKED_ENGINE, {})
    assert_allowed(BLOCKED_ENGINE, {"trend": None})


@pytest.mark.parametrize("value", ALLOWED_VALUES)
def test_allowed_market_values_still_serialize(value: str) -> None:
    client = _Client()
    service = ThordataSerpService(
        "synthetic-key",
        schema_repository=_Repository(_validated()),
        serp_client=client,
    )

    result = service.search_fixed_engine(
        engine=BLOCKED_ENGINE,
        parameters={BLOCKED_FIELD: value},
    )

    assert client.forms[0][BLOCKED_FIELD] == value
    assert client.forms[0]["engine"] == BLOCKED_ENGINE
    assert result["ok"] is True


def test_default_market_value_still_serializes() -> None:
    client = _Client()
    service = ThordataSerpService(
        "synthetic-key",
        schema_repository=_Repository(_validated()),
        serp_client=client,
    )

    service.search_fixed_engine(engine=BLOCKED_ENGINE)

    assert client.forms[0][BLOCKED_FIELD] == "indexes"


def _shipped_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in SHIPPED_SUFFIXES:
            continue
        if UNSHIPPED_PARTS.intersection(path.relative_to(ROOT).parts):
            continue
        files.append(path)
    return files


def test_generated_tools_and_snapshot_ship_no_blocked_capability() -> None:
    for path in sorted((ROOT / "tools" / "generated").glob("*.yaml")):
        content = path.read_text(encoding="utf-8").lower()
        assert BLOCKED_VALUE not in content, path
        assert " - undefined" not in content, path

    snapshot = (ROOT / "thordata_serp" / "serp-schema.snapshot.json").read_text(encoding="utf-8")
    assert BLOCKED_VALUE not in snapshot.lower()
    assert " - undefined" not in snapshot


def test_shipped_tree_mentions_the_blocked_value_only_in_the_policy_module() -> None:
    offenders = [
        path.relative_to(ROOT).as_posix()
        for path in _shipped_files()
        if BLOCKED_VALUE in path.read_text(encoding="utf-8", errors="replace").lower()
        and path.name != "policy.py"
    ]

    assert offenders == []
