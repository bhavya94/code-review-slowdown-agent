"""The model client: one small protocol, and the reply that a client gives."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from review_health.agent.tools import ToolSpec


@dataclass(frozen=True)
class Usage:
    """Tokens of one reply, or of a whole run. `input_tokens` counts only the input that missed the cache."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens,
                     self.cache_read_tokens + other.cache_read_tokens,
                     self.cache_write_tokens + other.cache_write_tokens)  # fmt: skip


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    """One model turn. `content` is the assistant message as the model sent it; the next request sends it back.
    `text` is the text that the model wrote in it, without its thinking."""

    content: list[Any]
    calls: list[ToolCall]
    usage: Usage
    stop_reason: str
    text: str = ""


class ModelError(Exception):
    """The model could not answer. `code` is short and safe to save, such as `rate_limited` or `timeout`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class ModelClient(Protocol):
    model_id: str

    async def turn(self, system: str, tools: Sequence[ToolSpec], messages: list[Any]) -> ModelReply:
        """Send the conversation so far, and return the model's next turn."""
        ...
