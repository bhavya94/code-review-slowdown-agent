"""The judge's scores, from stored grades only. No model runs.

- pass: per rubric line and writer model, the share of stored reports that pass.
- catch: per kind of break, the broken reports that the judge failed on the line the break should fail; the other
  lines it failed on them; and, for scale, how many of the same reports unbroken already failed that line.
- self-agreement: per line, the share of the reports graded twice that got the same grade both times.
- quotes: the share of reasons whose every quote is in the text the judge read, word for word.
- human: per line, the judge against a person's labels: the two-by-two table, raw agreement, Cohen's kappa and its
  90% bootstrap interval. Kappa means little when either rater has fewer than FEW fails on a line.

The human labels are `bench/judge/human_labels.json`: one object, keyed by the item IDs of the labelling set that
`review-health bench judge-sample` writes. Each item holds "pass" or "fail" for each of the five rubric lines:

    {"item_07": {"grounded": "pass", "reasoned": "fail", "calibrated": "pass", "actionable": "pass", "clear": "pass"}}

The file may hold some items only. `bench/judge/labelling_key.json` maps each item ID back to its report; the
labelling set itself names no writer, no grade and no break.
"""

import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Any

from review_health.bench.broken import BREAKS
from review_health.bench.config import Case
from review_health.bench.judge import JUDGE, JUDGE_PROMPT_VERSION, LINES, QUOTE, Line, evidence_row, subject
from review_health.bench.judge_runner import Item
from review_health.bench.scores import right
from review_health.bench.stats import Share, interval, share

LABELS = JUDGE / "human_labels.json"
KEY = JUDGE / "labelling_key.json"
SAMPLE = JUDGE / "labelling_set.json"
FEW = 5  # fewer fails than this from either rater, and kappa means little
BEFORE = str(int(JUDGE_PROMPT_VERSION) - 1)  # the judge prompt version before the current one
STORED, BROKEN = 20, 2  # labelling items: stored reports, and broken reports of each kind
ELLIPSIS = re.compile(r"\.\.\.|…")
REPORT = ("set", "case", "model", "prompt_version", "repeat", "break")
Key = tuple[Any, ...]  # a report: its set, case, model, prompt version, repeat and break
Shown = tuple[dict[str, Any], list[dict[str, Any]]]  # a report's rendered text and its cited facts


def report_key(grade: Mapping[str, Any]) -> Key:
    return tuple(grade[name] for name in REPORT)


def graded(grades: list[dict[str, Any]], judge_model: str, judge_repeat: int = 1,
           version: str = JUDGE_PROMPT_VERSION) -> dict[Key, Any]:  # fmt: skip
    """The graded reports of this judge model, one prompt version (the current one unless given) and one repeat:
    each report's lines."""
    return {report_key(grade): grade["lines"] for grade in grades
            if (grade["judge_model"], grade["judge_prompt_version"], grade["judge_repeat"]) == (
                judge_model, version, judge_repeat) and grade["lines"] is not None}  # fmt: skip


def pass_shares(first: Mapping[Key, Any]) -> dict[str, dict[str, Share]]:
    """Per writer model, per line: the stored reports that pass."""
    stored = {key: lines for key, lines in first.items() if key[0] == "stored"}
    models = dict.fromkeys(key[2] for key in stored)
    return {model: {line: share([lines[line]["pass"] for key, lines in stored.items() if key[2] == model])
                    for line in LINES} for model in models}  # fmt: skip


@dataclass(frozen=True)
class Catch:
    line: str  # the line the break should fail
    caught: Share  # broken reports failed on that line
    others: Counter[str]  # broken reports failed on each other line
    before: Share  # the same reports, unbroken, failed on that line already


def catches(first: Mapping[Key, Any]) -> dict[str, Catch]:
    """Per kind of break: what the judge failed on the broken reports, and on their sources."""
    found = {}
    for kind, (_, line) in BREAKS.items():
        made = {key: lines for key, lines in first.items() if key[0] == "broken" and key[5] == kind}
        sources = [first.get(("stored", *key[1:5], None)) for key in made]
        found[kind] = Catch(line, share([not lines[line]["pass"] for lines in made.values()]),
                            Counter(other for lines in made.values() for other in LINES
                                    if other != line and not lines[other]["pass"]),
                            share([not lines[line]["pass"] for lines in sources if lines is not None]))  # fmt: skip
    return found


def self_agreement(first: Mapping[Key, Any], second: Mapping[Key, Any]) -> dict[str, Share]:
    """Per line: the reports graded twice that got the same grade both times."""
    both = [key for key in second if key in first]
    return {line: share([first[key][line]["pass"] == second[key][line]["pass"] for key in both]) for line in LINES}


def misquoted(reason: str, text: str) -> list[str]:
    """The parts of a reason's quotes that `text` does not hold, word for word. Case, curly quotes and spacing do
    not count, and an ellipsis may join two quoted parts."""
    source = _plain(text)
    parts = [part.strip(" .,;:!?") for quote in QUOTE.findall(_plain(reason)) for part in ELLIPSIS.split(quote)]
    return [part for part in parts if part and part not in source]


def _plain(text: str) -> str:
    text = text.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'")
    return " ".join(text.split()).casefold()


def quotes_in_text(first: Mapping[Key, Any], texts: Mapping[Key, str]) -> Share:
    """The reasons whose every quote is in the text that the judge read."""
    return share([not misquoted(lines[line]["reason"], texts[key]) for key, lines in first.items() for line in LINES])


@dataclass(frozen=True)
class Agreement:
    """One line, a person against the judge. `table` counts (person, judge): pass-pass, pass-fail, fail-pass,
    fail-fail."""

    table: tuple[int, int, int, int]
    raw: float | None
    kappa: float | None
    low: float | None
    high: float | None

    @property
    def few(self) -> bool:
        """Either rater has fewer than FEW fails: kappa means little."""
        pp, pf, fp, ff = self.table
        return fp + ff < FEW or pf + ff < FEW


def kappa(pairs: Sequence[tuple[bool, bool]]) -> float | None:
    """Cohen's kappa of two raters' pass or fail: agreement beyond what chance gives. None when chance gives all."""
    if not pairs:
        return None
    n = len(pairs)
    seen = sum(a == b for a, b in pairs) / n
    first, second = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    chance = first * second + (1 - first) * (1 - second)
    return None if chance == 1 else (seen - chance) / (1 - chance)


def agreement(pairs: Sequence[tuple[bool, bool]]) -> Agreement:
    """`pairs` holds (person passes, judge passes) for each labelled report."""
    counts = Counter(pairs)
    table = (counts[True, True], counts[True, False], counts[False, True], counts[False, False])
    bounds = interval(pairs, kappa)
    raw = sum(a == b for a, b in pairs) / len(pairs) if pairs else None
    return Agreement(table, raw, kappa(pairs), *(bounds or (None, None)))


def read_labels(path: Path, key: Mapping[str, Any]) -> dict[str, dict[str, bool]]:
    """The labels, checked: every item is in the key, and holds pass or fail for each of the five lines."""
    labels = json.loads(path.read_text())
    wrong = [item for item in labels if item not in key]
    wrong += [item for item, lines in labels.items() if set(lines) != set(LINES)
              or any(value not in ("pass", "fail") for value in lines.values())]  # fmt: skip
    if wrong:
        raise ValueError(f"{path.name}: these items are not in the key, or lack a pass or fail for a line: {wrong}")
    return {item: {line: value == "pass" for line, value in lines.items()} for item, lines in labels.items()}


def human(labels: Mapping[str, Mapping[str, bool]], key: Mapping[str, Any],
          first: Mapping[Key, Any]) -> dict[str, Agreement]:  # fmt: skip
    """Per line: the person against the judge, on the labelled items that the judge graded."""
    both = [(lines, first[report_key(key[item])]) for item, lines in labels.items() if report_key(key[item]) in first]
    return {line: agreement([(mine[line], judged[line]["pass"]) for mine, judged in both]) for line in LINES}


def reports_of(runs: list[dict[str, Any]], made: list[dict[str, Any]]) -> tuple[dict[Key, str], dict[Key, Shown]]:
    """Each stored report's likely cause; and each report's rendered text and cited facts, broken ones included."""
    by_run = {report_key({"set": "stored", **subject(run), "break": None}): run for run in runs}
    shown = {key: (run["rendered"], run["evidence"]) for key, run in by_run.items()}
    for item in made:
        source = by_run[report_key({"set": "stored", **subject(item), "break": None})]
        key = report_key({"set": "broken", **subject(item), "break": item["break"]})
        shown[key] = (item["rendered"], source["evidence"])
    return {key: run["report"]["likely_cause"] for key, run in by_run.items()}, shown


def sample(everything: list[Item], cases: Mapping[str, Case], named: Mapping[Key, str],
           seed: int) -> list[Item]:  # fmt: skip
    """The labelling set: STORED stored reports, spread over the writer models and over right and wrong causes, then
    BROKEN broken reports of each kind whose source is not among them, shuffled. `named` is each report's likely
    cause."""
    stored = [item for item in everything if item.key["set"] == "stored"]
    groups: dict[tuple[str, bool], list[Item]] = {}
    for item in stored:
        found = right(cases[item.key["case"]], named[report_key(item.key)])
        groups.setdefault((item.key["model"], found), []).append(item)
    for name, group in groups.items():
        Random(f"{seed}/label/{name}").shuffle(group)
    models = dict.fromkeys(item.key["model"] for item in stored)
    order = [(model, found) for model in models for found in (True, False) if (model, found) in groups]
    chosen: list[Item] = []
    while len(chosen) < STORED and any(groups.values()):  # one from each group in turn
        for name in order:
            if groups[name] and len(chosen) < STORED:
                chosen.append(groups[name].pop(0))
    seen = {(item.key["case"], item.key["model"]) for item in chosen}
    for kind in BREAKS:
        pool = [item for item in everything if item.key["break"] == kind
                and (item.key["case"], item.key["model"]) not in seen]  # fmt: skip
        chosen += Random(f"{seed}/label/{kind}").sample(pool, BROKEN)
    Random(f"{seed}/label/order").shuffle(chosen)
    return chosen


def labelling_files(chosen: list[Item], reports: Mapping[Key, Shown],
                    rubric: Sequence[Line]) -> tuple[dict[str, Any], dict[str, Any]]:  # fmt: skip
    """The labelling set, with opaque item IDs, and its key. `reports` holds each report's rendered text and cited
    facts. The set shows the rendered report and its evidence as the judge reads them, and nothing else."""
    items, key = [], {}
    for number, item in enumerate(chosen, 1):
        name = f"item_{number:02d}"
        rendered, evidence = reports[report_key(item.key)]
        items.append({"item": name, "report": rendered, "evidence": [evidence_row(fact) for fact in evidence]})
        key[name] = item.key
    about = ("Label each item pass or fail on each line of the rubric, as its words say. Write the labels to "
             "bench/judge/human_labels.json, keyed by item, such as {\"item_01\": {\"grounded\": \"pass\", "
             "\"reasoned\": \"fail\", \"calibrated\": \"pass\", \"actionable\": \"pass\", \"clear\": \"pass\"}}. "
             "A file of some items only is fine.")  # fmt: skip
    rows = [{"name": line.name, "passes": line.passes, "fails": line.fails} for line in rubric]
    return {"about": about, "rubric": rows, "items": items}, key


def summary(
    judge_model: str,
    first: Mapping[Key, Any],
    second: Mapping[Key, Any],
    people: Mapping[str, Agreement] | None,
    before: Mapping[str, Agreement] | None = None,
) -> dict[str, Any]:
    """The counts behind the judge's figures on the page, for `config/evals.json`. `people` is None with no labels.
    `before` is the same labels against the prompt version before this one, or None when that version has no grades:
    the labels shaped this version, so the two belong side by side."""
    found: dict[str, Any] = {"model": judge_model, "prompt_version": JUDGE_PROMPT_VERSION,
             "catch": {kind: {"line": catch.line, "caught": _counts(catch.caught), "before": _counts(catch.before)}
                       for kind, catch in catches(first).items()},
             "pass": {model: {line: _counts(value) for line, value in lines.items()}
                      for model, lines in pass_shares(first).items()},
             "self_agreement": {line: _counts(value) for line, value in self_agreement(first, second).items()},
             "human": _agreed(people), "human_before": _agreed(before)}  # fmt: skip
    return found


def _agreed(people: Mapping[str, Agreement] | None) -> dict[str, Any] | None:
    """Each line's table, kappa and interval, as plain values."""
    if people is None:
        return None
    return {line: {"table": list(agreed.table), "kappa": agreed.kappa, "low": agreed.low, "high": agreed.high,
                   "few": agreed.few}
            for line, agreed in people.items()}  # fmt: skip


def _counts(value: Share) -> list[int]:
    return [value.hits, value.n]
