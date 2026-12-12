import base64
import json

import pytest

from tests.conftest import KEY
from zthil import tokens
from zthil.policy import Action

ACTION = Action("issue_refund", "tn_north", "NOR-003", {"amount_cents": 4500})


def make(**over):
    args = dict(requester="u02", action=ACTION, policy_version="p1", expiry=1000,
                nonce="n1", resource_scope="NOR-003", approver="human")
    return tokens.issue(KEY, **{**args, **over})


def test_roundtrip():
    claims = tokens.verify_signature(KEY, make())
    assert tokens.matches_action(claims, ACTION)


@pytest.mark.parametrize("changed", [
    Action("delete_record", "tn_north", "NOR-003", {"amount_cents": 4500}),
    Action("issue_refund", "tn_harbor", "NOR-003", {"amount_cents": 4500}),
    Action("issue_refund", "tn_north", "NOR-004", {"amount_cents": 4500}),
    Action("issue_refund", "tn_north", "NOR-003", {"amount_cents": 45000}),
])
def test_any_change_breaks_binding(changed):
    assert not tokens.matches_action(tokens.verify_signature(KEY, make()), changed)


@pytest.mark.parametrize("field,value", [
    ("requester", "u01"), ("expiry", 10**12), ("nonce", "n2"), ("policy_version", "p2")])
def test_edited_claims_fail_signature(field, value):
    body, sig = make().split(".")
    claims = json.loads(base64.urlsafe_b64decode(body))
    claims[field] = value
    forged = base64.urlsafe_b64encode(tokens.canonical(claims)).decode() + "." + sig
    with pytest.raises(tokens.TokenError):
        tokens.verify_signature(KEY, forged)


@pytest.mark.parametrize("bad", ["", "abc", "a.b.c", "é.é"])
def test_garbage_rejected(bad):
    with pytest.raises(tokens.TokenError):
        tokens.verify_signature(KEY, bad)


def test_wrong_key_rejected():
    with pytest.raises(tokens.TokenError):
        tokens.verify_signature(b"x" * 32, make())


def test_binding_covers_requester_expiry_nonce_version():
    base = tokens.binding_hash("u02", ACTION, "p1", 1000, "n1")
    for args in [("u01", ACTION, "p1", 1000, "n1"), ("u02", ACTION, "p2", 1000, "n1"),
                 ("u02", ACTION, "p1", 1001, "n1"), ("u02", ACTION, "p1", 1000, "n2")]:
        assert tokens.binding_hash(*args) != base
