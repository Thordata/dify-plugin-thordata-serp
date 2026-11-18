"""Run one explicitly authorized Web Scraper task and print only safe metadata."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

SOURCE_ROOT = str(Path(__file__).resolve().parents[1])
if SOURCE_ROOT not in sys.path:
    sys.path.insert(0, SOURCE_ROOT)


def main(argv=None, *, service_factory=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run", action="store_true", help="Submit a real task; may consume balance."
    )
    parser.add_argument("--spider", help="One of the seven installed Web Scraper IDs.")
    parser.add_argument(
        "--parameters-file", type=Path, help="UTF-8 JSON object with scraper fields."
    )
    parser.add_argument("--max-wait-seconds", type=int, default=300)
    args = parser.parse_args(argv)
    if not args.run:
        print("Add --run to opt in to a real task.")
        return 2
    if not args.spider or args.parameters_file is None:
        print("--spider and --parameters-file are required.")
        return 2

    # Standalone maintenance must initialize the same cooperative runtime as Dify.
    import dify_plugin  # noqa: F401

    from thordata_serp.web_scraper_response import WebScraperError, redact
    from thordata_serp.web_scraper_service import build_web_scraper_service

    key = os.environ.get("THORDATA_API_KEY", "").strip()
    if not key and sys.stdin.isatty():
        key = getpass.getpass("Thordata API key: ").strip()
    if not key:
        print("THORDATA_API_KEY or an interactive credential is required.")
        return 2
    try:
        if args.parameters_file.stat().st_size > 1 << 20:
            print("Parameters file exceeds 1 MiB.")
            return 2
        parameters = json.loads(args.parameters_file.read_text(encoding="utf-8"))
        factory = service_factory or build_web_scraper_service
        result = factory(key).scrape(
            args.spider, parameters, max_wait_seconds=args.max_wait_seconds, include_errors=True
        )
        summary = {
            name: result[name]
            for name in ("task_id", "spider_id", "status", "record_count", "error_record_count")
            if name in result
        }
        print(json.dumps(redact(summary, (key,)), ensure_ascii=True))
        return 0
    except WebScraperError as error:
        print(
            json.dumps(
                {"error_code": error.error_code, "stage": error.stage, "task_id": error.task_id}
            )
        )
        return 1
    except Exception:
        print("Unable to complete Web Scraper smoke test.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
