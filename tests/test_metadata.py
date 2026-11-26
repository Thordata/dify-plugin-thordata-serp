import importlib.util
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml
from dify_plugin.core.plugin_registration import PluginRegistration
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

ROOT = Path(__file__).resolve().parents[1]


def load_yaml(relative: str) -> dict:
    return yaml.safe_load((ROOT / relative).read_text(encoding="utf-8"))


def load_provider_class() -> type[Any]:
    source = ROOT / "provider" / "thordata_serp.py"
    spec = importlib.util.spec_from_file_location("thordata_serp_provider", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ThordataSerpProvider


def test_manifest_identity_and_marketplace_metadata() -> None:
    manifest = load_yaml("manifest.yaml")

    assert manifest["version"] == "0.2.2"
    assert manifest["type"] == "plugin"
    assert manifest["author"] == "thordata"
    assert manifest["author"].islower()
    assert manifest["name"] == "thordata_serp"
    assert manifest["repo"] == "https://github.com/Thordata/dify-plugin-thordata-serp"
    assert manifest["contact"] == "cianna@thordata.com"
    assert manifest["privacy"] == "PRIVACY.md"
    assert manifest["plugins"]["tools"] == ["provider/thordata_serp.yaml"]
    assert manifest["meta"]["runner"] == {
        "language": "python",
        "version": "3.12",
        "entrypoint": "main",
    }
    assert manifest["network"]["domains"] == [
        "api.thordata.com",
        "scraperapi.thordata.com",
    ]


def test_provider_declares_one_secret_and_all_generated_tools() -> None:
    provider = load_yaml("provider/thordata_serp.yaml")

    assert provider["identity"]["author"] == "thordata"
    assert provider["identity"]["author"].islower()
    assert provider["identity"]["name"] == "thordata_serp"
    assert list(provider["credentials_for_provider"]) == ["api_key"]
    assert provider["credentials_for_provider"]["api_key"]["type"] == "secret-input"
    assert provider["credentials_for_provider"]["api_key"]["required"] is True
    generated = list((ROOT / "tools" / "generated").glob("*.yaml"))
    assert len(generated) == 34
    assert len(provider["tools"]) == 41
    serp_paths = [path for path in provider["tools"] if path.startswith("tools/generated/")]
    assert len(serp_paths) == 34
    assert set(serp_paths) == {f"tools/generated/{path.stem}.yaml" for path in generated}


def test_full_plugin_registration_loads_provider_and_all_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(ROOT)

    registration = PluginRegistration(None)  # type: ignore[arg-type]
    provider, provider_class, tools = registration.tools_mapping["thordata_serp"]

    assert provider.identity.name == "thordata_serp"
    assert provider_class.__name__ == "ThordataSerpProvider"
    provider_data = load_yaml("provider/thordata_serp.yaml")
    expected_names = [Path(path).stem for path in provider_data["tools"]]
    assert list(tools) == expected_names
    assert len(tools) == 41
    assert len([name for name in tools if not name.startswith("web_scraper_")]) == 34
    assert all(tool_class.__name__.endswith("Tool") for _, tool_class in tools.values())


def test_all_declared_assets_and_sources_exist() -> None:
    manifest = load_yaml("manifest.yaml")
    provider = load_yaml("provider/thordata_serp.yaml")

    for asset in (
        manifest["icon"],
        manifest["icon_dark"],
        provider["identity"]["icon"],
        provider["identity"]["icon_dark"],
    ):
        assert (ROOT / "_assets" / asset).is_file()
    assert (ROOT / provider["extra"]["python"]["source"]).is_file()


@pytest.mark.parametrize("credentials", [{}, {"api_key": 123}, {"api_key": "   "}])
def test_provider_rejects_blank_api_keys(credentials: dict[str, object]) -> None:
    provider_class = load_provider_class()
    provider = object.__new__(provider_class)

    with pytest.raises(ToolProviderCredentialValidationError) as captured:
        provider._validate_credentials(credentials)

    assert str(captured.value) == "A Thordata SERP API key is required."


def test_python_and_ruff_configuration_is_bounded() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    assert project["project"]["requires-python"] == ">=3.12,<3.13"
    assert project["project"]["dependencies"] == [
        "dify-plugin>=0.10.2,<0.11.0",
        "requests>=2.32,<3.0",
    ]
    assert project["tool"]["ruff"] == {
        "line-length": 100,
        "target-version": "py312",
        "lint": {"select": ["E", "F", "I", "UP", "B", "SIM"]},
    }


def test_license_and_icons_match_approved_sources() -> None:
    repository_root = ROOT.parent.parent

    assert (ROOT / "LICENSE").read_text(encoding="utf-8").splitlines() == (
        repository_root / "llama" / "LICENSE"
    ).read_text(encoding="utf-8").splitlines()
    assert (ROOT / "_assets" / "icon.svg").read_bytes() == (
        repository_root / "n8n" / "n8n-nodes-thordata" / "nodes" / "Thordata" / "thordata.svg"
    ).read_bytes()
    assert (ROOT / "_assets" / "icon-dark.svg").read_bytes() == (
        repository_root / "n8n" / "n8n-nodes-thordata" / "nodes" / "Thordata" / "thordata.dark.svg"
    ).read_bytes()


def test_dify_package_excludes_development_and_generated_artifacts() -> None:
    exclusions = set((ROOT / ".difyignore").read_text(encoding="utf-8").splitlines())

    assert {
        ".env*",
        ".venv/",
        ".git/",
        ".gitignore",
        ".github/",
        ".idea/",
        ".vscode/",
        ".DS_Store",
        "Thumbs.db",
        "tests/",
        "scripts/",
        "**/__pycache__/",
        "*.py[cod]",
        ".pytest_cache/",
        ".ruff_cache/",
        ".mypy_cache/",
        ".hypothesis/",
        ".coverage",
        ".coverage.*",
        "coverage.xml",
        "htmlcov/",
        "logs/",
        "*.log",
        "build/",
        "dist/",
        "*.egg-info/",
        "*.difypkg",
    } <= exclusions
    assert "pyproject.toml" not in exclusions
    assert "uv.lock" not in exclusions
