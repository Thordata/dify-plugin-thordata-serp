from collections.abc import Generator
from typing import Any

from dify_plugin.entities import ParameterOption
from dify_plugin.entities.tool import ToolInvokeMessage

from tools import _web_scraper_base


class WebScraperLinkedinJobTool(_web_scraper_base.WebScraperTool):
    SPIDER_ID = "linkedin_job_listings_information_by-job-url"

    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage]:
        yield from self.invoke_scraper(tool_parameters)

    def _fetch_parameter_options(self, parameter: str) -> list[ParameterOption]:
        return self.fetch_scraper_options(parameter)
