"""The checker: code reads every report the model submits, before any of it leaves the service.

It returns plain error strings, one per problem, and an empty list when the report passes. The harness sends the
errors back to the model once, as the repair turn.
"""

import re
from collections.abc import Iterator, Mapping

from review_health.agent.causes import CAUSES
from review_health.agent.report import Report
from review_health.finding.facts import Fact, JudgedFact

PLACEHOLDER = re.compile(r"\{\{(fact|center|score|n):([^{}\s]+)\}\}")
"""`{{fact:ID}}` is the fact's value, and `{{n:ID}}` its sample size. `{{center:ID}}` and `{{score:ID}}` are a judged
fact's baseline center and its score."""
UNIT_AFTER = re.compile(r"\}\}\s*(hours?|h|lines?|percent|%)(?![A-Za-z])", re.IGNORECASE)
"""A unit right after a placeholder: code writes the unit already, so "20.75 hours hours" would reach the reader."""
SENTENCE_END = re.compile(r"[.!?]+(?:\s+|$)")
SENTENCES = {"summary": (1, 5), "reason": (1, 3), "meaning": (1, 3)}
MOST_ACTIONS = 3


def text_fields(report: Report) -> Iterator[tuple[str, str]]:
    """Each text field the model wrote, with where it is."""
    yield "summary", report.summary
    for i, check in enumerate(report.checks):
        yield f"checks[{i}].reason", check.reason
    yield "meaning", report.meaning
    for i, action in enumerate(report.actions):
        yield f"actions[{i}]", action


def cited(report: Report) -> list[str]:
    """Every fact ID the report cites, in its check lists or its placeholders, in order and once each."""
    ids = [fact_id for _, text in text_fields(report) for _, fact_id in PLACEHOLDER.findall(text)]
    ids += [fact_id for check in report.checks for fact_id in check.fact_ids]
    return list(dict.fromkeys(ids))


def sentences(text: str) -> int:
    plain = PLACEHOLDER.sub("x", text)  # a fact ID holds dots
    return len([part for part in SENTENCE_END.split(plain) if part.strip()])


def check(report: Report, facts: Mapping[str, Fact]) -> list[str]:
    """The six rules. `facts` is the run's ledger: every fact that the first message or a tool returned."""
    errors = _counts(report)
    for where, text in text_fields(report):
        if re.search(r"\d", PLACEHOLDER.sub("", text)):
            errors.append(f"{where} has a digit outside a placeholder. Write each number as {{{{fact:ID}}}}.")
        for unit in UNIT_AFTER.findall(text):
            errors.append(f"{where} writes {unit!r} right after a placeholder. Code writes the unit: leave it out.")
        for kind, fact_id in PLACEHOLDER.findall(text):
            if fact_id not in facts:
                errors.append(f"{where} cites {fact_id}, which no tool returned.")
            elif kind != "fact" and getattr(facts[fact_id], kind, None) is None:
                errors.append(f"{where} asks for the {kind} of {fact_id}, which has none.")
    for i, entry in enumerate(report.checks):
        errors += [f"checks[{i}] cites {fact_id}, which no tool returned." for fact_id in entry.fact_ids
                   if fact_id not in facts]  # fmt: skip
        cause = CAUSES.get(entry.cause)
        judged = [fact for fact_id in entry.fact_ids if isinstance(fact := facts.get(fact_id), JudgedFact)]
        if cause and entry.verdict == "supported" and (gap := cause.support_gap(judged, facts)):
            errors.append(f"checks[{i}] says {cause.id} is supported, but {gap.rstrip('.')}.")
        if cause and entry.verdict == "ruled_out" and (gap := cause.rule_out_gap(judged)):
            errors.append(f"checks[{i}] rules out {cause.id}, but {gap}.")
    supported = {entry.cause for entry in report.checks if entry.verdict == "supported"}
    if report.likely_cause != "none" and report.likely_cause not in supported:
        errors.append(f"likely_cause is {report.likely_cause}, but no check supports it. Use none, or support it.")
    return errors


def _counts(report: Report) -> list[str]:
    errors = []
    counted = [("summary", report.summary), ("meaning", report.meaning)]
    counted += [(f"checks[{i}].reason", entry.reason) for i, entry in enumerate(report.checks)]
    for where, text in counted:
        fewest, most = SENTENCES[where.split(".")[-1]]
        if not fewest <= sentences(text) <= most:
            errors.append(f"{where} has {sentences(text)} sentences; it needs {fewest} to {most}.")
    errors += [f"checks[{i}] cites no fact." for i, entry in enumerate(report.checks) if not entry.fact_ids]
    if len(report.actions) > MOST_ACTIONS:
        errors.append(f"actions has {len(report.actions)} items; the most is {MOST_ACTIONS}.")
    return errors
