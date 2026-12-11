"""An investigation as a small JSON file: its row, its saved report and its steps, as the store holds them.

So a store with no model key can show a report that a real model wrote. Loading checks that the file belongs to the
store: the same repository, the same sync time, and a period that the store covers with its baseline.
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Self

from review_health.signals.periods import Period
from review_health.store.records import Investigation, Row, StepRecord, to_text
from review_health.store.store import Store

FORMAT = 1
JSON_FIELDS: dict[type[Row], tuple[str, ...]] = {Investigation: ("report",), StepRecord: ("input", "fact_ids")}
"""Fields that the store keeps as JSON text. The file holds them as JSON, so a reader can read the report."""


@dataclass(frozen=True)
class InvestigationFile:
    """One finished investigation and its steps."""

    investigation: Investigation
    steps: list[StepRecord]

    @classmethod
    async def from_store(cls, store: Store, investigation_id: str) -> Self:
        run = await store.read_investigation(investigation_id)
        if run is None or run.status != "done":
            raise ValueError(f"The store has no finished investigation with the ID {investigation_id!r}.")
        return cls(run, await store.read_steps(run.id))

    def write(self, path: Path) -> None:
        body = {"format": FORMAT, "investigation": _plain(self.investigation), "steps": list(map(_plain, self.steps))}
        path.write_text(json.dumps(body, indent=2) + "\n")

    @classmethod
    def read(cls, path: Path) -> Self:
        body = json.loads(path.read_text())
        if body.get("format") != FORMAT:
            raise ValueError(f"{path} is not an investigation file of format {FORMAT}.")
        return cls(_record(Investigation, body["investigation"]), [_record(StepRecord, s) for s in body["steps"]])

    async def to_store(self, store: Store) -> None:
        """Put the investigation into a store that holds its repository, synced to the same time, over its period."""
        run = self.investigation
        state = await store.read_sync_state(run.repo)
        if state is None or state.synced_through is None or state.covered_from is None:
            raise ValueError(f"The store does not hold {run.repo}. Load its snapshot first.")
        if state.synced_through != run.synced_through:
            raise ValueError(f"The investigation read {run.repo} synced through {to_text(run.synced_through)}, but "
                             f"the store holds it synced through {to_text(state.synced_through)}.")  # fmt: skip
        start, _, end = run.period.partition("..")
        period = Period(date.fromisoformat(start), date.fromisoformat(end))
        if state.covered_from > period.baseline()[0].start_at or period.end_at > state.synced_through:
            raise ValueError(f"The store covers {run.repo} from {to_text(state.covered_from)} to "
                             f"{to_text(state.synced_through)}: not the period {run.period} and its 8 baseline "
                             "periods.")  # fmt: skip
        if await store.find_investigation(run.repo, run.period, run.synced_through, run.model, run.prompt_version):
            raise ValueError("The store holds this investigation already: the same period, sync, model and prompt.")
        await store.upsert([run], self.steps)


def _plain(record: Row) -> dict[str, Any]:
    row = record.to_row()
    return row | {name: json.loads(row[name]) for name in JSON_FIELDS[type(record)] if row[name] is not None}


def _record[R: Row](kind: type[R], fields: dict[str, Any]) -> R:
    text = {name: json.dumps(fields[name]) for name in JSON_FIELDS[kind] if fields[name] is not None}
    values = fields | text
    return kind(**{name: _decode(kind, name, value) for name, value in values.items()})


def _decode(kind: type[Row], name: str, value: Any) -> Any:
    decode = kind.decoders.get(name)
    return decode(value) if decode and value is not None else value
