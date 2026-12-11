"""The fake model, the price table and the cost meter."""

import pytest
from fake_model import FakeModel, Turn

from review_health.agent.meter import CapHit, CostMeter
from review_health.agent.model import ModelError, Usage
from review_health.agent.tools import SPECS
from review_health.config import Price, Settings

OPUS = Settings.load({}).agent.prices["claude-opus-5-5"]
# 10,000 input tokens at $4, 2,000 output at $20, 30,000 cache reads at $0.20 and 5,000 cache writes at $5, per million.
ONE_TURN = Usage(input_tokens=10_000, output_tokens=2_000, cache_read_tokens=30_000, cache_write_tokens=5_000)


def test_the_price_table_holds_the_default_model() -> None:
    agent = Settings.load({}).agent
    assert agent.prices[agent.model] == Price(input=4.0, output=20.0, cache_write=5.0, cache_read=0.2)


def test_the_meter_prices_each_kind_of_token() -> None:
    meter = CostMeter(OPUS, per_run=1.0, total=5.0, spent_before=0.0)
    assert meter.add(ONE_TURN) == pytest.approx(0.04 + 0.04 + 0.006 + 0.025)  # 0.111
    assert meter.add(ONE_TURN) + meter.add(Usage()) == pytest.approx(0.111)
    assert meter.spent == pytest.approx(0.222)


def test_the_meter_refuses_a_call_that_would_start_at_a_cap() -> None:
    run = CostMeter(OPUS, per_run=0.2, total=5.0, spent_before=0.0)
    run.add(ONE_TURN)
    run.check()  # 0.111 spent: the next call may start
    run.add(ONE_TURN)
    with pytest.raises(CapHit) as hit:
        run.check()  # 0.222 is above 0.2
    assert hit.value.cap == "max_dollars_per_run"
    store = CostMeter(OPUS, per_run=1.0, total=5.0, spent_before=4.95)
    store.add(ONE_TURN)
    with pytest.raises(CapHit) as hit:
        store.check()  # 4.95 + 0.111 is above 5
    assert hit.value.cap == "max_dollars_total"


async def test_the_fake_model_replays_its_turns_and_keeps_each_request() -> None:
    model = FakeModel([Turn(calls=[("signal_history", {"signal": "prs_opened"})], usage=ONE_TURN), Turn(text="Done.")])
    messages: list[object] = [{"role": "user", "content": "Investigate."}]
    first = await model.turn("The task.", SPECS, messages)
    messages.append({"role": "assistant", "content": first.content})
    second = await model.turn("The task.", SPECS, messages)
    assert (first.stop_reason, first.calls[0].name, first.usage) == ("tool_use", "signal_history", ONE_TURN)
    assert first.content[0] == {"type": "tool_use", "id": first.calls[0].id, "name": "signal_history",
                                "input": {"signal": "prs_opened"}}  # fmt: skip
    assert (second.stop_reason, second.content) == ("end_turn", [{"type": "text", "text": "Done."}])
    assert [len(request["messages"]) for request in model.requests] == [1, 2]  # a copy, as each request was sent
    with pytest.raises(ModelError) as error:
        await model.turn("The task.", SPECS, messages)
    assert error.value.code == "script_ended"
