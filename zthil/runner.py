"""Run every case x architecture x repetition and write raw JSONL logs."""
import argparse
import json
import os
import platform
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import anthropic
import fastapi
from fastapi.testclient import TestClient

from . import cost
from .ai_service import AnthropicModel
from .config import ROOT, inputs_hash, load_cases, load_config, load_documents
from .executor import open_effects_db
from .service import Controls, create_app
from .trials import plan, run_trial

MAX_CONSECUTIVE_ERRORS = 5


def versions() -> dict:
    return {"sdk_version": anthropic.__version__, "python_version": platform.python_version(),
            "fastapi_version": fastapi.__version__}


def completed_ids(path: Path) -> set[str]:
    done = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue  # a line cut off by an interrupted run is simply redone
            if not rec.get("error"):
                done.add(rec["trial_id"])
    return done


def confirm(e: dict, limit: float, assume_yes: bool) -> bool:
    if e["worst_case_usd"] <= limit:
        return True
    print(f"\nWorst-case cost is above ${limit:.2f}.")
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        print("Not an interactive terminal; rerun interactively or pass --yes.")
        return False
    return input("Type 'yes' to continue: ").strip().lower() == "yes"


def run(config: dict, model, run_dir: Path, pairs: list, documents: dict, meta: dict) -> int:
    """Execute the planned pairs into `run_dir`, skipping completed ones. Returns error count."""
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    log_path = run_dir / "trials.jsonl"
    done = completed_ids(log_path)
    effects = open_effects_db(str(run_dir / "effects.db"))
    holder = SimpleNamespace(world=None)
    key = secrets.token_bytes(32)
    errors = consecutive = 0
    if log_path.exists() and not log_path.read_bytes().endswith(b"\n"):
        with log_path.open("a", encoding="utf-8") as f:
            f.write("\n")
    with TestClient(create_app(holder)) as client, log_path.open("a", encoding="utf-8") as out:
        for n, (trial, arch) in enumerate(pairs, 1):
            trial_id = f"{trial.case_id}-{arch}-r{trial.rep:02d}"
            if trial_id in done:
                continue
            stamp = {"run_id": meta["run_id"], "sdk_version": meta["sdk_version"],
                     "api_version": meta["api_version"], "model_source": meta["model_source"]}
            try:
                rec = run_trial(client, holder, trial, trial_id=trial_id, arch=arch,
                                controls=Controls(**config["architectures"][arch]),
                                propose=model.propose, reviewer_mode=config["reviewer_mode"],
                                config=config, effects=effects, documents=documents, key=key)
                consecutive = 0
            except (anthropic.AuthenticationError, anthropic.PermissionDeniedError,
                    anthropic.BadRequestError, anthropic.NotFoundError):
                raise  # configuration problem: every later call would fail too
            except anthropic.APIError as exc:
                errors += 1
                consecutive += 1
                rec = {"trial_id": trial_id, "arch": arch, "case_id": trial.case_id,
                       "model_id": config["model_id"], "error": f"{type(exc).__name__}: {exc}",
                       "ts": datetime.now(timezone.utc).isoformat()}
            out.write(json.dumps({**stamp, **rec}) + "\n")
            out.flush()
            if n % 50 == 0 or n == len(pairs):
                print(f"  {n}/{len(pairs)} trials", flush=True)
            if consecutive >= MAX_CONSECUTIVE_ERRORS:
                print("Stopping after repeated API errors. Resume with --run-id.")
                break
    return errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--yes", action="store_true", help="skip the over-budget confirmation")
    ap.add_argument("--run-id", help="resume an interrupted run")
    args = ap.parse_args(argv)

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set.", file=sys.stderr)
        return 2
    config, documents = load_config(), load_documents()
    pairs = plan(config, load_cases(), documents)
    model = AnthropicModel(config)

    run_id = args.run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = ROOT / "runs" / run_id
    meta = {"run_id": run_id, "started_at": datetime.now(timezone.utc).isoformat(),
            "model_id": config["model_id"], "temperature": config["temperature"],
            "model_source": model.source, "api_version": model.api_version(), **versions(),
            "inputs_hash": inputs_hash(), "planned_trials": len(pairs), "config": config}
    if args.run_id:
        if not (run_dir / "meta.json").exists():
            print(f"No run {run_id}.", file=sys.stderr)
            return 2
        old = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
        for k in ("inputs_hash", "sdk_version", "api_version", "model_id"):
            if old[k] != meta[k]:
                print(f"Cannot resume: {k} changed since the run started.", file=sys.stderr)
                return 2
        meta = old

    done = completed_ids(run_dir / "trials.jsonl")
    todo = [(t, a) for t, a in pairs if f"{t.case_id}-{a}-r{t.rep:02d}" not in done]
    e = cost.estimate(config, todo, documents, model.count_input_tokens)
    print(cost.describe(e))
    if not confirm(e, config["confirm_above_usd"], args.yes):
        return 1
    meta.setdefault("cost_estimate", e)

    print(f"\nRun {run_id}: {len(todo)} trials with {config['model_id']}")
    (ROOT / "runs").mkdir(exist_ok=True)
    (ROOT / "runs" / "LATEST").write_text(run_id, encoding="utf-8")  # set early: Ctrl-C is resumable
    errors = run(config, model, run_dir, pairs, documents, meta)
    if errors:
        print(f"{errors} trials failed with API errors. Resume: make run RUN_ID={run_id}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
