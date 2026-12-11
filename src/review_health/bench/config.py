"""The bench's own settings, from `bench/bench.toml`, and the case: one planted problem in one period."""

import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from random import Random
from typing import Any, Self

from review_health.bench.plants import CAUSES
from review_health.signals.periods import Period

BENCH = Path(__file__).resolve().parents[3] / "bench"
SETS = ("tune", "held-out")


class HeldOutClosed(Exception):
    """A held-out score was asked for before the tuned values were frozen."""


@dataclass(frozen=True)
class BenchConfig:
    """What `bench/bench.toml` says. The snapshots and the case lists sit in folders beside it."""

    seed: int
    period_days: int
    last_end: date
    min_quiet: int
    frozen: bool
    repositories: dict[str, list[str]]  # by set: tune or held-out
    plants: dict[str, list[dict[str, Any]]]  # by plant: the settings of each of its cases
    root: Path = BENCH

    @classmethod
    def load(cls, root: Path = BENCH) -> Self:
        with (root / "bench.toml").open("rb") as file:
            table = tomllib.load(file)
        return cls(**table | {"last_end": date.fromisoformat(table["last_end"]), "root": root})

    def repos(self, name: str) -> list[str]:
        """The repositories of a set. The held-out set stays closed until the tuned values are frozen."""
        if name == "held-out" and not self.frozen:
            raise HeldOutClosed("The held-out repositories stay closed until bench.toml says frozen = true.")
        return self.repositories[name]

    def snapshot(self, repo: str) -> Path:
        return self.root / "snapshots" / f"{repo.replace('/', '__')}.jsonl.gz"

    def cases_file(self, name: str) -> Path:
        return self.root / "cases" / f"{name}.jsonl"


@dataclass(frozen=True)
class Case:
    """One repository, one period, one plant with its settings, and the bench seed. The ID names all of them."""

    repo: str
    period: Period
    plant: str
    settings: dict[str, Any]
    seed: int

    @property
    def cause(self) -> str:
        """The planted cause: what a right answer names. `none` means no cause on the list."""
        return CAUSES[self.plant]

    @property
    def id(self) -> str:
        """Such as `uv/2026-08-04/slowdown/k=3.0/s1`."""
        label = ",".join(f"{name}={value}" for name, value in self.settings.items()) or "-"
        return f"{self.repo.split('/')[1]}/{self.period.start}/{self.plant}/{label}/s{self.seed}"

    def rng(self) -> Random:
        """The case's own random source: the same ID always draws the same."""
        return Random(self.id)

    def to_json(self) -> dict[str, Any]:
        return {"id": self.id, "repo": self.repo, "period": str(self.period), "plant": self.plant,
                "settings": self.settings, "seed": self.seed, "cause": self.cause}  # fmt: skip

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Self:
        start, end = (date.fromisoformat(day) for day in data["period"].split(".."))
        return cls(data["repo"], Period(start, end), data["plant"], data["settings"], data["seed"])
