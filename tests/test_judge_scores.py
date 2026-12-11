"""The judge's scores: kappa and its table, catch rates, self-agreement, the labels file, and the labelling set."""

import json
from pathlib import Path
from typing import Any

import pytest

from review_health.bench import broken, cases, evals, judge_scores
from review_health.bench.config import SETS, BenchConfig, Case
from review_health.bench.judge import JUDGE_PROMPT_VERSION, LINES, rubric
from review_health.bench.judge_runner import Item, items
from review_health.bench.judge_scores import Key, Shown
from review_health.bench.runner import read_runs
from review_health.bench.scores import right

JUDGE = "claude-sonnet-5-5"


def lines(*failed: str) -> dict[str, Any]:
    return {line: {"pass": line not in failed, "reason": f'"{line}"'} for line in LINES}


def grade(case: str, model: str = "w1", kind: str | None = None, repeat: int = 1, *failed: str) -> dict[str, Any]:
    return {"set": "broken" if kind else "stored", "case": case, "model": model, "prompt_version": "4", "repeat": 1,
            "break": kind, "judge_model": JUDGE, "judge_prompt_version": JUDGE_PROMPT_VERSION, "judge_repeat": repeat,
            "lines": lines(*failed)}  # fmt: skip


GRADES = [
    grade("a", "w1", None, 1, "grounded"), grade("b", "w1", None, 1), grade("c", "w2", None, 1, "clear"),
    grade("a", "w1", "unsupported_claim", 1, "grounded", "clear"), grade("b", "w1", "unsupported_claim", 1),
    grade("a", "w1", None, 2, "grounded", "reasoned"), grade("b", "w1", None, 2),
    grade("a", "w1", None, 1) | {"judge_prompt_version": "0"},  # an older prompt: left out
]  # fmt: skip


def test_kappa_is_agreement_beyond_chance() -> None:
    pairs = [(True, True)] * 20 + [(True, False)] * 5 + [(False, True)] * 10 + [(False, False)] * 15
    assert judge_scores.kappa(pairs) == pytest.approx(0.4)  # seen 0.7, chance 0.5 x 0.6 + 0.5 x 0.4 = 0.5
    assert judge_scores.kappa([(True, True), (False, False)]) == 1.0
    assert judge_scores.kappa([(True, True)] * 3) is None  # chance agreement is all: kappa is not defined
    found = judge_scores.agreement(pairs)
    assert (found.table, found.raw, found.few) == ((20, 5, 10, 15), 0.7, False)
    assert found.low is not None and found.high is not None and -1 <= found.low < 0.4 < found.high <= 1


def test_kappa_means_little_with_few_fails_from_either_rater() -> None:
    assert judge_scores.agreement([(True, True)] * 20 + [(False, False)] * 4).few
    assert judge_scores.agreement([(True, True)] * 20 + [(False, True)] * 5 + [(True, False)] * 4).few
    assert not judge_scores.agreement([(True, True)] * 20 + [(False, False)] * 5).few


def test_pass_shares_catches_and_self_agreement_read_the_current_prompt_version_only() -> None:
    first, second = judge_scores.graded(GRADES, JUDGE, 1), judge_scores.graded(GRADES, JUDGE, 2)
    shares = judge_scores.pass_shares(first)
    assert {model: [(found[line].hits, found[line].n) for line in LINES] for model, found in shares.items()} == {
        "w1": [(1, 2), (2, 2), (2, 2), (2, 2), (2, 2)], "w2": [(1, 1)] * 4 + [(0, 1)]}  # fmt: skip
    catch = judge_scores.catches(first)["unsupported_claim"]
    assert (catch.line, catch.caught.hits, catch.caught.n, dict(catch.others)) == ("grounded", 1, 2, {"clear": 1})
    assert (catch.before.hits, catch.before.n) == (1, 2)  # report a failed grounded before it was broken
    again = judge_scores.self_agreement(first, second)
    assert [(again[line].hits, again[line].n) for line in LINES] == [(2, 2), (1, 2), (2, 2), (2, 2), (2, 2)]


def test_a_quote_counts_when_the_text_holds_it_word_for_word() -> None:
    text = "Summary: The wait rose to 20.75 hours, against a usual 5 hours."
    assert judge_scores.misquoted('It says "the wait rose to 20.75 hours".', text) == []
    assert judge_scores.misquoted("It says “rose to 20.75 hours” ... “a usual 5 hours”.", text) == []
    assert judge_scores.misquoted('It says "rose to 99 hours".', text) == ["rose to 99 hours"]


def test_an_invented_labels_file_gives_each_lines_table_against_the_judge(tmp_path: Path) -> None:
    key: dict[str, dict[str, Any]] = {
        f"item_{i:02d}": {"set": "stored", "case": c, "model": "w1", "prompt_version": "4", "repeat": 1, "break": None}
        for i, c in enumerate("abcdef", 1)
    }
    first = {
        judge_scores.report_key(row): lines("grounded") if row["case"] in "abc" else lines() for row in key.values()
    }
    labels = {item: {line: "fail" if line == "grounded" and row["case"] in "ab" else "pass" for line in LINES}
              for item, row in key.items()}  # fmt: skip
    path = tmp_path / "human_labels.json"
    path.write_text(json.dumps(labels))
    found = judge_scores.human(judge_scores.read_labels(path, key), key, first)
    assert found["grounded"].table == (3, 1, 0, 2)  # (person, judge): d, e, f pass-pass; c pass-fail; a, b fail-fail
    assert found["clear"].table == (6, 0, 0, 0) and found["clear"].kappa is None and found["clear"].few


def test_a_labels_file_must_name_known_items_and_give_pass_or_fail_for_every_line(tmp_path: Path) -> None:
    key: dict[str, dict[str, Any]] = {"item_01": {}}
    path = tmp_path / "human_labels.json"
    for labels in ({"item_02": dict.fromkeys(LINES, "pass")}, {"item_01": dict.fromkeys(LINES, "yes")},
                   {"item_01": dict.fromkeys(LINES[:4], "pass")}):  # fmt: skip
        path.write_text(json.dumps(labels))
        with pytest.raises(ValueError, match="human_labels.json"):
            judge_scores.read_labels(path, key)


def labelling() -> tuple[list[Item], dict[str, Case], dict[Key, str], dict[Key, Shown]]:
    config = BenchConfig.load()
    runs, made = read_runs(config.root / "runs.jsonl"), read_runs(broken.BROKEN)
    listed = {case.id: case for name in SETS for case in cases.read(config.cases_file(name))}
    named, reports = judge_scores.reports_of(runs, made)
    return judge_scores.sample(items(runs, made), listed, named, config.seed), listed, named, reports


def test_the_labelling_set_is_twenty_stored_reports_spread_out_and_two_broken_of_each_kind() -> None:
    chosen, listed, named, _ = labelling()
    assert [item.id for item in chosen] == [item.id for item in labelling()[0]]  # a fixed seed draws the same
    stored = [item for item in chosen if item.key["set"] == "stored"]
    groups = {(item.key["model"], right(listed[item.key["case"]], named[judge_scores.report_key(item.key)]))
              for item in stored}  # fmt: skip
    assert len(stored) == 20 and len(groups) == 6  # three writer models, each with right and wrong causes
    made = [item for item in chosen if item.key["set"] == "broken"]
    assert sorted(item.key["break"] for item in made) == sorted(list(broken.BREAKS) * 2)
    assert not {(i.key["case"], i.key["model"]) for i in made} & {(i.key["case"], i.key["model"]) for i in stored}
    assert [item.key["set"] for item in chosen] != ["stored"] * 20 + ["broken"] * 10  # shuffled


def test_the_labelling_set_names_no_writer_no_grade_and_no_break_and_its_key_maps_back() -> None:
    chosen, _, _, reports = labelling()
    labelled, key = judge_scores.labelling_files(chosen, reports, rubric())
    assert [item["item"] for item in labelled["items"]] == [f"item_{i:02d}" for i in range(1, 31)]
    text = json.dumps(labelled).lower()
    leaks = ('"set":', '"break":', '"model":', '"case":', '"judge', '"pass": true', '"pass": false')
    for word in ("claude", "opus", "sonnet", "haiku", *broken.BREAKS, *leaks):  # a report may say "broken down"
        assert word not in text, word
    assert all(item.key["case"].lower() not in text for item in chosen)
    assert set(labelled["items"][0]) == {"item", "report", "evidence"}
    assert set(labelled["items"][0]["evidence"][0]) == {"id", "value", "usual", "score", "status", "count"}
    assert [key[f"item_{i:02d}"] for i in range(1, 31)] == [item.key for item in chosen]


def test_the_page_shows_the_judge_as_text_and_keeps_what_is_missing_pending() -> None:
    first, second = judge_scores.graded(GRADES, JUDGE, 1), judge_scores.graded(GRADES, JUDGE, 2)
    shown = evals._judge(judge_scores.summary(JUDGE, first, second, None))
    assert (shown["model"], shown["human"]) == (JUDGE, {"status": "pending"})
    assert shown["catch"]["unsupported_claim"] == {"line": "grounded", "caught": "1 of 2", "failed_unbroken": "1 of 2"}
    assert shown["pass"]["w2"]["clear"] == "0 of 1" and shown["self_agreement"]["reasoned"] == "1 of 2"
    people = {line: judge_scores.agreement([(True, True)] * 20 + [(False, False)] * 5) for line in LINES}
    human = evals._judge(judge_scores.summary(JUDGE, first, {}, people))
    assert human["self_agreement"] == {"status": "pending"}
    assert human["human"]["grounded"]["table"] == "person, judge: pass-pass 20, pass-fail 0, fail-pass 0, fail-fail 5"
    assert human["human"]["grounded"]["kappa"].startswith("1.00") and human["human"]["grounded"]["note"] == ""
    assert evals._judge(None) == {"status": "pending"}
