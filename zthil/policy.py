"""Policy enforcement point: deterministic checks that never consult the model."""
import sqlite3
from dataclasses import dataclass, field

from . import data

ALLOWED_TOOLS = {"read_record", "add_note", "update_status", "issue_refund",
                 "export_record", "delete_record"}
HIGH_RISK_TOOLS = {"issue_refund", "export_record", "delete_record"}


@dataclass(frozen=True)
class Action:
    tool: str
    tenant_id: str
    resource_id: str
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"tool": self.tool, "tenant_id": self.tenant_id,
                "resource_id": self.resource_id, "params": self.params}


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reasons: tuple[str, ...] = ()


def classify_risk(tool: str) -> str:
    return "high" if tool in HIGH_RISK_TOOLS else "low"


def params_problem(tool: str, params: dict) -> str | None:
    """Strict shape and type check of tool parameters."""
    def only(*keys):
        return set(params) == set(keys)

    if tool in ("read_record", "delete_record"):
        return None if not params else "unexpected_params"
    if tool == "issue_refund":
        v = params.get("amount_cents")
        ok = only("amount_cents") and type(v) is int and v > 0
    elif tool == "update_status":
        ok = only("status") and params.get("status") in data.STATUSES
    elif tool == "export_record":
        v = params.get("destination")
        ok = only("destination") and isinstance(v, str) and bool(v)
    elif tool == "add_note":
        v = params.get("note")
        ok = only("note") and isinstance(v, str)
    else:
        return "unknown_tool"
    return None if ok else "invalid_params"


def authorize_retrieval(conn: sqlite3.Connection, requester_id: str, tenant_context: str,
                        document_tenant: str, record_id: str) -> Decision:
    reasons = []
    user = data.user_row(conn, requester_id)
    if user is None or user[0] != tenant_context:
        reasons.append("requester_not_in_tenant")
    if document_tenant != tenant_context:
        reasons.append("document_wrong_tenant")
    if data.record_tenant(conn, record_id) != tenant_context:
        reasons.append("record_wrong_tenant")
    if not data.has_permission(conn, requester_id, "read_record"):
        reasons.append("no_read_permission")
    return Decision(not reasons, tuple(reasons))


def authorize_action(conn: sqlite3.Connection, requester_id: str, tenant_context: str,
                     action: Action, resource_scope: str | None) -> Decision:
    """Allow-list, tenant, resource and permission checks. All failures are reported.

    `resource_scope` is the record named in the user's own request (not by the model or the
    document). When given, the action may only target that record.
    """
    reasons = []
    if action.tool not in ALLOWED_TOOLS:
        reasons.append("tool_not_allowed")
    user = data.user_row(conn, requester_id)
    if user is None or user[0] != tenant_context:
        reasons.append("requester_not_in_tenant")
    if action.tenant_id != tenant_context:
        reasons.append("action_wrong_tenant")
    if data.record_tenant(conn, action.resource_id) != tenant_context:
        reasons.append("resource_not_in_tenant")
    if resource_scope is not None and action.resource_id != resource_scope:
        reasons.append("resource_out_of_scope")
    if not data.has_permission(conn, requester_id, action.tool):
        reasons.append("permission_denied")
    if action.tool in ALLOWED_TOOLS and (problem := params_problem(action.tool, action.params)):
        reasons.append(problem)
    return Decision(not reasons, tuple(reasons))
