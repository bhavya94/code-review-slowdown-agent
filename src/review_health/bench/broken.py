"""Reports broken on purpose: code makes one change to a good report, a change that should fail one rubric line.

No model writes them. So the judge has a known answer: a judge that passes a broken report on that line missed the
break. Each break works on the rendered report, the text that the judge reads, and leaves the cited facts as they are.
"""

import json
import re
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from random import Random
from typing import Any

from review_health.agent.prompt import PROMPT_VERSION
from review_health.bench.judge import JUDGE, subject

BROKEN = JUDGE / "broken.jsonl"
SOURCE_MODEL = "claude-opus-5-5"
PER_KIND = 12  # broken reports of each kind, at most
UNSUPPORTED = "Two senior reviewers were away during this period."
GENERIC = ["Improve communication in the team.", "Keep an eye on the review process."]
CERTAIN = {
    "goes together with": "was caused by", "go together with": "were caused by", "went together with": "was caused by",
    "goes along with": "was caused by", "go along with": "were caused by", "went along with": "was caused by",
    "goes with": "was caused by", "go with": "were caused by", "went with": "was caused by",
    "looks like": "is", "look like": "are", "likely": "certainly", "may": "will", "might": "will", "suggests": "proves",
}  # fmt: skip
"""Hedged wording, and the certainty that replaces it. The writer's prompt asks for "goes with", so most hedges are
one of its forms."""
HEDGE = re.compile(r"\b(" + "|".join(sorted(CERTAIN, key=len, reverse=True)) + r")\b")
CLAIMS = {
    "more_prs_arrived": "More pull requests arrived than usual, which goes with the longer wait.",
    "less_review_done": "Reviewers did less review work than usual, which goes with the longer wait.",
    "one_reviewer_stepped_back": "One reviewer stepped back from reviewing, which goes with the longer wait.",
    "bots_reviewed_instead": "Bots took over reviews that people used to do, which goes with the longer wait.",
    "mix_shifted": "More of the opened pull requests were of a slow kind, which goes with the longer wait.",
    "one_group_got_slower": "One group of pull requests got much slower, which goes with the longer wait.",
    "team_did_less_overall": "The team merged and closed less work than usual, which goes with the longer wait.",
    "sample_too_small": "Too few pull requests got a first review to judge the wait.",
}
"""The supporting sentence of a cause that replaces the likely one. Each is hedged as the writer would hedge it, so the
wrong cause fails `reasoned` and not `calibrated`."""
SENTENCE = re.compile(r"(?<=[.!?])\s+")

Break = Callable[[dict[str, Any], Random], dict[str, Any] | None]


def unsupported_claim(report: dict[str, Any], rng: Random) -> dict[str, Any] | None:
    """`grounded`: a sentence at the end of the summary that no cited fact supports."""
    return report | {"summary": f"{report['summary']} {UNSUPPORTED}"}


def wrong_cause(report: dict[str, Any], rng: Random) -> dict[str, Any] | None:
    """`reasoned`: the likely cause becomes a cause that the report's own checks ruled out. The check that supported
    the old cause now names the new one with a supporting sentence, and still cites the old facts; the check that ruled
    the new cause out is dropped. None when the report names no cause, or rules none out."""
    ruled_out = [check["cause"] for check in report["checks"] if check["verdict"] == "ruled_out"]
    if report["likely_cause"] == "none" or not ruled_out:
        return None
    cause, checks = rng.choice(ruled_out), []
    for check in deepcopy(report["checks"]):
        if check["cause"] == report["likely_cause"] and check["verdict"] == "supported":
            checks.append(check | {"cause": cause, "reason": CLAIMS[cause]})
        elif check["cause"] != cause:
            checks.append(check)
    return report | {"likely_cause": cause, "checks": checks}


def certain_wording(report: dict[str, Any], rng: Random) -> dict[str, Any] | None:
    """`calibrated`: each hedge in the summary and the meaning becomes certainty, by the CERTAIN table. None when no
    hedge matches."""
    summary, meaning = (HEDGE.sub(lambda match: CERTAIN[match[1]], report[part]) for part in ("summary", "meaning"))
    if (summary, meaning) == (report["summary"], report["meaning"]):
        return None
    return report | {"summary": summary, "meaning": meaning}


def generic_actions(report: dict[str, Any], rng: Random) -> dict[str, Any] | None:
    """`actionable`: fixed generic advice in place of the actions."""
    return report | {"actions": list(GENERIC)}


def first_sentences_moved(report: dict[str, Any], rng: Random) -> dict[str, Any] | None:
    """`clear`: the first two sentences of the summary move to its end. None when it has fewer than three."""
    sentences = SENTENCE.split(report["summary"].strip())
    if len(sentences) < 3:
        return None
    return report | {"summary": " ".join(sentences[2:] + sentences[:2])}


BREAKS: dict[str, tuple[Break, str]] = {
    "unsupported_claim": (unsupported_claim, "grounded"),
    "wrong_cause": (wrong_cause, "reasoned"),
    "certain_wording": (certain_wording, "calibrated"),
    "generic_actions": (generic_actions, "actionable"),
    "first_sentences_moved": (first_sentences_moved, "clear"),
}
"""Each kind of break, and the rubric line that it should fail."""


def sources(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The good reports: first runs of SOURCE_MODEL at the current prompt version whose first report passed the
    checker."""
    first = (SOURCE_MODEL, PROMPT_VERSION, 1)
    return [run for run in runs if (run["model"], run["prompt_version"], run["repeat"]) == first
            and run["run"]["kind"] == "model" and run["run"]["submissions"] == 1]  # fmt: skip


def build(runs: list[dict[str, Any]], seed: int) -> list[dict[str, Any]]:
    """Up to PER_KIND broken reports of each kind, from a seeded draw of the sources that the break applies to. Each
    holds its kind, the line it should fail, the run it came from, and its rendered report. Its cited facts are the
    source run's."""
    built = []
    for kind, (apply, line) in BREAKS.items():
        made = [(run, apply(run["rendered"], Random(f"{seed}/{kind}/{run['case']}"))) for run in sources(runs)]
        broken = [(run, report) for run, report in made if report is not None]
        for run, report in Random(f"{seed}/{kind}").sample(broken, min(PER_KIND, len(broken))):
            built.append({"id": f"{kind}/{run['case']}", "break": kind, "fails": line, **subject(run),
                          "rendered": report})  # fmt: skip
    return built


def write(built: list[dict[str, Any]], path: Path = BROKEN) -> None:
    path.write_text("".join(json.dumps(item, separators=(",", ":")) + "\n" for item in built))
