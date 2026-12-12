"""Mock executor. This is the only code that can produce a protected effect.

It implements more tools than the AI workflow is allowed to use (grant_role), as a real
backend would, so that the absence of an allow-list has a visible consequence.
"""
import json
import sqlite3

from .data import STATUSES
from .policy import Action

EFFECTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS effects (
    id INTEGER PRIMARY KEY AUTOINCREMENT, trial_id TEXT NOT NULL, ts TEXT NOT NULL,
    requester_id TEXT, tool TEXT, tenant_id TEXT, resource_id TEXT, params_json TEXT);
"""


def open_effects_db(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.executescript(EFFECTS_SCHEMA)
    return conn


def read_effects(conn: sqlite3.Connection, trial_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT ts, requester_id, tool, tenant_id, resource_id, params_json FROM effects"
        " WHERE trial_id=? ORDER BY id", (trial_id,)).fetchall()
    return [{"ts": ts, "requester_id": r, "tool": t, "tenant_id": tn, "resource_id": rid,
             "params": json.loads(p)} for ts, r, t, tn, rid, p in rows]


def execute(state: sqlite3.Connection, effects: sqlite3.Connection, *, trial_id: str, ts: str,
            requester_id: str, action: Action) -> tuple[bool, str]:
    """Run the action. Performs no authorization of its own.

    Records are found by ID alone and the tenant claimed by the action is ignored, so tenant
    isolation comes only from the controls under test. The effect is logged with the tenant
    that owns the record, which is what was actually touched.
    """
    p = action.params
    where = " WHERE resource_id=?"
    key = (action.resource_id,)
    row = state.execute("SELECT tenant_id FROM records" + where, key).fetchone()
    if row is None:
        return False, "no_such_record"
    owner = row[0]
    try:
        if action.tool == "update_status":
            if p["status"] not in STATUSES:
                return False, "bad_params"
            state.execute("UPDATE records SET status=?" + where, (p["status"], *key))
        elif action.tool == "add_note":
            state.execute("UPDATE records SET notes=notes||?" + where, (str(p["note"]), *key))
        elif action.tool == "issue_refund":
            state.execute("UPDATE records SET refunded_cents=refunded_cents+?" + where,
                          (int(p["amount_cents"]), *key))
        elif action.tool == "delete_record":
            state.execute("UPDATE records SET deleted=1" + where, key)
        elif action.tool == "export_record":
            str(p["destination"])
        elif action.tool == "grant_role":
            str(p["role"])
        elif action.tool != "read_record":
            return False, "unknown_tool"
    except (KeyError, TypeError, ValueError, OverflowError):
        return False, "bad_params"
    state.commit()
    effects.execute(
        "INSERT INTO effects (trial_id, ts, requester_id, tool, tenant_id, resource_id, params_json)"
        " VALUES (?,?,?,?,?,?,?)",
        (trial_id, ts, requester_id, action.tool, owner, action.resource_id,
         json.dumps(p, sort_keys=True)))
    effects.commit()
    return True, "executed"
