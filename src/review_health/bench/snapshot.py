"""Snapshots: one repository's stored records in a small file that holds no login, so the bench needs no token.

The file is gzip of JSON lines. The first line holds the repository and its sync state, and each later line is one
record as a list of values. Each login becomes a pseudonym, `user-0001` and on, in order of first appearance. A field
that no signal and no tool reads is not written: reading fills it in, as `_filled` says.
"""

import gzip
import json
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any, Self

from review_health.store.records import Issue, PullRequest, Review, Row, SyncState
from review_health.store.store import Store

FORMAT = 1
COLUMNS: dict[str, tuple[str, ...]] = {
    "pull_request": ("number", "author_login", "author_is_person", "is_draft", "state", "created_at",
                     "opened_for_review_at", "merged_at", "closed_at", "additions", "deletions", "docs_only",
                     "touches_tests"),
    "review": ("pr_number", "reviewer_login", "reviewer_is_person", "submitted_at"),
    "issue": ("number", "author_is_person", "created_at", "closed_at"),
}  # fmt: skip
KINDS: dict[str, type[Row]] = {"pull_request": PullRequest, "review": Review, "issue": Issue}
NOT_WRITTEN = "not_in_snapshot"  # the state of a review: no signal reads it


class Pseudonyms:
    """Gives each login a stable pseudonym, in the order the logins are first seen."""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}

    def __call__(self, login: str | None) -> str | None:
        if login is None:
            return None  # a deleted account
        return self.names.setdefault(login, f"user-{len(self.names) + 1:04d}")


@dataclass(frozen=True)
class Snapshot:
    """One repository's records and sync state, with pseudonyms in place of logins."""

    state: SyncState
    pull_requests: list[PullRequest]
    reviews: list[Review]
    issues: list[Issue]

    @classmethod
    async def from_store(cls, store: Store, repo: str, bot_logins: frozenset[str]) -> Self:
        """The repository's records as a snapshot. A login in `bot_logins` becomes a bot first."""
        state = await store.read_sync_state(repo)
        if state is None or state.synced_through is None or state.covered_from is None:
            raise ValueError(f"The store has no finished sync of {repo}.")
        names = Pseudonyms()

        def person(flag: bool, login: str | None) -> bool:
            return flag and (login or "").lower() not in bot_logins

        prs = sorted(await store.read_repo(PullRequest, repo), key=lambda pr: pr.number)
        prs = [replace(pr, author_login=names(pr.author_login),
                       author_is_person=person(pr.author_is_person, pr.author_login)) for pr in prs]  # fmt: skip
        reviews = sorted(
            await store.read_repo(Review, repo), key=lambda review: (review.submitted_at, review.review_id)
        )
        reviews = [replace(review, reviewer_login=names(review.reviewer_login),
                           reviewer_is_person=person(review.reviewer_is_person, review.reviewer_login))
                   for review in reviews]  # fmt: skip
        issues = sorted(await store.read_repo(Issue, repo), key=lambda issue: issue.number)
        done = SyncState(repo, "done", state.synced_through, state.synced_through, state.synced_through,
                         state.covered_from, state.has_issues)  # fmt: skip
        return cls(done, *_filled(repo, prs, reviews, issues))

    def write(self, path: Path) -> None:
        state = self.state
        lines: list[Any] = [{"format": FORMAT, "repo": state.repo, "covered_from": _text(state.covered_from),
                             "synced_through": _text(state.synced_through), "has_issues": state.has_issues,
                             "columns": COLUMNS}]  # fmt: skip
        for name, records in (("pull_request", self.pull_requests), ("review", self.reviews), ("issue", self.issues)):
            lines += [[name, *(record.to_row()[column] for column in COLUMNS[name])] for record in records]
        with gzip.open(path, "wt", encoding="utf-8") as file:
            file.writelines(json.dumps(line, separators=(",", ":")) + "\n" for line in lines)

    @classmethod
    def read(cls, path: Path) -> Self:
        with gzip.open(path, "rt", encoding="utf-8") as file:
            header, *rows = [json.loads(line) for line in file]
        if header.get("format") != FORMAT:
            raise ValueError(f"{path} is not a snapshot of format {FORMAT}.")
        repo = header["repo"]
        parts: dict[str, list[Any]] = {name: [] for name in COLUMNS}
        for name, *values in rows:
            kind = KINDS[name]
            fields = {"repo": repo} | dict(zip(header["columns"][name], values, strict=True))
            parts[name].append({key: _decode(kind, key, value) for key, value in fields.items()})
        prs = [
            PullRequest(**fields, updated_at=fields["created_at"], changed_files=0) for fields in parts["pull_request"]
        ]
        reviews = [Review(**fields, review_id="", state=NOT_WRITTEN) for fields in parts["review"]]
        issues = [Issue(**fields, updated_at=fields["created_at"], state_reason=None) for fields in parts["issue"]]
        synced_through = datetime.fromisoformat(header["synced_through"])
        state = SyncState(repo, "done", synced_through, synced_through, synced_through,
                          datetime.fromisoformat(header["covered_from"]), header["has_issues"])  # fmt: skip
        return cls(state, *_filled(repo, prs, reviews, issues))

    async def to_store(self, store: Store) -> None:
        """Put the records and the sync state into a store that does not hold the repository yet."""
        if await store.read_sync_state(self.state.repo) is not None:
            raise ValueError(f"The store holds {self.state.repo} already. Load the snapshot into another database.")
        await store.upsert(self.pull_requests, self.reviews, self.issues)
        await store.upsert([self.state])


def _filled(
    repo: str, prs: Iterable[PullRequest], reviews: Iterable[Review], issues: Iterable[Issue]
) -> tuple[list[PullRequest], list[Review], list[Issue]]:
    """The fields that a snapshot does not write, set to the values that reading gives them."""
    return (
        [replace(pr, updated_at=pr.created_at, changed_files=0) for pr in prs],
        [replace(review, review_id=f"{repo}/{i}", state=NOT_WRITTEN) for i, review in enumerate(reviews, start=1)],
        [replace(issue, updated_at=issue.created_at, state_reason=None) for issue in issues],
    )


def _text(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _decode(kind: type[Row], name: str, value: Any) -> Any:
    decode = kind.decoders.get(name)
    return decode(value) if decode and value is not None else value
