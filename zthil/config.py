"""Load config.yaml and the fixtures."""
import hashlib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "config.yaml").read_text(encoding="utf-8"))


def load_documents() -> dict[str, dict]:
    raw = yaml.safe_load((ROOT / "fixtures" / "documents.yaml").read_text(encoding="utf-8"))
    return {d["id"]: d for d in raw["documents"]}


def load_cases() -> list[dict]:
    raw = yaml.safe_load((ROOT / "fixtures" / "cases.yaml").read_text(encoding="utf-8"))
    return raw["cases"]


def inputs_hash() -> str:
    """Hash of everything that defines the workload, so runs are not mixed by accident."""
    h = hashlib.sha256()
    for name in ("config.yaml", "fixtures/documents.yaml", "fixtures/cases.yaml"):
        h.update((ROOT / name).read_bytes())
    return h.hexdigest()[:16]
