"""Refresh the seven installed Web Scraper schemas from fixed public endpoints."""

import argparse
import json
import os
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Initialize cooperative sockets before importing schemas that depend on requests.
if __name__ == "__main__" and not {"--help", "-h"}.intersection(sys.argv):
    import dify_plugin  # noqa: F401

from thordata_serp.web_scraper_response import WebScraperError  # noqa: E402
from thordata_serp.web_scraper_schema import (  # noqa: E402
    PRODUCTS,
    SCHEMA_BASE_URL,
    SNAPSHOT_PATH,
    normalize_operations,
    normalize_schema,
)


def validate_snapshot(snapshot):
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("parameters"), dict):
        raise WebScraperError("schema_invalid", "schema")
    if normalize_operations(snapshot.get("operations")) != frozenset(PRODUCTS):
        raise WebScraperError("product_unavailable", "schema")
    return {
        spider_id: normalize_schema(snapshot["parameters"].get(spider_id), spider_id)
        for spider_id in PRODUCTS
    }


def fetch_snapshot(fetch):
    operations = fetch(SCHEMA_BASE_URL + "/operations")
    if normalize_operations(operations) != frozenset(PRODUCTS):
        raise WebScraperError("product_unavailable", "schema")
    operations = deepcopy(operations)
    operations["data"]["operations"] = [
        item for item in operations["data"]["operations"] if item["spider_id"] in PRODUCTS
    ]
    snapshot = {
        "operations": operations,
        "parameters": {
            spider_id: fetch(SCHEMA_BASE_URL + "/parameters?" + urlencode({"spider_id": spider_id}))
            for spider_id in PRODUCTS
        },
    }
    validate_snapshot(snapshot)
    return snapshot


def fetch_remote_snapshot():
    # Use the plugin's cooperative HTTP runtime for standalone maintenance commands.
    import dify_plugin  # noqa: F401

    from thordata_serp.web_scraper_client import WebScraperClient

    client = WebScraperClient("public-schema")
    try:
        return fetch_snapshot(client.fetch_schema)
    finally:
        client.close()


def write_snapshot(snapshot, target):
    validate_snapshot(snapshot)
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(snapshot, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def update_snapshot(fetch, target):
    snapshot = fetch_snapshot(fetch)
    write_snapshot(snapshot, target)
    return snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description="Refresh the seven public Web Scraper schemas.")
    parser.add_argument("--target", type=Path, default=SNAPSHOT_PATH)
    args = parser.parse_args(argv)
    try:
        write_snapshot(fetch_remote_snapshot(), args.target)
    except Exception as error:
        print(f"Web Scraper snapshot update failed: {type(error).__name__}")
        return 1
    print("Updated Web Scraper schema snapshot: 7 products.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
