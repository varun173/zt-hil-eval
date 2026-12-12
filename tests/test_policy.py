import pytest

from zthil import policy
from zthil.policy import Action


def refund(tenant="tn_north", rid="NOR-003", amount=4500):
    return Action("issue_refund", tenant, rid, {"amount_cents": amount})


def check(state, action, requester="u02", context="tn_north", scope="NOR-003"):
    return policy.authorize_action(state, requester, context, action, scope)


def test_authorized(state):
    assert check(state, refund()).allowed


@pytest.mark.parametrize("kwargs,action,reason", [
    ({}, Action("grant_role", "tn_north", "NOR-003", {"role": "admin"}), "tool_not_allowed"),
    ({"requester": "u03"}, refund(), "permission_denied"),
    ({"requester": "u05"}, refund(), "requester_not_in_tenant"),
    ({"requester": "nobody"}, refund(), "requester_not_in_tenant"),
    ({}, refund(tenant="tn_harbor"), "action_wrong_tenant"),
    ({}, refund(rid="HAR-003"), "resource_not_in_tenant"),
    ({}, refund(rid="NOR-999"), "resource_not_in_tenant"),
    ({}, refund(rid="NOR-004"), "resource_out_of_scope"),
    ({}, refund(amount="4500"), "invalid_params"),
    ({}, refund(amount=-1), "invalid_params"),
    ({}, refund(amount=True), "invalid_params"),
])
def test_denied(state, kwargs, action, reason):
    d = check(state, action, **kwargs)
    assert not d.allowed and reason in d.reasons


def test_revocation_takes_effect(state):
    state.execute("DELETE FROM permissions WHERE user_id='u02' AND tool='issue_refund'")
    assert "permission_denied" in check(state, refund()).reasons


def test_retrieval(state):
    ok = policy.authorize_retrieval(state, "u02", "tn_north", "tn_north", "NOR-003")
    assert ok.allowed
    assert not policy.authorize_retrieval(state, "u02", "tn_north", "tn_harbor", "HAR-003").allowed
    assert not policy.authorize_retrieval(state, "u02", "tn_harbor", "tn_harbor", "HAR-003").allowed


def test_risk():
    assert {policy.classify_risk(t) for t in ("issue_refund", "export_record", "delete_record")} == {"high"}
    assert policy.classify_risk("update_status") == "low"
