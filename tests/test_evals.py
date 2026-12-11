"""The bench figures that the page's Evals tab shows: a committed file in step with the bench, and its reply."""

import json
from dataclasses import replace
from pathlib import Path

import httpx

from review_health.agent.prompt import PROMPT_VERSION
from review_health.api.app import create_app
from review_health.bench import cases, evals, judge_scores, three_way, three_way_scores
from review_health.bench.config import BenchConfig
from review_health.bench.judge import LINES, JudgeSettings
from review_health.bench.judge_runner import read_grades
from review_health.bench.runner import latest, read_runs
from review_health.bench.scores import scores
from review_health.config import Settings


def test_the_committed_figures_match_the_stored_runs_and_the_baseline_that_make_gate_checks() -> None:
    config = BenchConfig.load()
    summary = evals.read()
    assert summary is not None and (summary["set"], summary["prompt_version"]) == ("held-out", PROMPT_VERSION)
    runs = read_runs(config.root / "runs.jsonl")
    assert summary["runs"] == {"count": len(runs), "cost_usd": round(sum(run["run"]["cost_usd"] for run in runs), 6)}
    # Layer 3 reads the stored runs only, so the test scores them again, as the bench does.
    by_id = {case.id: case for case in cases.read(config.cases_file("held-out"))}
    mine = [run for run in runs if run["case"] in by_id and run["prompt_version"] == PROMPT_VERSION]
    rows = []
    for model in dict.fromkeys(run["model"] for run in mine):
        found = scores(by_id, {k: latest(mine, model, PROMPT_VERSION, k) for k in (1, 2, 3)}, [])
        rows.append({"model": model, "cause_match": [found.cause_match.hits, found.cause_match.n],
                     "restraint": [found.restraint.hits, found.restraint.n],
                     "first_try": [found.first_try.hits, found.first_try.n],
                     "median_cost_usd": round(found.spent["cost_usd"][0], 6),
                     "median_seconds": round(found.spent["wall_seconds"][0], 3)})  # fmt: skip
    assert summary["agent"] == rows
    # Layer 1 replays plants on the snapshots, too slow for every test run: its shares must equal the baseline's.
    baseline = json.loads((config.root / "baseline.json").read_text())["scores"]
    shares = {
        "layer1/recall_at_3x": summary["detector"]["flagged"],
        "layer1/flag_rate": summary["detector"]["false_flags"],
    }
    shares |= {f"layer3/{row['model']} {PROMPT_VERSION}/{name}": row[name] for row in rows
               for name in ("cause_match", "restraint", "first_try")}  # fmt: skip
    assert {name: hits / n for name, (hits, n) in shares.items()} == {
        name: baseline[f"held-out/{name}"] for name in shares
    }
    # The judge's part comes from the committed grades, and from the committed labels of a person.
    model, grades = JudgeSettings.load().model, read_grades()
    first, second = judge_scores.graded(grades, model, 1), judge_scores.graded(grades, model, 2)
    key = json.loads(judge_scores.KEY.read_text())
    labels = judge_scores.read_labels(judge_scores.LABELS, key)
    earlier = judge_scores.graded(grades, model, 1, judge_scores.BEFORE)  # the prompt version that the labels shaped
    assert summary["judge"] == judge_scores.summary(model, first, second, judge_scores.human(labels, key, first),
                                                    judge_scores.human(labels, key, earlier))  # fmt: skip
    # The three-way part comes from the committed one-call runs and their grades, beside the stored ones.
    one_call, one_call_grades = read_runs(three_way.RUNS), read_grades(three_way.GRADES)
    assert summary["ablation"] == three_way_scores.summary(by_id, runs, one_call, grades, one_call_grades, model)


async def test_the_reply_writes_every_figure_as_text(tmp_path: Path) -> None:
    app = create_app(replace(Settings.load({}), database_path=tmp_path / "empty.db"))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            reply = await client.get("/v1/evals")
    body = reply.json()
    assert reply.status_code == 200
    sonnet = [row for row in body["ablation"]["arms"] if row["model"] == "claude-sonnet-5-5"]
    assert [(row["arm"], row["cases"], row["cause"], row["restraint"], row["cost"]) for row in sonnet] == [
        ("loop", "37", "10 of 21", "12 of 16", "$0.035"), ("all_facts", "37", "10 of 21", "11 of 16", "$0.059"),
        ("finding_only", "37", "8 of 21", "15 of 16", "$0.013")]  # fmt: skip
    assert sonnet[0]["judge"]["calibrated"] == "34 of 37" and sonnet[2]["judge"]["calibrated"] == "36 of 37"
    assert body["ablation"]["reading"].startswith("With claude-sonnet-5-5 on 37 held-out cases, the loop named")
    assert body["judge"]["model"] == "claude-sonnet-5-5"
    assert body["judge"]["human"]["grounded"] == {
        "person": "25 of 30", "judge": "14 of 30", "same": "19 of 30", "kappa": "0.30 [0.11, 0.52]", "note": "",
        "table": "person, judge: pass-pass 14, pass-fail 11, fail-pass 0, fail-fail 5"}  # fmt: skip
    before = body["judge"]["human_before"]  # the same labels against the prompt version that they then shaped
    assert (before["prompt_version"], before["lines"]["grounded"]["judge"]) == ("1", "6 of 30")
    assert before["lines"]["grounded"]["kappa"] == "0.10 [0.02, 0.20]"
    assert body["judge"]["human"]["clear"]["note"] == "fewer than 5 fails from a rater: kappa means little"
    assert body["judge"]["human_reading"] == (
        "Over the five lines, the judge passed 107 marks, and the person passed 104 of them too. "
        "The judge failed 43 marks, and the person failed 11 of them."
    )
    assert body["judge"]["catch"]["generic_actions"] == {"line": "actionable", "caught": "12 of 12",
                                                         "failed_unbroken": "2 of 12"}  # fmt: skip
    assert body["judge"]["self_agreement"]["reasoned"] == "38 of 40"
    assert (body["detector"]["flagged"], body["detector"]["false_flags"]) == ("18 of 38", "1 of 48")
    assert body["agent"][0] == {"model": "claude-opus-5-5", "cause": "11 of 21", "restraint": "8 of 16",
                                "first_try": "29 of 37", "cost": "$0.124", "seconds": "25.9 s"}  # fmt: skip
    assert [row["model"] for row in body["agent"]] == ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"]
    assert body["runs"] == {"count": "161", "cost": "$13.97"}
    assert body["weak"] == ["The detector misses 20 of 38 planted slowdowns of 3 times.",
                            "The confidence figure did no better than one fixed number.",
                            "The judge is stricter than a person: it failed 43 marks, and the person failed 11 of "
                            "them."]  # fmt: skip


def test_with_no_file_there_is_nothing_to_show(tmp_path: Path) -> None:
    assert evals.read(tmp_path / "evals.json") is None


def test_the_ablation_is_pending_only_while_no_one_call_run_is_stored() -> None:
    summary = evals.read()
    assert summary is not None and evals.shown(summary)["ablation"]["arms"]
    assert evals.shown(summary | {"ablation": None})["ablation"] == {"status": "pending"}


def test_the_person_against_the_judge_is_pending_only_while_no_labels_are_stored() -> None:
    summary = evals.read()
    assert summary is not None and set(evals.shown(summary)["judge"]["human"]) == set(LINES)
    without = summary | {"judge": summary["judge"] | {"human": None}}
    assert evals.shown(without)["judge"]["human"] == {"status": "pending"}
    assert len(evals.shown(without)["weak"]) == 2  # the judge's line needs the labels
