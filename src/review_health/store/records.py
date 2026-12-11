"""Frozen records, one per table row. Times are aware UTC datetimes.

No record holds a title, a description, comment text or a file path.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, Self, get_type_hints


def to_text(moment: datetime) -> str:
    """The stored form of a time: UTC, to the second, so text order is time order."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Row:
    """A record stored as one row of `table`, unique on the `key` columns."""

    table: ClassVar[str]
    key: ClassVar[tuple[str, ...]]
    decoders: ClassVar[dict[str, Callable[[Any], Any]]]
    """How to read each stored field back: text to a datetime, 0 or 1 to a bool."""

    def __init_subclass__(cls) -> None:
        # Worked out once, when a record class is defined, not once per row.
        super().__init_subclass__()
        cls.decoders = {}
        for name, hint in get_type_hints(cls).items():
            if hint in (datetime, datetime | None):
                cls.decoders[name] = datetime.fromisoformat
            elif hint in (bool, bool | None):
                cls.decoders[name] = bool

    def to_row(self) -> dict[str, Any]:
        return {name: to_text(value) if isinstance(value, datetime) else value for name, value in vars(self).items()}

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Self:
        values = {}
        for name in row.keys():  # a sqlite3.Row iterates over values, not names
            value, decode = row[name], cls.decoders.get(name)
            values[name] = decode(value) if decode and value is not None else value
        return cls(**values)


@dataclass(frozen=True)
class PullRequest(Row):
    table: ClassVar[str] = "pull_requests"
    key: ClassVar[tuple[str, ...]] = ("repo", "number")

    repo: str
    number: int
    author_login: str | None
    author_is_person: bool
    is_draft: bool
    state: str
    created_at: datetime
    opened_for_review_at: datetime | None
    merged_at: datetime | None
    closed_at: datetime | None
    updated_at: datetime
    additions: int
    deletions: int
    changed_files: int
    docs_only: bool
    touches_tests: bool


@dataclass(frozen=True)
class Review(Row):
    table: ClassVar[str] = "reviews"
    key: ClassVar[tuple[str, ...]] = ("review_id",)

    repo: str
    review_id: str
    pr_number: int
    reviewer_login: str | None
    reviewer_is_person: bool
    state: str
    submitted_at: datetime


@dataclass(frozen=True)
class Issue(Row):
    table: ClassVar[str] = "issues"
    key: ClassVar[tuple[str, ...]] = ("repo", "number")

    repo: str
    number: int
    author_is_person: bool
    created_at: datetime
    closed_at: datetime | None
    updated_at: datetime
    state_reason: str | None


@dataclass(frozen=True)
class SyncState(Row):
    """How far a repository's sync has got. `retry_at` is set when GitHub's rate limit stopped the last sync."""

    table: ClassVar[str] = "sync_state"
    key: ClassVar[tuple[str, ...]] = ("repo",)

    repo: str
    status: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    synced_through: datetime | None = None
    covered_from: datetime | None = None
    has_issues: bool | None = None
    error_code: str | None = None
    retry_at: datetime | None = None


@dataclass(frozen=True)
class Investigation(Row):
    """One investigation of one period. `report` is the saved report as JSON, set when the run ends."""

    table: ClassVar[str] = "investigations"
    key: ClassVar[tuple[str, ...]] = ("id",)

    id: str
    repo: str
    period: str
    synced_through: datetime
    model: str
    prompt_version: str
    status: str  # running, done, failed or interrupted
    started_at: datetime
    finished_at: datetime | None = None
    cost_usd: float = 0.0
    report: str | None = None


@dataclass(frozen=True)
class StepRecord(Row):
    """One step of an investigation: a model turn with its tokens, or a tool call. `input` and `fact_ids` are JSON."""

    table: ClassVar[str] = "steps"
    key: ClassVar[tuple[str, ...]] = ("investigation_id", "number")

    investigation_id: str
    number: int
    kind: str
    seconds: float
    tool: str | None
    input: str | None
    fact_ids: str
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    error: str | None


@dataclass(frozen=True)
class TranscriptEntry(Row):
    """What the model wrote or saw in one step of an investigation, as JSON: a model turn's text and the tool calls
    it asked for, or the content that a tool call sent back to it. No thinking and no provider field."""

    table: ClassVar[str] = "transcript"
    key: ClassVar[tuple[str, ...]] = ("investigation_id", "number")

    investigation_id: str
    number: int
    content: str
