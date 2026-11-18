import json

from scripts.smoke_web_scraper import main


def test_no_run_flag_never_submits(capsys):
    def factory(_key):
        raise AssertionError("No submission without --run")

    assert main([], service_factory=factory) == 2
    assert "--run" in capsys.readouterr().out


def test_smoke_prints_only_safe_metadata(monkeypatch, tmp_path, capsys):
    parameters = tmp_path / "parameters.json"
    parameters.write_text(json.dumps({"url": "https://example.com"}), encoding="utf-8")
    monkeypatch.setenv("THORDATA_API_KEY", "test-secret")

    class Service:
        def scrape(self, spider_id, params, **kwargs):
            return {
                "task_id": "task-123",
                "spider_id": spider_id,
                "status": "completed",
                "record_count": 1,
                "result": [{"secret": "test-secret", "private": "record"}],
            }

    assert (
        main(
            [
                "--run",
                "--spider",
                "linkedin_company_information_by-url",
                "--parameters-file",
                str(parameters),
            ],
            service_factory=lambda key: Service(),
        )
        == 0
    )
    output = capsys.readouterr().out
    assert "task-123" in output
    assert "record_count" in output
    assert "test-secret" not in output and "private" not in output
