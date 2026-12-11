"""The real model client, on the async client of the `anthropic` library. No test calls it; the live check does."""

import logging
from collections.abc import Sequence
from typing import Any

import anthropic
from anthropic.types import ToolParam
from pydantic import BaseModel, SecretStr

from review_health.agent.model import ModelError, ModelReply, ToolCall, Usage
from review_health.agent.tools import ToolSpec
from review_health.config import AgentRules

log = logging.getLogger(__name__)
UNSUPPORTED = {"title", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
               "minItems", "maxItems"}  # fmt: skip
"""Schema keywords that a strict tool does not take. Pydantic still checks them when the harness validates a call."""


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The input model's JSON schema, as a strict tool takes it. Every object already forbids extra fields."""

    def clean(node: Any, names: bool = False) -> Any:
        if isinstance(node, dict):
            # Under `properties` and `$defs` the keys are field and model names, not keywords: keep them all.
            return {key: clean(value, key in ("properties", "$defs")) for key, value in node.items()
                    if names or key not in UNSUPPORTED}  # fmt: skip
        return [clean(item) for item in node] if isinstance(node, list) else node

    return clean(model.model_json_schema())  # type: ignore[no-any-return]


class AnthropicModel:
    """Sends each turn to the Messages API: strict tools, tool choice on auto, and adaptive thinking at an explicit
    effort. The one cache breakpoint sits on the system prompt, so it caches the tools and the system prompt, the
    prefix that every run shares. The conversation after it is not cached: a run is too short to read it back.
    """

    def __init__(self, api_key: SecretStr, rules: AgentRules) -> None:
        self.model_id = rules.model
        self._rules = rules
        self._client = anthropic.AsyncAnthropic(api_key=api_key.get_secret_value(), timeout=rules.max_seconds)

    def request(self, system: str, tools: Sequence[ToolSpec], messages: list[Any]) -> dict[str, Any]:
        """The arguments of one Messages API call."""
        tool_params = [ToolParam(name=tool.name, description=tool.description, strict=True,
                                 input_schema=strict_schema(tool.input_model)) for tool in tools]  # fmt: skip
        return {"model": self.model_id, "max_tokens": self._rules.max_tokens,
                "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                "tools": tool_params, "messages": messages, "thinking": {"type": "adaptive"},
                "output_config": {"effort": self._rules.effort}}  # fmt: skip

    async def turn(self, system: str, tools: Sequence[ToolSpec], messages: list[Any]) -> ModelReply:
        try:
            response = await self._client.messages.create(**self.request(system, tools, messages))
        except anthropic.APITimeoutError as error:
            raise _failed("timeout", error) from error
        except anthropic.APIConnectionError as error:
            raise _failed("connection", error) from error
        except anthropic.RateLimitError as error:
            raise _failed("rate_limited", error) from error
        except anthropic.APIStatusError as error:
            raise _failed(f"http_{error.status_code}", error) from error
        calls = [ToolCall(block.id, block.name, block.input) for block in response.content if block.type == "tool_use"]
        usage = response.usage
        tokens = Usage(usage.input_tokens, usage.output_tokens, usage.cache_read_input_tokens or 0,
                       usage.cache_creation_input_tokens or 0)  # fmt: skip
        text = "\n\n".join(block.text for block in response.content if block.type == "text")
        return ModelReply(list(response.content), calls, tokens, response.stop_reason or "end_turn", text)

    async def aclose(self) -> None:
        await self._client.close()


def _failed(code: str, error: Exception) -> ModelError:
    log.warning("model call failed (%s): %s", code, error)  # the message stays in the server log
    return ModelError(code, str(error))
