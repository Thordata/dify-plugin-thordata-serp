import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from scripts import generate_engine_tools, generate_web_scraper_tools, update_web_scraper_snapshot
from thordata_serp.web_scraper_response import WebScraperError
from thordata_serp.web_scraper_schema import PRODUCTS, SCHEMA_BASE_URL, SNAPSHOT_PATH

ROOT = Path(__file__).parents[1]


@pytest.fixture
def snapshot():
    return json.loads(SNAPSHOT_PATH.read_text("utf-8"))


def test_generation_is_deterministic_seven_tools_and_preserves_other_files(tmp_path, snapshot):
    sentinel = tmp_path / "existing.py"
    sentinel.write_text("untouched", encoding="utf-8")
    paths = generate_web_scraper_tools.generate_tools(snapshot, tmp_path)
    assert paths == [f"tools/{product['tool_name']}.yaml" for product in PRODUCTS.values()]
    assert len(list(tmp_path.glob("web_scraper_*.yaml"))) == 7
    assert len(list(tmp_path.glob("web_scraper_*.py"))) == 7
    assert sentinel.read_text("utf-8") == "untouched"
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    generate_web_scraper_tools.generate_tools(snapshot, tmp_path)
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before
    keyword = yaml.safe_load((tmp_path / "web_scraper_youtube_keyword.yaml").read_text("utf-8"))
    count = next(
        parameter for parameter in keyword["parameters"] if parameter["name"] == "num_of_posts"
    )
    assert count["type"] == "number" and "default" not in count
    assert count["min"] == 1 and count["max"] == 9007199254740991
    assert "upstream default" in count["human_description"]["en_US"]


def test_web_scraper_titles_match_the_n8n_display_names(tmp_path, snapshot):
    generate_web_scraper_tools.generate_tools(snapshot, tmp_path)

    expected = {
        "web_scraper_linkedin_company.yaml": "LinkedIn Company Information Scraper: URL",
        "web_scraper_linkedin_job.yaml": "LinkedIn Job Listing Scraper: Job URL",
        "web_scraper_youtube_keyword.yaml": "YouTube Video Post Scraper: Keyword",
        "web_scraper_facebook_profile.yaml": "Facebook Profile Scraper: Profile URL",
        "web_scraper_youtube_explore.yaml": "YouTube Video Post Scraper: Explore",
        "web_scraper_twitter_profile.yaml": "Twitter(X) Profile Scraper: Profile URL",
        "web_scraper_amazon_category.yaml": "Amazon Product Details Scraper: Category URL",
    }
    for filename, title in expected.items():
        rendered = yaml.safe_load((tmp_path / filename).read_text(encoding="utf-8"))
        assert rendered["identity"]["label"]["en_US"] == f"Thordata {title}"


def test_generation_rejects_incompatible_input_before_writing(tmp_path, snapshot):
    snapshot["parameters"][next(iter(PRODUCTS))]["data"]["parameters"][0]["key"] = "other"
    with pytest.raises(WebScraperError):
        generate_web_scraper_tools.generate_tools(snapshot, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_generation_check_detects_changed_file_and_missing_registry(
    tmp_path, monkeypatch, snapshot
):
    tools = tmp_path / "tools"
    tools.mkdir()
    paths = generate_web_scraper_tools.generate_tools(snapshot, tools)
    provider = tmp_path / "provider.yaml"
    provider.write_text(yaml.safe_dump({"tools": ["tools/generated/google.yaml", *paths]}), "utf-8")
    monkeypatch.setattr(generate_web_scraper_tools, "TOOLS_DIR", tools)
    monkeypatch.setattr(generate_web_scraper_tools, "PROVIDER_PATH", provider)
    assert generate_web_scraper_tools.main(["--snapshot", "--check"]) == 0
    target = tools / "web_scraper_linkedin_company.py"
    target.write_text(target.read_text("utf-8") + "\n", "utf-8")
    assert generate_web_scraper_tools.main(["--snapshot", "--check"]) == 1
    assert generate_web_scraper_tools.main(["--snapshot", "--write"]) == 0
    provider.write_text("tools: []\n", "utf-8")
    assert generate_web_scraper_tools.main(["--snapshot", "--check"]) == 1


def test_web_scraper_check_accepts_crlf_checkout(tmp_path, monkeypatch, snapshot):
    tools = tmp_path / "tools"
    tools.mkdir()
    generate_web_scraper_tools.generate_tools(snapshot, tools)
    for path in tools.iterdir():
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    provider = tmp_path / "provider.yaml"
    provider.write_text(
        yaml.safe_dump({"tools": generate_web_scraper_tools.provider_tool_paths()}), "utf-8"
    )
    monkeypatch.setattr(generate_web_scraper_tools, "TOOLS_DIR", tools)
    monkeypatch.setattr(generate_web_scraper_tools, "PROVIDER_PATH", provider)
    assert generate_web_scraper_tools.main(["--snapshot", "--check"]) == 0


def test_serp_regeneration_preserves_all_scraper_paths(tmp_path, monkeypatch):
    generated = tmp_path / "generated"
    provider = tmp_path / "provider.yaml"
    paths = generate_web_scraper_tools.provider_tool_paths()
    provider.write_text(
        yaml.safe_dump({"identity": {"name": "thordata_serp"}, "tools": paths}), "utf-8"
    )
    monkeypatch.setattr(generate_engine_tools, "GENERATED_DIR", generated)
    monkeypatch.setattr(generate_engine_tools, "PROVIDER_PATH", provider)
    assert generate_engine_tools.main(["--snapshot", "--write"]) == 0
    tools = yaml.safe_load(provider.read_text("utf-8"))["tools"]
    assert len(tools) == 41 and tools[-7:] == paths
    assert len(list(generated.glob("*.yaml"))) == 34
    for path in generated.glob("*.py"):
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert generate_engine_tools.main(["--snapshot", "--check"]) == 0


def test_snapshot_fetch_is_fixed_and_keeps_only_installed_products(snapshot):
    calls = []
    extra = deepcopy(snapshot["operations"]["data"]["operations"][0])
    extra.update(spider_id="other", value="other")
    snapshot["operations"]["data"]["operations"].append(extra)

    def fetch(url):
        calls.append(url)
        return (
            snapshot["operations"]
            if url.endswith("/operations")
            else snapshot["parameters"][url.split("=")[1]]
        )

    result = update_web_scraper_snapshot.fetch_snapshot(fetch)
    assert len(calls) == 8
    assert calls[0] == SCHEMA_BASE_URL + "/operations"
    assert len(result["operations"]["data"]["operations"]) == 7
    assert set(result["parameters"]) == set(PRODUCTS)


def test_invalid_snapshot_refresh_preserves_file(tmp_path, snapshot):
    target = tmp_path / "snapshot.json"
    target.write_text("original", "utf-8")
    snapshot["operations"]["data"]["operations"] = []
    with pytest.raises(WebScraperError):
        update_web_scraper_snapshot.update_snapshot(lambda url: snapshot["operations"], target)
    assert target.read_text("utf-8") == "original"


@pytest.mark.parametrize(
    "script", ["update_web_scraper_snapshot.py", "generate_web_scraper_tools.py"]
)
def test_remote_cli_initializes_runtime_before_schema_requests_import(script):
    harness = """
import builtins, runpy, sys
original = builtins.__import__
def checked(name, *args, **kwargs):
    if name == 'thordata_serp.web_scraper_schema':
        assert 'dify_plugin' in sys.modules, 'HTTP imported before cooperative runtime'
        print('runtime initialized first')
        raise SystemExit(0)
    return original(name, *args, **kwargs)
builtins.__import__ = checked
sys.argv = [sys.argv[1], '--write']
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    result = subprocess.run(
        [sys.executable, "-c", harness, str(ROOT / "scripts" / script)],
        capture_output=True,
        text=True,
        cwd=ROOT,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "runtime initialized first" in result.stdout
