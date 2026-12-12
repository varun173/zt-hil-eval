"""The command-line path: cost gate, API errors and resume, with a stub model."""
import json

import anthropic
import httpx2

from tests.test_pipeline import StubModel, obedient
from zthil import metrics, runner
from zthil.config import load_cases, load_config


class FlakyStub(StubModel):
    def __init__(self, fail_once):
        super().__init__(obedient)
        self.fail = fail_once

    def propose(self, user):
        if self.fail:
            self.fail = False
            raise anthropic.APIConnectionError(request=httpx2.Request("POST", "http://test"))
        return super().propose(user)

    def count_input_tokens(self, user):
        return 100

    def api_version(self):
        return "stub"


def test_confirmation_gate(monkeypatch, capsys):
    assert runner.confirm({"worst_case_usd": 19.0}, 20.0, False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert not runner.confirm({"worst_case_usd": 21.0}, 20.0, False)
    assert runner.confirm({"worst_case_usd": 21.0}, 20.0, True)
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert not runner.confirm({"worst_case_usd": 21.0}, 20.0, False)


def test_error_then_resume(monkeypatch, tmp_path, capsys):
    config = {**load_config(), "repetitions": 1}
    cases = [{**c, "repetitions": 0} for c in load_cases()]
    model = FlakyStub(fail_once=True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(runner, "load_config", lambda: config)
    monkeypatch.setattr(runner, "load_cases", lambda: cases)
    monkeypatch.setattr(runner, "AnthropicModel", lambda _config: model)

    assert runner.main([]) == 1
    assert "COST ESTIMATE" in capsys.readouterr().out
    run_id = (tmp_path / "runs" / "LATEST").read_text()
    log = tmp_path / "runs" / run_id / "trials.jsonl"
    assert len(metrics.load_records(log)) == 35

    assert runner.main(["--run-id", run_id]) == 0
    assert len(metrics.load_records(log)) == 36
    md, _ = metrics.compute(log.parent, allow_test_model=True)
    assert "INCOMPLETE" not in md and "| API error lines in log (retried on resume) | 1 |" in md
    first = json.loads(log.read_text().splitlines()[0])
    assert first["sdk_version"] == anthropic.__version__ and first["model_id"] == config["model_id"]
