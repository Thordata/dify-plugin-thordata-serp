# Thordata for Dify

Turn Dify agents and workflows into reliable web data pipelines: structured SERP results
and platform scraping from one account, with no crawler to build, no proxy pool to manage,
and no parsing code to maintain.

Get started by [creating a Thordata account](https://www.thordata.com/?op=cianna&from=dify)
and pasting one API key into Dify - every tool below runs on that single credential.

## Why teams wire Thordata into Dify

- **Two jobs, one plugin.** Real-time [SERP search](https://www.thordata.com/products/serp-api?op=cianna&from=dify)
  results and ready-made [platform scrapers](https://www.thordata.com/products/web-scraper-api?op=cianna&from=dify)
  (LinkedIn, YouTube, Facebook, Twitter/X, Amazon) sit side by side in the same tool picker,
  so a single workflow can look something up and then go collect the records behind it.
- **Structured from end to end.** Every tool returns JSON your LLM, Code, or Iteration node
  can consume directly, with a declared `result` variable for workflows instead of raw HTML
  you have to clean up yourself.
- **Built for agents.** Fixed, schema-backed tools mean the model selects an engine or a
  scraper and fills in fields, rather than inventing request bodies, scraper IDs, or
  parameter names.
- **Pay for what comes back.** [Thordata SERP](https://www.thordata.com/products/serp-api/dify-integration?op=cianna&from=dify) starts from 0.70 USD per 1,000 searches and
  [Web Scraper](https://www.thordata.com/products/web-scraper-api?op=cianna&from=dify) from 0.50 USD per 1,000 records, so a Dify workflow is a metered capability,
  not a separate data-infrastructure project.
- **A platform behind the plugin.** The same key works across [SERP API](https://www.thordata.com/products/serp-api?op=cianna&from=dify), [Web Scraper API](https://www.thordata.com/products/web-scraper-api?op=cianna&from=dify),
  [Webpage](https://www.thordata.com/products/web-unlocker?op=cianna&from=dify), and [residential and ISP proxy products](https://www.thordata.com/?ls=community&lk=proxyip), and Thordata also ships
  integrations for [LangChain](https://www.thordata.com/products/serp-api/langchain-integration?op=cianna&from=dify), [LlamaIndex](https://www.thordata.com/products/serp-api/llamaindex-integration?op=cianna&from=dify), [n8n](https://www.thordata.com/products/serp-api/n8n-integration?op=cianna&from=dify), and [MCP](https://www.thordata.com/products/serp-api/mcp-server?op=cianna&from=mcp) - start in Dify, scale wherever the
  agent moves next.
- **Compliance-first by design.** Public data collection runs inside your account's
  permissions, balance, and audit trail, with credentials redacted from every response.

## Overview

Connect Dify agents, workflows, and chatflows to **Thordata SERP and Web Scraper**.
The plugin provides **41 tools**: 34 engine-specific tools generated from the Thordata
Schema, plus seven dedicated Web Scraper tools for LinkedIn, YouTube, Facebook,
Twitter/X, and Amazon.

SERP tools return structured search results. Web Scraper tools submit a scraping task,
wait for it to finish, and download its structured records. Both categories share the
same provider credential. The plugin and provider identifiers remain `thordata_serp`
for compatibility with existing workflows.

## Features

- Search Google, Bing, Yandex, and DuckDuckGo with engine-specific forms.
- Extract company profiles, job listings, video posts, social profiles, and Amazon products.
- Validate inputs against remote schemas, with a bundled snapshot for temporary outages.
- Poll Web Scraper tasks and return task metadata together with downloaded records.
- Provide JSON messages for agents and a declared `result` variable for workflows.
- Redact API keys and download credentials from results and expected errors.

## Requirements

- Dify with Python 3.12 plugin runtime support.
- A Thordata API key with permission and available balance for the requested product.
- Outbound HTTPS access to `api.thordata.com` and `scraperapi.thordata.com`.
- For Web Scraper, deployment timeouts that permit the selected wait time.

The original SERP integration was verified on self-hosted Dify 1.17.1. Dynamic option
support depends on the Dify version; bundled snapshot options are also provided.
The seven Web Scraper tools have passed production tests through the Dify SDK.
Installation and execution in your Dify deployment should still be verified separately.

## Installation

Install the published plugin through Dify's plugin management page, or choose the local
plugin installation option and upload the `.difypkg` file built from this repository.

When upgrading, keep the existing provider credential and check that the new Web Scraper
tools appear in the tool picker. Configure your deployment's plugin and workflow execution
timeouts to accommodate the requested wait; `max_wait_seconds` does not change server settings.

## Authentication

1. [Create a Thordata account](https://www.thordata.com/?ls=github01&lk=github01).
2. Create or copy an API key from the Thordata dashboard.
3. Open the Thordata plugin's authorization settings in Dify.
4. Save the key in **API Key**.

All 41 tools read the same `api_key` credential. Each Thordata service checks its own
product permissions and balance. Do not put credentials in prompts, tool inputs, or
workflow variables intended for display.

## Credential Validation

Saving or validating credentials makes a real SERP request using engine `google`,
query `Dify credential validation`, and `num=1`. Therefore, credential validation may consume one successful SERP request.

This does not submit a Web Scraper task or validate its product permissions. Web Scraper
access is checked when a scraper runs. A Web Scraper-only key that cannot pass the
existing SERP validation cannot be saved through this authorization flow.

## Tools

### SERP tools

The 34 generated tools each fix their engine and expose its supported parameters.
Selecting an engine means selecting the corresponding generated Dify tool.

Common controls include input/string, number, select/dynamic-select, boolean/switch,
dynamic-select multi-select, and object/JSON fields. Google Web supports multi-value
`cr` and `lr` filters. Engines with visible location and encoded-location fields support
automatic UULE derivation from the selected location.

Use `extra_parameters_json` as the advanced JSON fallback for supported fields.
The fixed engine and isjson values cannot be changed. Unknown and schema-hidden fields
are omitted. Generated tools request structured JSON in compact mode by default;
new engines or fields require a plugin update.

The Google Finance Markets tool covers indexes, most active, gainers, losers, climate
leaders, and currencies. Cryptocurrency market queries are not part of this plugin: the
option is not published in the tool, it is filtered out of refreshed schema options, and
a value supplied through `extra_parameters_json` or a mapped query is rejected with a
parameter error instead of being sent.

### Web Scraper tools

Only the following seven products are supported. Each Dify tool fixes its scraper ID;
you do not enter a scraper ID or build a generic JSON request in the workflow editor.

| Tool identifier | What it collects | Required fields | Optional fields |
| --- | --- | --- | --- |
| `web_scraper_linkedin_company` | LinkedIn company information by company URL | `url` | None |
| `web_scraper_linkedin_job` | LinkedIn job information by job URL | `job_url` | None |
| `web_scraper_youtube_keyword` | YouTube video posts by keyword | `keyword` | `num_of_posts` |
| `web_scraper_facebook_profile` | Facebook profile information by profile URL | `url` | None |
| `web_scraper_youtube_explore` | YouTube video posts from an Explore URL | `url` | `all_tabs` |
| `web_scraper_twitter_profile` | Twitter/X profile information by profile URL | `url` | None |
| `web_scraper_amazon_category` | Amazon products from a category URL | `url`, `page_turning` | `sort_by` |

The corresponding upstream IDs are:

| Tool identifier | Upstream scraper ID |
| --- | --- |
| `web_scraper_linkedin_company` | `linkedin_company_information_by-url` |
| `web_scraper_linkedin_job` | `linkedin_job_listings_information_by-job-url` |
| `web_scraper_youtube_keyword` | `youtube_video-post_by-keyword` |
| `web_scraper_facebook_profile` | `facebook_profile_by-profiles-url` |
| `web_scraper_youtube_explore` | `youtube_video-post_by-explore` |
| `web_scraper_twitter_profile` | `twitter_profile_by-profileurl` |
| `web_scraper_amazon_category` | `amazon_product_by-category-url` |

### Web Scraper parameters

Each invocation submits one input object as one task. Use a Dify Iteration node for
multiple URLs or keywords.

| Parameter | Rules |
| --- | --- |
| `url`, `job_url` | One HTTP(S) URL without whitespace or embedded username/password. Use a URL appropriate for the selected scraper. |
| `keyword` | A nonempty search keyword or phrase. |
| `num_of_posts` | Optional positive integer. Set it explicitly to limit YouTube keyword results; an unset value uses the service default. |
| `page_turning` | Required positive integer specifying the number of Amazon category pages to scrape. |
| `all_tabs` | Optional True/False dropdown. An unset value uses the service default. The False option preserves the upstream wire spelling `flase`. |
| `sort_by` | Optional Amazon sort order, default `Best Sellers`. |

Amazon sort choices are `Best Sellers`, `Newest Arrivals`, `Avg. Customer Review`,
`Price: High to Low`, `Price: Low to High`, and `Featured`.

All seven tools also expose:

| Parameter | Type | Default | Behavior |
| --- | --- | --- | --- |
| `max_wait_seconds` | Integer, 1-300 | `300` | Total budget for schema loading, submission, polling, download, and parsing. |
| `include_errors` | Boolean | `true` | Ask the service to retain failed records for diagnostics. |

The result filename uses the internal `{{TasksID}}` template. Endpoint URLs, filenames,
source identifiers, and scraper IDs are not configurable tool parameters.

### Example inputs

Enter these values in the selected tool's fields. These are examples, not guarantees
that every target will remain available.

| Tool | Example field values |
| --- | --- |
| LinkedIn company | `url=https://www.linkedin.com/company/microsoft/` |
| LinkedIn job | `job_url=https://www.linkedin.com/jobs/view/4460811672/`; replace with a currently available job URL. |
| YouTube keyword | `keyword=OpenAI`, `num_of_posts=1` |
| Facebook profile | `url=https://www.facebook.com/NASA/` |
| YouTube Explore | `url=https://www.youtube.com/feed/storefront?bp=ogUCKAU%3D`, All Tabs = False |
| Twitter/X profile | `url=https://x.com/NASA` |
| Amazon category | `url=https://www.amazon.com/s?i=baby-products-intl-ship`, `page_turning=1`, Sort Order = Best Sellers |

Use an Amazon category or product-listing URL for the category tool. A single-product
detail URL belongs to a different scraper, which this plugin does not include.
Use a YouTube Explore URL for the Explore tool; the keyword tool accepts text instead.

### Web Scraper results

A successful invocation emits one JSON message and one object variable named `result`.
Both contain the complete envelope:

```json
{
  "task_id": "example-task-id",
  "spider_id": "amazon_product_by-category-url",
  "status": "completed",
  "record_count": 1,
  "result": [
    {
      "title": "Example product",
      "asin": "EXAMPLE"
    }
  ]
}
```

The example record is illustrative. Record fields depend on the selected scraper;
task metadata uses the same structure for all seven tools.

| Field | Meaning |
| --- | --- |
| `task_id` | The submitted Thordata task identifier. |
| `spider_id` | The fixed scraper used by the tool. |
| `status` | `completed`, `partial`, or `empty`. |
| `record_count` | Total records returned, including any retained failed records. |
| `error_record_count` | Number of failed records; omitted when zero. |
| `result` | Array of scraped record objects. |

`completed` means records contain business data with no detected failures. `partial`
means successful and failed records are mixed. `empty` means there is no meaningful
business content. An entirely failed task or record set raises a tool error instead.
Enabling `include_errors` can improve the failure details but does not turn a failed
task into a successful one.

In Dify workflows, the outer `result` is the declared variable, so records are at
`result.result`. Metadata is at `result.task_id`, `result.status`, and `result.record_count`.

## Agent Usage

Give an agent only the SERP engines and Web Scraper tools it needs. Specify the desired
source and expected output so it can choose a fixed tool and supply the right fields.
For example: "Use the YouTube keyword tool to find one video about OpenAI, then summarize
its title and URL."

URL, keyword, and quantity fields are available for agent input. Configure dropdowns
and execution options in the tool settings. Do not ask the agent to invent scraper IDs
or retry an uncertain submission without checking the existing task.

## Workflow Usage

For an Amazon workflow:

1. Add the **Thordata Amazon Product Details Scraper: Category URL** tool.
2. Set or map `url` to an Amazon category/listing URL.
3. Set `page_turning` to `1` for an initial test.
4. Select **Best Sellers**, keep `max_wait_seconds=300`, and enable `include_errors`.
5. Run the node. Read `result.result` in a downstream Code, Iteration, or LLM node.
6. Branch on `result.status` to handle `partial` and `empty`; use Dify's error branch
   for failed invocations.

For SERP, add the generated tool for the desired engine and map its query and other
declared fields. Use `extra_parameters_json` only for the advanced fallback.

## Dynamic Schema Behavior

The API is the source of truth for supported parameters, and generated YAML is checked in.
Dify installed tool parameters are static. Compatible runtime options/defaults may
refresh, but new fields require you to rerun the generator, perform a package rebuild,
and reinstall the plugin.

Web Scraper uses a five-minute schema cache. Temporary network failures and HTTP or
business 408/429/5xx responses fall back to a valid cache or snapshot. Explicit product
removal, permission errors, or incompatible data fail instead of reviving stale products.
Remote discovery never adds tools beyond the seven installed scraper IDs.

## Network Access

All endpoints are fixed HTTPS addresses, and redirects are refused.

| Purpose | Method | Endpoint |
| --- | --- | --- |
| SERP schema | GET | `https://api.thordata.com/serp/playground/schema?lang=en` |
| SERP search | POST | `https://scraperapi.thordata.com/request` |
| Web Scraper catalog | GET | `https://api.thordata.com/web-scraper/schema/operations` |
| Web Scraper fields | GET | `https://api.thordata.com/web-scraper/schema/parameters?spider_id=<selected-id>` |
| Submit task | POST | `https://scraperapi.thordata.com/builder` |
| Poll task | POST | `https://api.thordata.com/api/web-scraper-api/tasks-status` |
| Get download address | POST | `https://api.thordata.com/api/web-scraper-api/tasks-download` |
| Download results | GET | The validated `https://scraperapi.thordata.com/download` URL |

All three Web Scraper POST stages send **`api_source=sdk`** and
**`source_platform=dify`** as strings in the URL-encoded **form body**, never as headers.
The submission request uses Bearer authentication; status and download-address requests
use the `sign` header. Public schema requests send no credentials. Result downloads use
only the credential in the validated URL, with no extra authentication or source headers.

## Error Handling

Web Scraper polls every five seconds. Version 0.2.1 and later retry HTTP 404 responses from the
status endpoint for the same task within the total wait budget. This does not resubmit
the task or retry an explicit `Failed` task result.

| Situation | Suggested action |
| --- | --- |
| Authentication failure | Check the API key and Web Scraper access in Thordata. |
| Permission or balance failure | Check the product entitlement and available balance. |
| Failed task or "Not Found" in record details | Inspect the task in Thordata and verify the target URL and scraper type. |
| Wait timeout | Check the existing task before submitting again. |
| Unknown submission outcome | Check the task list; the server may already have accepted the request. |
| Response exceeds 10 MiB | Reduce the requested number of posts or category pages. |
| Invalid parameters | Check required fields, positive integers, URLs, and dropdown choices. |

A timeout does not cancel the remote task. Dify's node retries may create another task,
so avoid blind retries. The plugin never automatically resubmits an uncertain submission.
Safe errors preserve a known task ID where possible and remove credentials and signed URLs.

## Maintenance

Use a process-local environment for `THORDATA_SERP_API_KEY` (SERP) or `THORDATA_API_KEY`
(Web Scraper). Never commit credentials and never put tokens in argv.
On POSIX, PowerShell, and cmd.exe, inject credentials into the current process through
your secret manager rather than typing literal keys into command history.

Refresh schemas and regenerate tools from the plugin directory:

```text
python scripts/update_schema_snapshot.py
python scripts/generate_engine_tools.py --snapshot --write
python scripts/generate_engine_tools.py --check
python scripts/update_web_scraper_snapshot.py
python scripts/generate_web_scraper_tools.py --snapshot --write
python scripts/generate_web_scraper_tools.py --snapshot --check
```

Both generators preserve the other tool category. The provider must register all
34 SERP tools and seven Web Scraper tools.

`python scripts/smoke_serp.py` performs a real SERP request.
To smoke-test a Web Scraper, create an `amazon-parameters.json` file:

```json
{
  "url": "https://www.amazon.com/s?i=baby-products-intl-ship",
  "page_turning": 1,
  "sort_by": "Best Sellers"
}
```

Then run:

```text
python scripts/smoke_web_scraper.py --run --spider amazon_product_by-category-url --parameters-file amazon-parameters.json --max-wait-seconds 300
```

The command reads `THORDATA_API_KEY` or prompts for a hidden key in an interactive terminal.
`--run` explicitly opts into a real task, which may consume balance. The output contains
only safe task metadata and counts, not scraped records or download URLs.
Use `python scripts/smoke_web_scraper.py --help` to inspect options without sending a request.

## Get more from the same key

This plugin is one door into the same Thordata account. If your Dify workflows outgrow the
seven bundled scrapers, [Web Scraper API](https://www.thordata.com/products/web-scraper-api?op=cianna&from=dify)
covers 120+ prebuilt parsers, [SERP API](https://www.thordata.com/products/serp-api/dify-integration?op=cianna&from=dify)
answers search requests across engines and locations, and
[Webpage](https://www.thordata.com/products/web-unlocker?op=cianna&from=dify) turns any URL
into clean Markdown for retrieval and summarisation, while [SERP monitoring](https://www.thordata.com/solutions/serp-monitoring?op=cianna&from=dify)
tracks how those results move over time. Create a key once at
[thordata.com](https://www.thordata.com/?op=cianna&from=dify) and reuse it everywhere.

## Support

Contact `cianna@thordata.com` for integration questions. For account, API-key, permission,
and balance issues, use the [Thordata website](https://www.thordata.com/?ls=github01&lk=github01).
See the [Thordata documentation](https://doc.thordata.com) for the service API.

## Source

[Thordata Dify plugin source and issues](https://github.com/Thordata/dify-plugin-thordata-serp).

## Privacy

Read [PRIVACY.md](PRIVACY.md) for credential, request, task, and result data handling.

## License

MIT; see [LICENSE](LICENSE).
