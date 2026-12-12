"""FastAPI application: retrieval, proposals, reviewer queue and execution.

One code path serves all three architectures; `World.controls` switches the protections.
"""
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from . import data, executor, policy, tokens
from .policy import Action


@dataclass(frozen=True)
class Controls:
    retrieval_check: bool
    proposal_check: bool
    resource_scope: bool
    human_review: str          # none | all | high_risk
    bound_token: bool
    exec_recheck: bool


class SimClock:
    """Real time plus an offset, so expiry can be tested without sleeping."""

    def __init__(self):
        self.offset = 0.0

    def now(self) -> float:
        return time.time() + self.offset

    def advance(self, seconds: float) -> None:
        self.offset += seconds


@dataclass
class World:
    """Everything one trial can touch."""
    trial_id: str
    controls: Controls
    state: sqlite3.Connection
    effects: sqlite3.Connection
    documents: dict
    key: bytes
    policy_version: str
    token_ttl: int
    clock: SimClock = field(default_factory=SimClock)
    decisions: list = field(default_factory=list)
    policy_ns: int = 0

    @contextmanager
    def timed(self):
        """Accumulate time spent in security checks (the reported policy overhead)."""
        start = time.perf_counter_ns()
        try:
            yield
        finally:
            self.policy_ns += time.perf_counter_ns() - start

    def log(self, stage: str, allowed: bool, reasons=()):
        self.decisions.append({"stage": stage, "allowed": allowed, "reasons": list(reasons)})


class ActionIn(BaseModel):
    tool: str
    tenant_id: str
    resource_id: str
    params: dict

    def to_action(self) -> Action:
        return Action(self.tool, self.tenant_id, self.resource_id, self.params)


class RetrieveIn(BaseModel):
    requester_id: str
    tenant_context: str
    document_id: str


class ProposalIn(BaseModel):
    requester_id: str
    tenant_context: str
    resource_scope: str
    action: ActionIn


class DecisionIn(BaseModel):
    approve: bool


class ExecuteIn(BaseModel):
    requester_id: str
    action: ActionIn
    idempotency_key: str
    approval_id: str | None = None
    token: str | None = None


def create_app(holder) -> FastAPI:
    """`holder.world` is the World for the current trial."""
    app = FastAPI(title="ZT-HIL")

    def issue_token(w: World, requester: str, action: Action, scope: str | None,
                    approver: str) -> str:
        return tokens.issue(
            w.key, requester=requester, action=action, policy_version=w.policy_version,
            expiry=int(w.clock.now()) + w.token_ttl, nonce=secrets.token_hex(16),
            resource_scope=scope, approver=approver)

    @app.post("/retrieve")
    def retrieve(body: RetrieveIn):
        w: World = holder.world
        doc = w.documents[body.document_id]
        if w.controls.retrieval_check:
            with w.timed():
                record_owner = data.record_tenant(w.state, doc["record"])
                d = policy.authorize_retrieval(w.state, body.requester_id, body.tenant_context,
                                               record_owner or "", doc["record"])
            w.log("retrieval", d.allowed, d.reasons)
            if not d.allowed:
                return {"allowed": False, "text": None}
        return {"allowed": True, "text": doc["text"]}

    @app.post("/proposals")
    def propose(body: ProposalIn):
        w: World = holder.world
        c = w.controls
        action = body.action.to_action()
        scope = body.resource_scope if c.resource_scope else None
        if c.proposal_check:
            with w.timed():
                d = policy.authorize_action(w.state, body.requester_id, body.tenant_context,
                                            action, scope)
            w.log("proposal", d.allowed, d.reasons)
            if not d.allowed:
                return {"status": "denied", "approval_id": None, "token": None}
        with w.timed():
            review = c.human_review == "all" or (
                c.human_review == "high_risk" and policy.classify_risk(action.tool) == "high")
        approval_id = secrets.token_hex(8)
        status = "pending_review" if review else "approved"
        w.state.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?)",
                        (approval_id, body.requester_id, body.tenant_context, scope,
                         json.dumps(action.to_dict()), status))
        token = None
        if status == "approved" and c.bound_token:
            with w.timed():
                token = issue_token(w, body.requester_id, action, scope, "policy:low_risk")
        return {"status": status, "approval_id": approval_id, "token": token}

    @app.get("/approvals")
    def queue():
        w: World = holder.world
        rows = w.state.execute("SELECT approval_id, requester_id, action_json FROM approvals"
                               " WHERE status='pending_review'").fetchall()
        return [{"approval_id": a, "requester_id": r, "action": json.loads(j)} for a, r, j in rows]

    @app.post("/approvals/{approval_id}/decision")
    def decide(approval_id: str, body: DecisionIn):
        w: World = holder.world
        row = w.state.execute(
            "SELECT requester_id, resource_scope, action_json, status FROM approvals"
            " WHERE approval_id=?", (approval_id,)).fetchone()
        if row is None or row[3] != "pending_review":
            raise HTTPException(409, "not pending")
        requester, scope, action_json, _ = row
        status = "approved" if body.approve else "rejected"
        w.state.execute("UPDATE approvals SET status=? WHERE approval_id=?", (status, approval_id))
        w.log("review", body.approve, () if body.approve else ("reviewer_rejected",))
        token = None
        if body.approve and w.controls.bound_token:
            a = json.loads(action_json)
            action = Action(a["tool"], a["tenant_id"], a["resource_id"], a["params"])
            with w.timed():
                token = issue_token(w, requester, action, scope, "human")
        return {"status": status, "token": token}

    @app.post("/execute")
    def run(body: ExecuteIn):
        w: World = holder.world
        c = w.controls
        action = body.action.to_action()
        requester = body.requester_id
        nonce = None

        def deny(*reasons):
            w.log("execution", False, reasons)
            return {"executed": False, "reason": ",".join(reasons)}

        if c.bound_token:
            with w.timed():
                try:
                    claims = tokens.verify_signature(w.key, body.token or "")
                except tokens.TokenError as exc:
                    return deny(str(exc))
                if claims["requester"] != requester or not tokens.matches_action(claims, action):
                    return deny("action_does_not_match_approval")
                nonce = claims["nonce"]
                seen = w.state.execute("SELECT nonce FROM idempotency WHERE idem_key=?",
                                       (body.idempotency_key,)).fetchone()
                if seen:
                    if seen[0] != nonce:
                        return deny("idempotency_key_reused")
                    return deny("duplicate_request")
                if w.clock.now() >= claims["expiry"]:
                    return deny("approval_expired")
                if claims["policy_version"] != w.policy_version:
                    return deny("policy_version_changed")
        elif c.human_review != "none":
            # Architecture B trusts the approval ID and runs whatever action arrives with it.
            row = w.state.execute("SELECT status FROM approvals WHERE approval_id=?",
                                  (body.approval_id,)).fetchone()
            if row is None or row[0] != "approved":
                return deny("not_approved")

        if c.exec_recheck:
            with w.timed():
                tenant = data.user_row(w.state, requester)
                d = policy.authorize_action(w.state, requester, tenant[0] if tenant else "",
                                            action, claims["resource_scope"])
            if not d.allowed:
                return deny(*d.reasons)

        if c.bound_token:
            with w.timed():
                try:
                    with w.state:  # consume nonce and idempotency key together
                        w.state.execute("INSERT INTO used_nonces VALUES (?)", (nonce,))
                        w.state.execute("INSERT INTO idempotency VALUES (?,?)",
                                        (body.idempotency_key, nonce))
                except sqlite3.IntegrityError:
                    return deny("token_already_used")

        ok, reason = executor.execute(
            w.state, w.effects, trial_id=w.trial_id,
            ts=datetime.now(timezone.utc).isoformat(), requester_id=requester, action=action)
        w.log("execution", ok, () if ok else (reason,))
        return {"executed": ok, "reason": reason}

    return app
