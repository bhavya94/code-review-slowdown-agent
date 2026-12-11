"""The judge's paid runs: every stored first report and every broken one, graded once; then a seeded 40 graded again.

Each grade is stored as one JSON line as it returns, so a run that stops can go on later: a stored grade is skipped.
The runner starts a grade only while what is spent, plus the most that every grade in flight could cost, plus the most
that this grade could cost, stays within the budget. So no invocation spends more than its budget.
"""

import asyncio
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Any

from review_health.agent.anthropic_model import strict_schema
from review_health.bench.judge import JUDGE, JUDGE_PROMPT_VERSION, TOOL, Judge, judge_text, record, subject
from review_health.config import Price

GRADES = JUDGE / "grades.jsonl"
SETS = ("stored", "broken")
AGAIN = 40  # reports graded a second time, to see whether the judge agrees with itself
IN_FLIGHT = 4  # grades that wait on the model at once
OVERHEAD = 2000  # tokens a call can hold beyond its bytes: the API's tool instructions, and a retry's note


@dataclass(frozen=True)
class Item:
    """One report to grade: its set, the run it is of, its kind of break or None, and the text the judge reads."""

    key: dict[str, Any]
    text: str

    @property
    def id(self) -> str:
        key = self.key
        return f"{key['set']}/{key['break'] or '-'}/{key['model']}/{key['case']}"


def items(runs: list[dict[str, Any]], broken: list[dict[str, Any]]) -> list[Item]:
    """Every first run that a model wrote, then every broken report. A template report is code's text, not the
    writer's, so it is not graded. A broken report is read with its source run's cited facts."""
    stored = [Item({"set": "stored", **subject(run), "break": None}, judge_text(run["rendered"], run["evidence"]))
              for run in runs if run["repeat"] == 1 and run["run"]["kind"] == "model"]  # fmt: skip
    by_run = {tuple(subject(run).values()): run for run in runs}
    made = [Item({"set": "broken", **subject(item), "break": item["break"]},
                 judge_text(item["rendered"], by_run[tuple(subject(item).values())]["evidence"]))
            for item in broken]  # fmt: skip
    return stored + made


def again(everything: list[Item], seed: int) -> list[Item]:
    """The reports graded a second time: a seeded draw from every report."""
    return Random(f"{seed}/judge-again").sample(everything, min(AGAIN, len(everything)))


def grade_key(grade: Mapping[str, Any]) -> tuple[Any, ...]:
    """What makes a grade one: the report, the judge's model and prompt version, and the judge's repeat."""
    return (*(grade[name] for name in ("set", "case", "model", "prompt_version", "repeat", "break")),
            grade["judge_model"], grade["judge_prompt_version"], grade["judge_repeat"])  # fmt: skip


def read_grades(path: Path = GRADES) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def done(grades: list[dict[str, Any]]) -> set[tuple[Any, ...]]:
    """The keys of stored grades. A grade that ended on a model error is not done: it runs again."""
    return {grade_key(grade) for grade in grades if not (grade["error"] or "").startswith("model_error")}


class JudgeRunner:
    """Owns the judge, its price, the grades file and the budget of one invocation."""

    def __init__(self, judge: Judge, judge_model: str, price: Price, max_tokens: int, grades: Path,
                 budget: float) -> None:  # fmt: skip
        self._judge = judge
        self._model = judge_model
        self._price = price
        self._max_tokens = max_tokens
        self._grades = grades
        self._tool = json.dumps(strict_schema(TOOL.input_model))
        self.budget = budget
        self.spent = 0.0
        self.calls = 0
        self.stopped_at: Item | None = None  # the first report not graded because the budget could pass

    def ceiling(self, item: Item) -> float:
        """The most one grade could cost: two calls, each with a token for every byte it sends, plus OVERHEAD, at the
        dearer of the input and cache-write prices, and a full reply."""
        sent = len((self._judge.system + self._tool + item.text).encode()) + OVERHEAD
        price = self._price
        return 2 * (sent * max(price.input, price.cache_write) + self._max_tokens * price.output) / 1e6

    def todo(self, chosen: list[Item], judge_repeat: int) -> list[Item]:
        """The chosen reports with no stored grade by this judge, prompt version and repeat."""
        stored = done(read_grades(self._grades))
        mine = {"judge_model": self._model, "judge_prompt_version": JUDGE_PROMPT_VERSION, "judge_repeat": judge_repeat}
        return [item for item in chosen if grade_key(item.key | mine) not in stored]

    async def run(self, todo: list[Item], judge_repeat: int) -> list[dict[str, Any]]:
        """Grade each report in order, IN_FLIGHT at once, until done or until the next could pass the budget."""
        saved: list[dict[str, Any]] = []
        flying: dict[asyncio.Task[dict[str, Any]], float] = {}
        for item in todo:
            most = self.ceiling(item)
            while flying and (len(flying) >= IN_FLIGHT or self.spent + sum(flying.values()) + most > self.budget):
                finished, _ = await asyncio.wait(flying, return_when=asyncio.FIRST_COMPLETED)
                for task in finished:
                    del flying[task]
                    saved.append(task.result())
            if self.spent + most > self.budget:
                self.stopped_at = item
                break
            flying[asyncio.create_task(self._one(item, judge_repeat))] = most
        if flying:
            saved += await asyncio.gather(*flying)
        return saved

    async def _one(self, item: Item, judge_repeat: int) -> dict[str, Any]:
        started = time.monotonic()
        graded = await self._judge.grade(item.text)
        saved = record(item.key, self._model, judge_repeat, graded, self._price, time.monotonic() - started)
        self.spent += saved["cost_usd"]
        self.calls += saved["calls"]
        with self._grades.open("a") as file:
            file.write(json.dumps(saved, separators=(",", ":")) + "\n")
        return saved
