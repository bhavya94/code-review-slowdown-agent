"""Splits: each one cuts a signal into fixed groups. Group names are words from code, never text from GitHub.

A split is judged over a window: the 8 baseline periods, then the period itself, last. Each group gets its own part of
the records, so every signal in `definitions.py` reads a group's part unchanged.
"""

from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import replace

from review_health.signals.definitions import Records, opened_in, pairs_in
from review_health.signals.periods import Period
from review_health.store.records import PullRequest, Review

SIZE_BANDS = (("xs", 10), ("s", 50), ("m", 200), ("l", 1000))  # the most lines changed in each band; above is xl
KINDS = ("docs_only", "touches_tests", "other")
AUTHOR_GROUPS = ("new", "occasional", "frequent")
FREQUENT = 5  # eligible pull requests in the other periods of the window
PR_SIGNALS = ("prs_opened", "median_first_review_wait_hours", "median_time_to_merge_hours",
              "median_review_to_merge_hours")  # fmt: skip
SPLITS = {"size_band": PR_SIGNALS, "kind": PR_SIGNALS, "author_group": PR_SIGNALS, "reviewer": ("reviews_done",)}
"""Each split, and the signals it applies to."""


def size_band(pr: PullRequest) -> str:
    """Lines changed: 0-10 is xs, 11-50 s, 51-200 m, 201-1000 l, and over 1000 xl."""
    lines = pr.additions + pr.deletions
    return next((band for band, most in SIZE_BANDS if lines <= most), "xl")


def kind(pr: PullRequest) -> str:
    """In this order of precedence: docs only, touches tests, other."""
    return "docs_only" if pr.docs_only else "touches_tests" if pr.touches_tests else "other"


def author_groups(window: list[Period], records: Records) -> dict[int, str]:
    """The group of each eligible pull request opened in the window, by number.

    It counts the eligible pull requests that the author opened in the other periods of the window: 0 is new, 1 to 4
    occasional, 5 or more frequent. For the period itself, the other periods are its 8 baseline periods. A baseline
    period leaves itself out the same way, so its groups mean the same thing.
    """
    opened = [opened_in(period, records) for period in window]
    everywhere = Counter(pr.author_login for prs in opened for pr in prs)
    groups = {}
    for prs in opened:
        here = Counter(pr.author_login for pr in prs)
        for pr in prs:
            others = everywhere[pr.author_login] - here[pr.author_login]
            groups[pr.number] = "new" if others == 0 else "frequent" if others >= FREQUENT else "occasional"
    return groups


def reviewer_labels(window: list[Period], records: Records) -> dict[str, str]:
    """`reviewer_a`, `reviewer_b`, ... for each reviewer in the window, by login. The login never leaves the service.

    The rank is by review pairs over the baseline, then by pairs in the period. The login only breaks a full tie, so the
    labels do not change from one run to the next.
    """
    *baseline, period = window
    past = Counter(reviewer for earlier in baseline for reviewer, _ in pairs_in(earlier, records))
    now = Counter(reviewer for reviewer, _ in pairs_in(period, records))
    ranked = sorted(past.keys() | now.keys(), key=lambda reviewer: (-past[reviewer], -now[reviewer], reviewer))
    return {reviewer: reviewer_label(rank) for rank, reviewer in enumerate(ranked, start=1)}


def reviewer_label(rank: int) -> str:
    """Letters, not digits, so a report can name a reviewer in prose: a to z, then aa, ab, and so on."""
    letters = ""
    while rank:
        rank, letter = divmod(rank - 1, 26)
        letters = chr(ord("a") + letter) + letters
    return f"reviewer_{letters}"


def groups(split: str, window: list[Period], records: Records) -> dict[str, Records]:
    """Each group's part of the records, in a fixed order. A group with no items keeps its place: its zeros count."""
    if split == "reviewer":
        labels = reviewer_labels(window, records)
        return {label: _reviews_by(records, reviewer) for reviewer, label in labels.items()}
    group_of: Callable[[PullRequest], str]
    if split == "size_band":
        names, group_of = (*(band for band, _ in SIZE_BANDS), "xl"), size_band
    elif split == "kind":
        names, group_of = KINDS, kind
    elif split == "author_group":
        by_number = author_groups(window, records)
        names, group_of = AUTHOR_GROUPS, lambda pr: by_number.get(pr.number, "outside the window")
    else:
        raise ValueError(f"Unknown split {split!r}. The splits are {', '.join(SPLITS)}.")
    group = {number: group_of(pr) for number, pr in records.pull_requests.items()}
    return {
        name: replace(records, pull_requests={n: pr for n, pr in records.pull_requests.items() if group[n] == name})
        for name in names
    }


def _reviews_by(records: Records, reviewer: str) -> Records:
    reviews = [review for review in records.reviews if review.reviewer_login == reviewer]
    by_pr: dict[int, list[Review]] = defaultdict(list)
    for review in reviews:
        by_pr[review.pr_number].append(review)
    return replace(records, reviews=reviews, reviews_by_pr=dict(by_pr))
