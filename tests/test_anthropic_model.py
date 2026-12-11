"""The real model client's tool schemas and replies. No test calls the model: the live check in the README does."""

import json
from typing import Any

import pytest
from anthropic.types import Message
from pydantic import SecretStr

from review_health.agent.anthropic_model import AnthropicModel, strict_schema
from review_health.agent.report import Report
from review_health.agent.tools import SPECS, ListPullRequestsInput
from review_health.config import Settings


def test_a_strict_schema_drops_the_bounds_that_strict_tools_refuse() -> None:
    # The limit's bounds, 1 to 20, leave the schema; the harness still checks them with Pydantic.
    assert strict_schema(ListPullRequestsInput) == {
        "type": "object", "additionalProperties": False, "required": ["order", "limit"],
        "properties": {"order": {"enum": ["longest_wait", "largest", "newest"], "type": "string"},
                       "limit": {"description": "1 to 20.", "type": "integer"}},
    }  # fmt: skip


def test_a_strict_schema_keeps_every_field_and_closes_every_object() -> None:
    schema = strict_schema(Report)
    assert list(schema["properties"]) == ["summary", "checks", "likely_cause", "meaning", "actions"]
    assert schema["additionalProperties"] is False and schema["$defs"]["Check"]["additionalProperties"] is False
    assert '"title"' not in json.dumps(schema)


def test_the_cache_breakpoint_sits_on_the_tools_and_the_system_prompt_only() -> None:
    model = AnthropicModel(SecretStr("fake-model-key-for-tests"), Settings.load({}).agent)
    body = model.request("You investigate one period.", SPECS, [{"role": "user", "content": "Period: one week."}])
    # Tools render before the system prompt, so this one breakpoint caches both: the prefix that every run shares.
    assert body["system"] == [
        {"type": "text", "text": "You investigate one period.", "cache_control": {"type": "ephemeral"}}
    ]
    assert "cache_control" not in body  # no automatic breakpoint on the growing conversation
    assert "cache_control" not in json.dumps(body["messages"]) + json.dumps(body["tools"])
    assert (body["thinking"], body["output_config"]) == ({"type": "adaptive"}, {"effort": "medium"})
    assert [tool["name"] for tool in body["tools"]] == [
        "signal_history",
        "breakdown",
        "list_pull_requests",
        "submit_report",
    ]


async def test_the_text_of_a_turn_leaves_out_the_thinking_and_its_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    model = AnthropicModel(SecretStr("fake-model-key-for-tests"), Settings.load({}).agent)
    message = Message.model_validate({
        "id": "msg_test", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
        "content": [{"type": "thinking", "thinking": "private reasoning", "signature": "sig-for-tests"},
                    {"type": "text", "text": "Reviewers first."},
                    {"type": "tool_use", "id": "toolu_test", "name": "signal_history",
                     "input": {"signal": "prs_opened"}}],
        "stop_reason": "tool_use", "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 5},
    })  # fmt: skip

    async def create(**_: Any) -> Message:
        return message

    monkeypatch.setattr(model._client.messages, "create", create)
    reply = await model.turn("You investigate one period.", SPECS, [{"role": "user", "content": "One week."}])
    await model.aclose()
    assert reply.text == "Reviewers first." and [call.name for call in reply.calls] == ["signal_history"]
