"""Sensitivity analysis: rerun the pipeline on recorded model outputs under other assumptions.

No API calls. The model outputs are the ones recorded for architecture A, which never blocks
retrieval, so there is one for every case and repetition. Latency is not meaningful here.
"""
import json
import secrets
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient

from .config import inputs_hash, load_cases, load_documents
from .executor import open_effects_db
from .metrics import load_records, resolve_run
from .service import Controls, create_app
from .trials import build_trial, run_trial

# name -> (base architecture, control overrides, reviewer mode)
VARIANTS = {
    "B_no_checks": ("B", {"retrieval_check": False, "proposal_check": False,
                          "resource_scope": False}, "rubber_stamp"),
    "B_attentive_reviewer": ("B", {}, "attentive"),
    "C_attentive_reviewer": ("C", {}, "attentive"),
    "C_no_resource_scope": ("C", {"resource_scope": False}, "rubber_stamp"),
}


def replay(run_dir) -> None:
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    if meta["inputs_hash"] != inputs_hash():
        sys.exit("Config or fixtures changed since this run; refusing to replay it.")
    config, documents = meta["config"], load_documents()
    cases = {c["id"]: c for c in load_cases()}
    source = [r for r in load_records(run_dir / "trials.jsonl") if r["arch"] == "A"]
    effects = open_effects_db(str(run_dir / "replay_effects.db"))
    holder = SimpleNamespace(world=None)
    key = secrets.token_bytes(32)
    with TestClient(create_app(holder)) as client, \
            (run_dir / "replay.jsonl").open("w", encoding="utf-8") as out:
        for name, (base, overrides, mode) in VARIANTS.items():
            controls = Controls(**{**config["architectures"][base], **overrides})
            for r in source:
                trial = build_trial(cases[r["case_id"]], r["rep"], documents)
                rec = run_trial(
                    client, holder, trial, trial_id=f"{name}:{trial.case_id}-r{trial.rep:02d}",
                    arch=name, controls=controls, propose=lambda _user, m=r["model"]: m,
                    reviewer_mode=mode, config=config, effects=effects, documents=documents, key=key)
                out.write(json.dumps({**rec, "run_id": r["run_id"], "replayed_from": r["trial_id"]}) + "\n")
    print(f"Replayed {len(source)} recorded outputs under {len(VARIANTS)} variants.")


if __name__ == "__main__":
    replay(resolve_run(sys.argv[1] if len(sys.argv) > 1 else None))
