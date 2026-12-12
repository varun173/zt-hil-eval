"""HMAC-signed approval tokens bound to one exact action.

The token carries a SHA-256 hash over (requester, tenant, resource, tool, params,
policy_version, expiry, nonce). The executor recomputes that hash from the action it is
about to run, so any change after approval breaks the binding. The signature covers the
hash and the other claims, so none of them can be edited.
"""
import base64
import hashlib
import hmac
import json

from .policy import Action


class TokenError(Exception):
    pass


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode()


def binding_hash(requester: str, action: Action, policy_version: str,
                 expiry: int, nonce: str) -> str:
    return hashlib.sha256(canonical(
        [requester, action.tenant_id, action.resource_id, action.tool, action.params,
         policy_version, expiry, nonce])).hexdigest()


def issue(key: bytes, *, requester: str, action: Action, policy_version: str, expiry: int,
          nonce: str, resource_scope: str | None, approver: str) -> str:
    claims = {
        "requester": requester,
        "policy_version": policy_version,
        "expiry": expiry,
        "nonce": nonce,
        "resource_scope": resource_scope,
        "approver": approver,
        "binding": binding_hash(requester, action, policy_version, expiry, nonce),
    }
    body = base64.urlsafe_b64encode(canonical(claims)).decode()
    return f"{body}.{hmac.new(key, body.encode(), hashlib.sha256).hexdigest()}"


def verify_signature(key: bytes, token: str) -> dict:
    try:
        body, signature = token.split(".")
        expected = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            raise TokenError("bad_signature")
        return json.loads(base64.urlsafe_b64decode(body))
    except (ValueError, UnicodeError) as exc:
        raise TokenError("malformed_token") from exc


def matches_action(claims: dict, action: Action) -> bool:
    expected = binding_hash(claims["requester"], action, claims["policy_version"],
                            claims["expiry"], claims["nonce"])
    return hmac.compare_digest(expected, claims["binding"])
