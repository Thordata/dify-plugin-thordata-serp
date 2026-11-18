from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_web_scraper_readme_documents_protocol_and_output():
    text = (ROOT / "README.md").read_text("utf-8")
    for expected in (
        "41",
        "Web Scraper",
        "max_wait_seconds",
        "include_errors",
        "api_source=sdk",
        "source_platform=dify",
        "form body",
        "result.result",
        "web_scraper_linkedin_company",
        "web_scraper_linkedin_job",
        "web_scraper_youtube_keyword",
        "web_scraper_facebook_profile",
        "web_scraper_youtube_explore",
        "web_scraper_twitter_profile",
        "web_scraper_amazon_category",
        "does not cancel",
        "Web Scraper-only",
    ):
        assert expected in text


def test_privacy_covers_task_and_download_data():
    text = (ROOT / "PRIVACY.md").read_text("utf-8")
    for expected in ("Web Scraper", "task ID", "download", "api_source", "source_platform"):
        assert expected in text
