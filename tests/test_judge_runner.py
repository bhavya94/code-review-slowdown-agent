"""The judge's runs: which reports it grades, what it stores, what it skips, and its budget. A fake model answers."""

from pathlib import Path

from fake_model import FakeModel, Turn

from review_health.agent.model import ModelError, Usage
from review_health.bench import broken
from review_health.bench.config import BenchConfig
from review_health.bench.judge import Judge, rubric
from review_health.bench.judge_runner import AGAIN, IN_FLIGHT, Item, JudgeRunner, again, items, read_grades
from review_health.bench.runner import read_runs
from review_health.config import Price

PRICE = Price(input=2.0, output=10.0, cache_write=2.5, cache_read=0.1)
USAGE = Usage(input_tokens=5000, output_tokens=1000)  # $0.02 a call at PRICE
GOOD = {
    f"{line.name}_{part}": value for line in rubric() for part, value in (("pass", True), ("reason", '"Likely cause"'))
}


def stored_items() -> list[Item]:
    config = BenchConfig.load()
    return items(read_runs(config.root / "runs.jsonl"), read_runs(broken.BROKEN))


def runner(turns: list[Turn], grades: Path, budget: float = 10.0) -> tuple[JudgeRunner, FakeModel]:
    model = FakeModel(turns, model_id="claude-sonnet-5-5")
    return JudgeRunner(Judge(model, rubric()), model.model_id, PRICE, 8000, grades, budget), model


def good(count: int) -> list[Turn]:
    return [Turn([("submit_grade", GOOD)], usage=USAGE) for _ in range(count)]


def test_every_first_report_a_model_wrote_and_every_broken_report_is_graded() -> None:
    everything = stored_items()
    stored = [item for item in everything if item.key["set"] == "stored"]
    made = [item for item in everything if item.key["set"] == "broken"]
    assert (len(stored), len(made)) == (135, 60)  # 141 first runs, less 6 template reports
    assert {item.key["model"] for item in stored} == {"claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"}
    assert all(item.key["repeat"] == 1 and item.key["break"] is None for item in stored)
    assert {item.key["break"] for item in made} == set(broken.BREAKS)
    assert len({item.id for item in everything}) == len(everything)


def test_a_broken_report_is_read_with_its_source_runs_cited_facts() -> None:
    by_run = {(item.key["case"], item.key["model"]): item for item in stored_items() if item.key["set"] == "stored"}
    item = next(item for item in stored_items() if item.key["break"] == "generic_actions")
    source = by_run[item.key["case"], item.key["model"]]
    assert item.text.split("# The cited evidence")[1] == source.text.split("# The cited evidence")[1]
    assert "Improve communication in the team." in item.text and "Improve communication" not in source.text


def test_the_reports_graded_again_are_a_fixed_draw_of_forty() -> None:
    first, second = again(stored_items(), 1), again(stored_items(), 1)
    assert len(first) == AGAIN and [item.id for item in first] == [item.id for item in second]


async def test_each_grade_is_stored_as_it_returns_and_a_second_run_skips_it(tmp_path: Path) -> None:
    grades, chosen = tmp_path / "grades.jsonl", stored_items()[:6]
    judging, _ = runner(good(6), grades)
    saved = await judging.run(judging.todo(chosen, 1), 1)
    assert len(saved) == 6 and read_grades(grades) and len(read_grades(grades)) == 6
    assert {(grade["status"], grade["calls"], grade["cost_usd"]) for grade in saved} == {("graded", 1, 0.02)}
    assert (round(judging.spent, 6), judging.calls) == (0.12, 6)
    again_runner, model = runner([], grades)
    assert again_runner.todo(chosen, 1) == [] and again_runner.todo(chosen, 2) == chosen and model.requests == []


async def test_a_grade_that_ended_on_a_model_error_runs_again(tmp_path: Path) -> None:
    grades, chosen = tmp_path / "grades.jsonl", stored_items()[:1]
    judging, _ = runner([Turn(error=ModelError("timeout", "too slow"))], grades)
    [saved] = await judging.run(judging.todo(chosen, 1), 1)
    assert (saved["status"], saved["error"], saved["calls"], saved["cost_usd"]) == (
        "failed",
        "model_error:timeout",
        0,
        0,
    )
    later, _ = runner([], grades)
    assert later.todo(chosen, 1) == chosen


async def test_a_bad_answer_twice_is_stored_as_a_failed_grade_and_not_run_again(tmp_path: Path) -> None:
    grades, chosen = tmp_path / "grades.jsonl", stored_items()[:1]
    judging, _ = runner([Turn(text="Pass.", usage=USAGE), Turn(text="Pass.", usage=USAGE)], grades)
    [saved] = await judging.run(judging.todo(chosen, 1), 1)
    assert (saved["status"], saved["calls"], saved["lines"], saved["cost_usd"]) == ("failed", 2, None, 0.04)
    later, _ = runner([], grades)
    assert later.todo(chosen, 1) == []


def same(count: int) -> list[Item]:
    """Reports of one text, so each has the same most cost."""
    return [Item({"set": "stored", "case": f"c{i}", "model": "m", "prompt_version": "4", "repeat": 1, "break": None},
                 "# The report\n\nLikely cause: none") for i in range(count)]  # fmt: skip


async def test_no_grade_starts_that_could_pass_the_budget(tmp_path: Path) -> None:
    chosen = same(6)
    probe, _ = runner([], tmp_path / "probe.jsonl")
    most = probe.ceiling(chosen[0])
    assert most > 2 * 8000 * 10.0 / 1e6  # two full replies, and the input on top
    # Below two grades' most, one grade flies at a time. Each costs $0.02: the fourth would start at $0.06 spent.
    judging, model = runner(good(6), tmp_path / "grades.jsonl", budget=most + 0.05)
    saved = await judging.run(chosen, 1)
    assert len(saved) == len(model.requests) == 3 and judging.stopped_at == chosen[3]
    assert round(judging.spent, 6) == 0.06 <= judging.budget


async def test_a_large_budget_grades_every_report_with_some_in_flight_at_once(tmp_path: Path) -> None:
    chosen = same(3 * IN_FLIGHT)
    judging, model = runner(good(3 * IN_FLIGHT), tmp_path / "grades.jsonl")
    saved = await judging.run(chosen, 1)
    assert len(saved) == len(read_grades(tmp_path / "grades.jsonl")) == 3 * IN_FLIGHT and judging.stopped_at is None
    assert {grade["case"] for grade in saved} == {item.key["case"] for item in chosen}


async def test_a_budget_below_one_grade_starts_nothing(tmp_path: Path) -> None:
    grades, chosen = tmp_path / "grades.jsonl", stored_items()[:3]
    judging, model = runner(good(3), grades, budget=0.01)
    assert await judging.run(chosen, 1) == [] and judging.stopped_at == chosen[0]
    assert model.requests == [] and not grades.exists()
