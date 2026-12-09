"""Turns GitHub pages into records by the data rules. File paths, and any text a page holds, stop here."""

from datetime import datetime
from typing import Any

from review_health.config import Settings
from review_health.github.client import Page
from review_health.github.names import RepoName
from review_health.store.records import Issue, PullRequest, Review

DOCS_ONLY_MAX_FILES = 100  # GitHub lists at most 100 paths, so a bigger pull request is never docs only.


def opened_for_review_at(node: dict[str, Any]) -> datetime | None:
    """When the pull request opened for review. The first draft event, by time, decides."""
    events = sorted(node["timelineItems"]["nodes"], key=lambda event: event["createdAt"])
    if events and events[0]["__typename"] == "ReadyForReviewEvent":
        return datetime.fromisoformat(events[0]["createdAt"])  # opened as a draft, then marked ready
    if not events and node["isDraft"]:
        return None  # opened as a draft and never marked ready
    return datetime.fromisoformat(node["createdAt"])


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class PageParser:
    """Owns the configured rules: extra bot logins, and the test and docs path patterns."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def is_person(self, author: dict[str, Any] | None) -> bool:
        """False for a deleted account, a Bot, a login ending in `[bot]`, or a login in the TOML list."""
        if author is None or author["__typename"] == "Bot":
            return False
        login: str = author["login"]
        return not login.endswith("[bot]") and login.lower() not in self._settings.bot_logins

    def pull_requests(self, repo: RepoName, page: Page) -> tuple[list[PullRequest], list[Review]]:
        """The page's pull requests, and their submitted reviews. A pending review has no time and is left out."""
        pull_requests, reviews = [], []
        for node in page.nodes:
            pull_requests.append(self._pull_request(str(repo), node))
            reviews += [
                Review(
                    repo=str(repo),
                    review_id=review["id"],
                    pr_number=node["number"],
                    reviewer_login=review["author"]["login"] if review["author"] else None,
                    reviewer_is_person=self.is_person(review["author"]),
                    state=review["state"],
                    submitted_at=datetime.fromisoformat(review["submittedAt"]),
                )
                for review in node["reviews"]["nodes"]
                if review["submittedAt"]
            ]
        return pull_requests, reviews

    def issues(self, repo: RepoName, page: Page) -> list[Issue]:
        return [
            Issue(
                repo=str(repo),
                number=node["number"],
                author_is_person=self.is_person(node["author"]),
                created_at=datetime.fromisoformat(node["createdAt"]),
                closed_at=_time(node["closedAt"]),
                updated_at=datetime.fromisoformat(node["updatedAt"]),
                state_reason=node["stateReason"],
            )
            for node in page.nodes
        ]

    def _pull_request(self, repo: str, node: dict[str, Any]) -> PullRequest:
        # The paths set two flags here and go no further. GitHub can send no file list at all: then neither flag is set.
        paths = [file["path"] for file in (node["files"] or {"nodes": []})["nodes"]]
        docs_only = 0 < len(paths) and node["changedFiles"] <= DOCS_ONLY_MAX_FILES
        return PullRequest(
            repo=repo,
            number=node["number"],
            author_login=node["author"]["login"] if node["author"] else None,
            author_is_person=self.is_person(node["author"]),
            is_draft=node["isDraft"],
            state=node["state"],
            created_at=datetime.fromisoformat(node["createdAt"]),
            opened_for_review_at=opened_for_review_at(node),
            merged_at=_time(node["mergedAt"]),
            closed_at=_time(node["closedAt"]),
            updated_at=datetime.fromisoformat(node["updatedAt"]),
            additions=node["additions"],
            deletions=node["deletions"],
            changed_files=node["changedFiles"],
            docs_only=docs_only and all(self._settings.docs_path.search(path) for path in paths),
            touches_tests=any(self._settings.test_path.search(path) for path in paths),
        )
