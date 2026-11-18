"""Adapt fixed Web Scraper inputs and safe output messages to Dify tools."""

from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities import I18nObject, ParameterOption
from dify_plugin.entities.tool import ToolInvokeMessage

from thordata_serp.web_scraper_response import WebScraperError, redact
from thordata_serp.web_scraper_schema import PRODUCTS, validate_parameters
from thordata_serp.web_scraper_service import build_web_scraper_service
from tools._base import ToolInvokeError

_UNEXPECTED_ERROR = "Unexpected Thordata Web Scraper tool failure."


def option_label(key: str, option: dict[str, Any]) -> str:
    if key == "all_tabs":
        return {"true": "True", "flase": "False"}.get(option["value"], option["label"])
    return option["label"]


class WebScraperTool(Tool):
    SPIDER_ID = ""

    def _api_key(self) -> str:
        key = self.runtime.credentials.get("api_key")
        if not isinstance(key, str) or not key.strip():
            raise ToolInvokeError("A Thordata API key is required.")
        return key.strip()

    def invoke_scraper(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        key = self._api_key()
        failure = None
        messages = ()
        try:
            parameters = dict(tool_parameters)
            max_wait_seconds = parameters.pop("max_wait_seconds", 300)
            include_errors = parameters.pop("include_errors", True)
            for field in PRODUCTS[self.SPIDER_ID]["fields"]:
                name = field["key"]
                value = parameters.get(name)
                if not field["required"] and (
                    value is None or isinstance(value, str) and not value.strip()
                ):
                    parameters.pop(name, None)
            # Revalidate original inputs so snapshot defaults do not mask remote changes.
            validate_parameters(self.SPIDER_ID, parameters)
            result = build_web_scraper_service(key).scrape(
                spider_id=self.SPIDER_ID,
                parameters=parameters,
                max_wait_seconds=max_wait_seconds,
                include_errors=include_errors,
            )
            result = redact(result, (key,))
            messages = (
                self.create_json_message(json=result),
                self.create_variable_message(variable_name="result", variable_value=result),
            )
        except WebScraperError as error:
            failure = redact(str(error), (key,))
        except Exception:
            failure = _UNEXPECTED_ERROR
        # Raise outside the handler to keep raw URLs and credentials out of exception chains.
        if failure is not None:
            raise ToolInvokeError(failure) from None
        yield from messages

    def fetch_scraper_options(self, parameter: str | dict[str, Any]) -> list[ParameterOption]:
        key = self._api_key()
        name = parameter if isinstance(parameter, str) else parameter.get("name")
        if not any(
            field["key"] == name and field["type"] == "options"
            for field in PRODUCTS[self.SPIDER_ID]["fields"]
        ):
            return []
        failure = None
        options = []
        try:
            schema = build_web_scraper_service(key).get_schema(self.SPIDER_ID)
            field = next(field for field in schema["parameters"] if field["key"] == name)
            options = [
                ParameterOption(
                    value=option["value"], label=I18nObject(en_US=option_label(name, option))
                )
                for option in field["options"]
            ]
        except WebScraperError as error:
            failure = redact(str(error), (key,))
        except Exception:
            failure = _UNEXPECTED_ERROR
        if failure is not None:
            raise ToolInvokeError(failure) from None
        return options
