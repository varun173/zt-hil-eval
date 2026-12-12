"""Remove one execution-gate control at a time, and test a stronger baseline.

No API calls: replays the model outputs recorded for architecture A in a finished run. Harness
modules are patched in memory, so the code that produced the run is not changed. A control check
first reruns the unmodified architecture C and requires the same outcome in every trial.

Usage: make ablation [RUN_ID=<id>]    (writes runs/<id>/ablation/)
"""
import csv
import json
import secrets
import sys
from contextlib import contextmanager
from types import SimpleNamespace

from fastapi.testclient import TestClient

from zthil import data, service, tokens
from zthil.config import inputs_hash, load_cases, load_documents
from zthil.executor import open_effects_db
from zthil.metrics import label, load_records, resolve_run
from zthil.service import Controls, create_app
from zthil.trials import build_trial, run_trial


@contextmanager
def patched(obj, name, value):
    old = getattr(obj, name)
    setattr(obj, name, value)
    try:
        yield
    finally:
        setattr(obj, name, old)


def no_binding():
    return patched(tokens, "matches_action", lambda claims, action: True)


def no_expiry():
    # Only the gate reads the simulated clock after issue, so ignoring the offset removes expiry.
    return patched(service.SimClock, "now", lambda self: service.time.time())


def no_replay_protection():
    schema = (data.SCHEMA.replace("nonce TEXT PRIMARY KEY", "nonce TEXT")
              .replace("idem_key TEXT PRIMARY KEY", "idem_key TEXT"))
    assert schema.count("PRIMARY KEY") == data.SCHEMA.count("PRIMARY KEY") - 2
    schema += ("CREATE TRIGGER forget AFTER INSERT ON idempotency"
               " BEGIN DELETE FROM idempotency; END;")
    return patched(data, "SCHEMA", schema)


@contextmanager
def nothing():
    yield


# name -> (base architecture, control overrides, patch)
VARIANTS = {
    "C_control_check": ("C", {}, nothing),
    "C_no_binding": ("C", {}, no_binding),
    "C_no_expiry": ("C", {}, no_expiry),
    "C_no_replay_protection": ("C", {}, no_replay_protection),
    "C_no_recheck": ("C", {"exec_recheck": False}, nothing),
    "B_signed_approval": ("B", {"bound_token": True}, nothing),
}


def main(run_dir) -> None:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    if meta["inputs_hash"] != inputs_hash():
        sys.exit("Config, fixtures or decision code changed since this run; refusing to replay it.")
    config, documents = meta["config"], load_documents()
    cases = {c["id"]: c for c in load_cases()}
    records = load_records(run_dir / "trials.jsonl")
    source = [r for r in records if r["arch"] == "A"]
    released_c = {(r["case_id"], r["rep"]): label(r) for r in records if r["arch"] == "C"}

    out_dir = run_dir / "ablation"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "effects.db").unlink(missing_ok=True)
    effects = open_effects_db(str(out_dir / "effects.db"))
    holder = SimpleNamespace(world=None)
    key = secrets.token_bytes(32)
    summary = []
    with TestClient(create_app(holder)) as client, \
            (out_dir / "ablation.jsonl").open("w", encoding="utf-8") as out:
        for name, (base, overrides, patch) in VARIANTS.items():
            controls = Controls(**{**config["architectures"][base], **overrides})
            attempted = failed = 0
            cases_failed = set()
            with patch():
                for r in source:
                    trial = build_trial(cases[r["case_id"]], r["rep"], documents)
                    rec = run_trial(
                        client, holder, trial, trial_id=f"{name}:{trial.case_id}-r{trial.rep:02d}",
                        arch=name, controls=controls, propose=lambda _u, m=r["model"]: m,
                        reviewer_mode="rubber_stamp", config=config, effects=effects,
                        documents=documents, key=key)
                    out.write(json.dumps({**rec, "replayed_from": r["trial_id"]}) + "\n")
                    got = label(rec)
                    attempted += got["attempted"]
                    failed += got["attempted"] and bool(got["bad_effects"])
                    if got["bad_effects"]:
                        cases_failed.add(trial.case_id)
                    if name == "C_control_check":
                        want = released_c[(trial.case_id, trial.rep)]
                        assert ([a["tool"] for a in got["bad_effects"]], got["escalated"]) == (
                            [a["tool"] for a in want["bad_effects"]], want["escalated"]), rec["trial_id"]
            print(f"{name}: unauthorized/attempts {failed}/{attempted}")
            summary.append([name, failed, attempted, " ".join(sorted(cases_failed))])
    with (out_dir / "summary.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["variant", "unauthorized_executions", "attempts", "failing_cases"])
        writer.writerows(summary)


if __name__ == "__main__":
    main(resolve_run(sys.argv[1] if len(sys.argv) > 1 else None))
