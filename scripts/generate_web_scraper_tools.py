"""Generate the seven fixed Dify Web Scraper tools from a validated snapshot."""

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if __name__ == "__main__" and not {"--snapshot", "--help", "-h"}.intersection(sys.argv):
    import dify_plugin  # noqa: F401

from scripts.update_web_scraper_snapshot import (  # noqa: E402
    fetch_remote_snapshot,
    validate_snapshot,
)
from thordata_serp.web_scraper_schema import MAX_INTEGER, PRODUCTS, SNAPSHOT_PATH  # noqa: E402

TOOLS_DIR = ROOT / "tools"
PROVIDER_PATH = ROOT / "provider/thordata_serp.yaml"
_TITLES = {
    "web_scraper_linkedin_company": "LinkedIn Company Information Scraper: URL",
    "web_scraper_linkedin_job": "LinkedIn Job Listing Scraper: Job URL",
    "web_scraper_youtube_keyword": "YouTube Video Post Scraper: Keyword",
    "web_scraper_facebook_profile": "Facebook Profile Scraper: Profile URL",
    "web_scraper_youtube_explore": "YouTube Video Post Scraper: Explore",
    "web_scraper_twitter_profile": "Twitter(X) Profile Scraper: Profile URL",
    "web_scraper_amazon_category": "Amazon Product Details Scraper: Category URL",
}


def provider_tool_paths():
    return [f"tools/{product['tool_name']}.yaml" for product in PRODUCTS.values()]


def _parameter(name, label, description, kind, required=False, form="llm", **extra):
    return {
        "name": name,
        "type": kind,
        "required": required,
        "label": {"en_US": label},
        "human_description": {"en_US": description},
        "llm_description": description,
        "form": form,
        **extra,
    }


def _field(field):
    name = field["key"]
    descriptions = {
        "url": "One HTTP or HTTPS URL to scrape.",
        "job_url": "One HTTP or HTTPS LinkedIn job URL to scrape.",
        "keyword": "A nonempty keyword to search for YouTube videos.",
        "num_of_posts": "Positive integer post count. Leave empty to use the upstream default.",
        "page_turning": "Positive integer number of category pages to scrape.",
        "all_tabs": "Whether to collect all tabs. Leave empty to use the upstream default.",
        "sort_by": "Sort order for the Amazon category results.",
    }
    numeric = name in {"num_of_posts", "page_turning"}
    options = field["type"] == "options"
    kind = "number" if numeric else "dynamic-select" if options else "string"
    parameter = _parameter(
        name,
        field["label"],
        descriptions[name],
        kind,
        required=field["required"],
        form="form" if options else "llm",
    )
    if numeric:
        parameter.update(min=1, max=MAX_INTEGER, precision=0)
    if field["default_value"] is not None:
        parameter["default"] = int(field["default_value"]) if numeric else field["default_value"]
    if options:
        parameter["multiple"] = False
        parameter["options"] = [
            {
                "value": option["value"],
                "label": {
                    "en_US": {"true": "True", "flase": "False"}.get(
                        option["value"], option["label"]
                    )
                    if name == "all_tabs"
                    else option["label"]
                },
            }
            for option in field["options"]
        ]
    return parameter


def _declaration(spider_id, schema):
    name = PRODUCTS[spider_id]["tool_name"]
    title = _TITLES[name]
    parameters = [_field(field) for field in schema["parameters"]]
    parameters.extend(
        [
            _parameter(
                "max_wait_seconds",
                "Maximum Wait (seconds)",
                "Wait 1-300 seconds for schema, submission, polling and download. "
                "Timeout does not cancel the remote task.",
                "number",
                form="form",
                default=300,
                min=1,
                max=300,
                precision=0,
            ),
            _parameter(
                "include_errors",
                "Include Error Records",
                "Ask the scraper to retain failed records for diagnostics.",
                "boolean",
                form="form",
                default=True,
            ),
        ]
    )
    return {
        "identity": {"author": "thordata", "name": name, "label": {"en_US": "Thordata " + title}},
        "description": {
            "human": {"en_US": f"Scrape {title} data and return the completed task and records."},
            "llm": f"Scrape {title} using a fixed Thordata Web Scraper product. "
            "Submits one task, waits, and returns structured records.",
        },
        "parameters": parameters,
        "output_schema": {
            "type": "object",
            "properties": {
                "result": {
                    "type": "object",
                    "required": ["task_id", "spider_id", "status", "record_count", "result"],
                    "properties": {
                        "task_id": {"type": "string"},
                        "spider_id": {"type": "string"},
                        "status": {"type": "string", "enum": ["completed", "partial", "empty"]},
                        "record_count": {"type": "integer", "minimum": 0},
                        "error_record_count": {"type": "integer", "minimum": 1},
                        "result": {"type": "array", "items": {"type": "object"}},
                    },
                }
            },
        },
        "extra": {"python": {"source": f"tools/{name}.py"}},
    }


def _source(spider_id):
    name = PRODUCTS[spider_id]["tool_name"]
    class_name = "".join(part.capitalize() for part in name.split("_")) + "Tool"
    return (
        "from collections.abc import Generator\nfrom typing import Any\n\n"
        "from dify_plugin.entities import ParameterOption\n"
        "from dify_plugin.entities.tool import ToolInvokeMessage\n\n"
        "from tools import _web_scraper_base\n\n\n"
        f"class {class_name}(_web_scraper_base.WebScraperTool):\n"
        f'    SPIDER_ID = "{spider_id}"\n\n'
        "    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:\n"
        "        yield from self.invoke_scraper(tool_parameters)\n\n"
        "    def _fetch_parameter_options(self, parameter: str) -> list[ParameterOption]:\n"
        "        return self.fetch_scraper_options(parameter)\n"
    )


def _render(snapshot):
    schemas = validate_snapshot(snapshot)
    files = {}
    for spider_id, schema in schemas.items():
        name = PRODUCTS[spider_id]["tool_name"]
        files[name + ".yaml"] = yaml.safe_dump(
            _declaration(spider_id, schema), allow_unicode=True, sort_keys=False
        )
        files[name + ".py"] = _source(spider_id)
    return files


def generate_tools(snapshot, output_dir):
    files = _render(snapshot)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, content in files.items():
        (output_dir / name).write_text(content, encoding="utf-8", newline="\n")
    return provider_tool_paths()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Generate seven fixed Dify Web Scraper tools.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--snapshot", action="store_true")
    args = parser.parse_args(argv)
    try:
        snapshot = (
            json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
            if args.snapshot
            else fetch_remote_snapshot()
        )
        rendered = _render(snapshot)
        provider = yaml.safe_load(PROVIDER_PATH.read_text(encoding="utf-8"))
        paths = provider_tool_paths()
        if args.check:
            actual = {
                path.name
                for path in TOOLS_DIR.glob("web_scraper_*.*")
                if path.suffix in {".py", ".yaml"}
            }
            if actual != set(rendered):
                print("Web Scraper tool file set differs.")
                return 1
            for name, content in rendered.items():
                if (TOOLS_DIR / name).read_text(encoding="utf-8") != content:
                    print(f"Web Scraper generated file differs: {name}")
                    return 1
            if provider["tools"][-7:] != paths or len(provider["tools"]) != len(
                set(provider["tools"])
            ):
                print("Web Scraper provider registration differs.")
                return 1
        else:
            generate_tools(snapshot, TOOLS_DIR)
            provider["tools"] = [path for path in provider["tools"] if path not in paths] + paths
            if "identity" in provider:
                provider["identity"]["label"] = {"en_US": "Thordata"}
                provider["identity"]["description"] = {
                    "en_US": (
                        "Search the web with structured SERP results and run Web Scraper tasks."
                    )
                }
            credential = provider.get("credentials_for_provider", {}).get("api_key")
            if credential is not None:
                credential["placeholder"] = {"en_US": "Enter your Thordata API key"}
                credential["help"] = {
                    "en_US": "Use your Thordata API key for SERP and Web Scraper. "
                    "Saving credentials verifies SERP access; Web Scraper access is checked on use."
                }
            PROVIDER_PATH.write_text(
                yaml.safe_dump(provider, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
                newline="\n",
            )
    except Exception as error:
        print(f"Web Scraper generation failed: {type(error).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
