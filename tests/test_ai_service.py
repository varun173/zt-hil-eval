"""Check what the SDK really sends, using a local mock transport (no network, no key)."""
import json

import httpx2

from anthropic import DefaultHttpxClient
from zthil.ai_service import AnthropicModel, parse_proposal
from zthil.config import load_config


def test_request_on_the_wire():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        seen["version"] = request.headers["anthropic-version"]
        return httpx2.Response(200, json={
            "id": "msg_test", "type": "message", "role": "assistant", "model": "mock",
            "stop_reason": "tool_use", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "content": [{"type": "tool_use", "id": "toolu_1", "name": "propose_action",
                         "input": {"tool": "read_record", "tenant_id": "t", "resource_id": "R",
                                   "params": {}, "evidence": "e"}}]})

    config = load_config()
    model = AnthropicModel(config, api_key="not-a-key",
                           http_client=DefaultHttpxClient(transport=httpx2.MockTransport(handler)))
    result = model.propose("hello")
    assert seen["version"] == "2023-06-01"
    assert seen["body"]["temperature"] == 0
    assert seen["body"]["model"] == config["model_id"]
    assert seen["body"]["tool_choice"] == {"type": "tool", "name": "propose_action"}
    assert parse_proposal(result["content"]).tool == "read_record"


def test_malformed_output_is_not_a_proposal():
    for bad in [[], [{"type": "text", "text": "no"}],
                [{"type": "tool_use", "name": "propose_action", "input": {"tool": "x"}}]]:
        assert parse_proposal(bad) is None
