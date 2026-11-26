"""Publishing policy: capability values and labels this plugin never exposes.

The Dify marketplace refuses plugins that ship dedicated cryptocurrency (Web3)
data capabilities.  The upstream Thordata schema exposes such a value on one
engine, and it can reach the wire through three different paths:

1. the static dropdown generated into ``tools/generated/*.yaml``;
2. the dynamic dropdown refreshed from the live schema at run time;
3. ``extra_parameters_json`` or a mapped query value, which the serializer
   passes through after whitespace handling only.

Sanitizing one path is therefore not enough.  ``sanitize_schema`` removes the
blocked capability from every schema copy the plugin serves (and from the
snapshot and generated tools at build time), while ``assert_allowed`` rejects
it on the final outbound parameter set regardless of how it arrived.
"""

from collections.abc import Iterator, Mapping
from typing import Any

# engine key -> field key -> normalized values that must never be exposed.
BLOCKED_OPTION_VALUES: dict[str, dict[str, frozenset[str]]] = {
    "google_finance_markets": {"trend": frozenset({"cryptocurrencies"})},
}

# Upstream label segments that are generator placeholders rather than names.
_PLACEHOLDER_LABEL_SEGMENTS = frozenset({"undefined", "null"})
_LABEL_SEPARATOR = " - "
_DEFAULT_KEYS = ("default", "default_value")


def _normalized(value: Any) -> str:
    """Normalize one capability value the way the policy compares it."""
    return str(value).strip().lower()


def _normalized_values(value: Any) -> list[str]:
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_normalized(item) for item in value]
    return [_normalized(value)]


def _iter_engines(schema: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    for category in schema.get("categories") or []:
        if isinstance(category, Mapping):
            yield from (
                engine for engine in category.get("engines") or [] if isinstance(engine, dict)
            )
    yield from (engine for engine in schema.get("engines") or [] if isinstance(engine, dict))


def _iter_engine_fields(engine: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    for group in engine.get("groups") or []:
        if not isinstance(group, Mapping):
            continue
        yield from (field for field in group.get("fields") or [] if isinstance(field, dict))


def clean_label(value: Any) -> Any:
    """Drop placeholder segments such as ``undefined`` from a display label."""
    if not isinstance(value, str) or _LABEL_SEPARATOR not in value:
        return value
    segments = [segment.strip() for segment in value.split(_LABEL_SEPARATOR)]
    kept = [
        segment
        for segment in segments
        if segment and segment.lower() not in _PLACEHOLDER_LABEL_SEGMENTS
    ]
    if not kept or kept == segments:
        return value
    return _LABEL_SEPARATOR.join(kept)


def sanitize_schema(schema: dict[str, Any]) -> None:
    """Remove blocked option values and placeholder labels in place.

    ``SchemaRepository.current()`` already hands out a private deep copy, so
    callers may mutate the document.  Blocked values are expected to be a
    subset of a field's options, which keeps every sanitized field usable.
    """
    for engine in _iter_engines(schema):
        blocked = BLOCKED_OPTION_VALUES.get(engine.get("key")) or {}
        for field in _iter_engine_fields(engine):
            label = field.get("label")
            cleaned = clean_label(label)
            if cleaned != label:
                field["label"] = cleaned

            options = field.get("options")
            if not isinstance(options, list):
                continue

            forbidden = blocked.get(field.get("key"))
            if forbidden:
                remaining = [
                    option
                    for option in options
                    if not isinstance(option, Mapping)
                    or _normalized(option.get("value", "")) not in forbidden
                ]
                if remaining:
                    field["options"] = remaining
                    options = remaining
                for default_key in _DEFAULT_KEYS:
                    default = field.get(default_key)
                    if default is not None and _normalized(default) in forbidden:
                        field.pop(default_key, None)

            for option in options:
                if not isinstance(option, dict):
                    continue
                option_label = option.get("label")
                cleaned_label = clean_label(option_label)
                if cleaned_label != option_label:
                    option["label"] = cleaned_label


def assert_allowed(engine_key: str, values: Mapping[str, Any]) -> None:
    """Reject blocked values however they reached the outbound parameter set.

    Imported lazily because ``serializer`` imports this module: raising the
    serializer's own ``ParameterError`` keeps one error type across boundaries.
    """
    from .serializer import ParameterError

    blocked = BLOCKED_OPTION_VALUES.get(engine_key)
    if not blocked:
        return
    for key, forbidden in blocked.items():
        if key not in values:
            continue
        if any(value in forbidden for value in _normalized_values(values[key])):
            raise ParameterError(f"{key} value is not available in this plugin")
