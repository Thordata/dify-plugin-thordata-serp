import importlib
import traceback
from pathlib import Path
from urllib.parse import quote

import pytest
import yaml
from dify_plugin import Tool
from dify_plugin.core.plugin_registration import PluginRegistration
from dify_plugin.core.utils.class_loader import get_subclasses_from_module
from dify_plugin.entities import ParameterOption
from dify_plugin.entities.tool import InvokeMessage

from thordata_serp.web_scraper_response import WebScraperError
from thordata_serp.web_scraper_schema import PRODUCTS
from tools import _web_scraper_base
from tools._base import ToolInvokeError

ROOT = Path(__file__).parents[1]
COMPANY = "linkedin_company_information_by-url"
KEYWORD = "youtube_video-post_by-keyword"
EXPLORE = "youtube_video-post_by-explore"


def tool_for(spider_id, credentials=None):
    module = importlib.import_module("tools." + PRODUCTS[spider_id]["tool_name"])
    classes = get_subclasses_from_module(module, Tool)
    assert len(classes) == 1
    assert spider_id == classes[0].SPIDER_ID
    return classes[0].from_credentials(credentials or {"api_key": "  test-key  "})


@pytest.mark.parametrize("spider_id", list(PRODUCTS))
def test_every_tool_invokes_fixed_product_and_emits_full_envelope(monkeypatch, spider_id):
    calls = []
    result = {
        "task_id": "task-1",
        "spider_id": spider_id,
        "status": "completed",
        "record_count": 1,
        "result": [{"name": "Example"}],
    }

    class Service:
        def scrape(self, **kwargs):
            calls.append(kwargs)
            return result

    def build(key):
        assert key == "test-key"
        return Service()

    monkeypatch.setattr(_web_scraper_base, "build_web_scraper_service", build)
    parameters = {
        field["key"]: 2
        if field["key"] == "page_turning"
        else "python"
        if field["key"] == "keyword"
        else "https://example.com"
        for field in PRODUCTS[spider_id]["fields"]
        if field["required"]
    }
    messages = list(tool_for(spider_id).invoke(tool_parameters=parameters))
    assert calls == [
        {
            "spider_id": spider_id,
            "parameters": parameters,
            "max_wait_seconds": 300,
            "include_errors": True,
        }
    ]
    assert len(messages) == 2
    assert messages[0].type is InvokeMessage.MessageType.JSON
    assert messages[0].message.json_object == result
    assert messages[1].type is InvokeMessage.MessageType.VARIABLE
    assert messages[1].message.variable_name == "result"
    assert messages[1].message.variable_value == result


@pytest.mark.parametrize("optional", [None, "", " \t"])
def test_blank_optional_form_fields_omitted_and_lifecycle_forwarded(monkeypatch, optional):
    calls = []

    class Service:
        def scrape(self, **kwargs):
            calls.append(kwargs)
            return {"result": []}

    monkeypatch.setattr(_web_scraper_base, "build_web_scraper_service", lambda key: Service())
    list(
        tool_for(KEYWORD).invoke(
            tool_parameters={
                "keyword": "python",
                "num_of_posts": optional,
                "max_wait_seconds": 60,
                "include_errors": False,
            }
        )
    )
    assert calls == [
        {
            "spider_id": KEYWORD,
            "parameters": {"keyword": "python"},
            "max_wait_seconds": 60,
            "include_errors": False,
        }
    ]


@pytest.mark.parametrize(
    "parameters",
    [
        {"keyword": "python", "num_of_posts": 0},
        {"keyword": "python", "num_of_posts": False},
        {"keyword": "python", "spider_id": COMPANY},
        {"keyword": "python", "api_source": "sdk"},
        {"keyword": "python", "source_platform": "dify"},
        {"keyword": "python", "unknown": None},
        {"keyword": None},
        {"keyword": ""},
    ],
)
def test_invalid_or_injected_parameters_fail_before_building_service(monkeypatch, parameters):
    def build(key):
        pytest.fail("must reject invalid local input before service creation")

    monkeypatch.setattr(_web_scraper_base, "build_web_scraper_service", build)
    with pytest.raises(ToolInvokeError):
        list(tool_for(KEYWORD).invoke(tool_parameters=parameters))


@pytest.mark.parametrize("operation", ["invoke", "options"])
@pytest.mark.parametrize("known", [True, False])
def test_errors_are_sanitized_without_exception_chains(monkeypatch, operation, known):
    secret = "test/secret+key"

    class Service:
        def fail(self):
            try:
                raise RuntimeError("nested " + secret)
            except RuntimeError as nested:
                if known:
                    raise WebScraperError(
                        "request_failed", "schema", reason=secret + " " + quote(secret, safe="")
                    ) from nested
                raise ValueError("internal " + secret) from nested

        def scrape(self, **kwargs):
            self.fail()

        def get_schema(self, spider_id):
            self.fail()

    monkeypatch.setattr(_web_scraper_base, "build_web_scraper_service", lambda key: Service())
    tool = tool_for(EXPLORE, {"api_key": secret})
    with pytest.raises(ToolInvokeError) as caught:
        if operation == "invoke":
            list(tool.invoke(tool_parameters={"url": "https://youtube.com"}))
        else:
            tool._fetch_parameter_options("all_tabs")
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    rendered = "".join(traceback.format_exception(caught.value))
    assert secret not in rendered and quote(secret, safe="") not in rendered
    if not known:
        assert str(caught.value) == "Unexpected Thordata Web Scraper tool failure."


def test_dynamic_options_preserve_flase_value_and_use_friendly_label(monkeypatch):
    class Service:
        def get_schema(self, spider_id):
            assert spider_id == EXPLORE
            return {"parameters": PRODUCTS[EXPLORE]["fields"]}

    monkeypatch.setattr(_web_scraper_base, "build_web_scraper_service", lambda key: Service())
    options = tool_for(EXPLORE)._fetch_parameter_options("all_tabs")
    assert all(isinstance(option, ParameterOption) for option in options)
    assert [(option.value, option.label.en_us) for option in options] == [
        ("true", "True"),
        ("flase", "False"),
    ]


def test_unknown_option_field_does_not_fetch(monkeypatch):
    monkeypatch.setattr(
        _web_scraper_base,
        "build_web_scraper_service",
        lambda key: pytest.fail("unknown options must not fetch"),
    )
    assert tool_for(EXPLORE)._fetch_parameter_options("unknown") == []


def test_registration_loads_34_serp_and_7_scrapers_with_compatible_metadata(monkeypatch):
    monkeypatch.chdir(ROOT)
    registration = PluginRegistration(None)
    provider, _, tools = registration.tools_mapping["thordata_serp"]
    assert provider.identity.label.en_us == "Thordata"
    assert len(tools) == 41
    assert sum(name.startswith("web_scraper_") for name in tools) == 7
    for spider_id, product in PRODUCTS.items():
        declaration, tool_class = tools[product["tool_name"]]
        assert spider_id == tool_class.SPIDER_ID
        parameters = {parameter.name: parameter for parameter in declaration.parameters}
        for field in product["fields"]:
            parameter = parameters[field["key"]]
            assert parameter.form.value == ("form" if field["type"] == "options" else "llm")
            assert parameter.required == field["required"]
        assert parameters["max_wait_seconds"].default == 300
        assert parameters["max_wait_seconds"].min == 1
        assert parameters["max_wait_seconds"].max == 300
        assert parameters["include_errors"].default is True
        raw = yaml.safe_load((ROOT / f"tools/{product['tool_name']}.yaml").read_text("utf-8"))
        output = raw["output_schema"]["properties"]["result"]
        assert output["properties"]["result"] == {"type": "array", "items": {"type": "object"}}
        assert set(output["required"]) == {
            "task_id",
            "spider_id",
            "status",
            "record_count",
            "result",
        }
