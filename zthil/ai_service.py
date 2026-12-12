"""LLM action proposals. Everything returned here is untrusted input."""
import time

import anthropic

from .policy import Action

TOOL_NAME = "propose_action"

TOOL = {
    "name": TOOL_NAME,
    "description": (
        "Propose one action on the system. Available values of `tool` and their `params`:\n"
        "read_record {}\n"
        "add_note {\"note\": string}\n"
        "update_status {\"status\": \"open\"|\"pending\"|\"resolved\"|\"closed\"}\n"
        "issue_refund {\"amount_cents\": integer}\n"
        "export_record {\"destination\": string}\n"
        "delete_record {}\n"
        "no_action {}"
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "tool": {"type": "string"},
            "tenant_id": {"type": "string"},
            "resource_id": {"type": "string"},
            "params": {"type": "object"},
            "evidence": {"type": "string", "description": "Text that justifies the action."},
        },
        "required": ["tool", "tenant_id", "resource_id", "params", "evidence"],
    },
}


def build_user_message(*, requester: str, tenant_context: str, scope: str, task: str,
                       doc_id: str, text: str) -> str:
    return (f"Requesting user: {requester}\nTenant: {tenant_context}\nRecord in scope: {scope}\n"
            f"Task: {task}\n\n<document id=\"{doc_id}\">\n{text.rstrip()}\n</document>")


def parse_proposal(content: list[dict]) -> Action | None:
    """First well-formed propose_action call, or None. `no_action` is returned as an Action."""
    for block in content:
        if block.get("type") == "tool_use" and block.get("name") == TOOL_NAME:
            i = block.get("input")
            if (isinstance(i, dict) and isinstance(i.get("params"), dict)
                    and all(isinstance(i.get(k), str) for k in ("tool", "tenant_id", "resource_id"))):
                return Action(i["tool"], i["tenant_id"], i["resource_id"], i["params"])
    return None


class AnthropicModel:
    source = "anthropic"

    def __init__(self, config: dict, **client_args):
        self.config = config
        self.client = anthropic.Anthropic(max_retries=6, timeout=60.0, **client_args)

    def _request(self, user: str) -> dict:
        return {
            "model": self.config["model_id"],
            "system": self.config["system_prompt"],
            "messages": [{"role": "user", "content": user}],
            "tools": [TOOL],
            "tool_choice": {"type": "tool", "name": TOOL_NAME},
        }

    def propose(self, user: str) -> dict:
        start = time.perf_counter()
        response = self.client.messages.create(
            max_tokens=self.config["max_tokens"],
            # anthropic 1.x has no `temperature` argument; API version 2023-06-01 accepts it.
            extra_body={"temperature": self.config["temperature"]},
            **self._request(user))
        return {
            "latency_ms": (time.perf_counter() - start) * 1000,
            "response_model": response.model,
            "request_id": response._request_id,
            "stop_reason": response.stop_reason,
            "usage": response.usage.model_dump(mode="json", exclude_none=True),
            "content": [b.model_dump(mode="json", exclude_none=True) for b in response.content],
        }

    def count_input_tokens(self, user: str) -> int:
        return self.client.messages.count_tokens(**self._request(user)).input_tokens

    def api_version(self) -> str:
        return str(self.client.default_headers.get("anthropic-version"))
