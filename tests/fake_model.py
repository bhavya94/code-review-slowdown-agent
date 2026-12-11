"""The fake model that every test uses: it replays scripted turns and keeps each request. Test code only."""

import asyncio
import copy
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from review_health.agent.model import ModelError, ModelReply, ToolCall, Usage
from review_health.agent.tools import ToolSpec


@dataclass(frozen=True)
class Turn:
    """One scripted turn of the fake model: tool calls and text, or an error to raise, after `seconds`."""

    calls: Sequence[tuple[str, dict[str, Any]]] = ()
    text: str = ""
    usage: Usage = field(default_factory=lambda: Usage(input_tokens=2000, output_tokens=300))
    error: ModelError | None = None
    seconds: float = 0.0


class FakeModel:
    """Replays a scripted list of turns, and keeps a copy of every request that it was sent."""

    def __init__(self, turns: Iterable[Turn], model_id: str = "claude-opus-5-5") -> None:
        self.model_id = model_id
        self._turns = list(turns)
        self.requests: list[dict[str, Any]] = []

    async def turn(self, system: str, tools: Sequence[ToolSpec], messages: list[Any]) -> ModelReply:
        self.requests.append({"system": system, "tools": [tool.name for tool in tools],
                              "messages": copy.deepcopy(messages)})  # fmt: skip
        if not self._turns:
            raise ModelError("script_ended", "The fake model has no scripted turn left.")
        turn = self._turns.pop(0)
        await asyncio.sleep(turn.seconds)
        if turn.error:
            raise turn.error
        calls = [ToolCall(f"toolu_{len(self.requests)}_{i}", name, args) for i, (name, args) in enumerate(turn.calls)]
        content: list[Any] = [{"type": "text", "text": turn.text}] if turn.text else []
        content += [{"type": "tool_use", "id": call.id, "name": call.name, "input": call.input} for call in calls]
        return ModelReply(content, calls, turn.usage, "tool_use" if calls else "end_turn", turn.text)
