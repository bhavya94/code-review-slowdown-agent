"""The one entry point, `review-health`. Only this module parses arguments or prints."""

import argparse
import asyncio
import json
import time
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import uvicorn

from review_health import logs
from review_health.agent.anthropic_model import AnthropicModel
from review_health.agent.confidence import TABLE, ConfidenceTable
from review_health.agent.investigation_file import InvestigationFile
from review_health.agent.prompt import PROMPT_VERSION
from review_health.api.app import create_app
from review_health.bench import (
    bakeoff,
    broken,
    cases,
    confidence,
    evals,
    gate,
    judge_runner,
    judge_scores,
    three_way,
    three_way_scores,
)
from review_health.bench.config import SETS, BenchConfig, HeldOutClosed
from review_health.bench.detection import MOST_FLAGS, DetectorScores, choose, flagged, sweep
from review_health.bench.history import History
from review_health.bench.judge import JUDGE_PROMPT_VERSION, LINES, Judge, JudgeSettings, rubric
from review_health.bench.judge_runner import JudgeRunner, read_grades
from review_health.bench.runner import ALL_CASES, Runner, agreement, draw, latest, read_runs
from review_health.bench.scores import AgentScores, right
from review_health.bench.snapshot import Snapshot
from review_health.config import Settings
from review_health.finding.service import FindingService, NotCovered
from review_health.github.client import GitHubClient
from review_health.github.names import InvalidRepoName, RepoName
from review_health.github.parse import PageParser
from review_health.recount.rest import RECOUNTED, RestCounter, compare
from review_health.signals.definitions import SIGNALS
from review_health.signals.periods import Period
from review_health.store.store import Store
from review_health.sync.job import SyncJob

type Handler = Callable[[Settings, argparse.Namespace], int | None]
type Commands = argparse._SubParsersAction[argparse.ArgumentParser]


def main(argv: Sequence[str] | None = None) -> None:
    args = _parser().parse_args(argv)
    settings = Settings.load()
    if args.database:
        settings = replace(settings, database_path=args.database)
    if args.command == "sync" and args.history_days:
        settings = replace(settings, history_days=args.history_days)
    logs.configure(settings.secrets())
    code = HANDLERS[(args.command, getattr(args, "action", None))](settings, args)
    if code is not None:
        raise SystemExit(code)


def _serve(settings: Settings, args: argparse.Namespace) -> None:
    # log_config=None keeps uvicorn's records on the redacting handler.
    uvicorn.run(create_app(settings), host=args.host, port=args.port, log_config=None)


# One handler for each command, by (command, action). Only `serve` returns None: it does not exit on its own.
HANDLERS: dict[tuple[str, str | None], Handler] = {
    ("serve", None): _serve,
    ("sync", None): lambda settings, args: asyncio.run(_sync(settings, args.repo)),
    ("recount", None): lambda settings, args: asyncio.run(_recount(settings, args.repo, args.start, args.end)),
    ("snapshot", "export"): lambda settings, args: asyncio.run(_snapshot(settings, "export", args.repo, args.file)),
    ("snapshot", "load"): lambda settings, args: asyncio.run(_snapshot(settings, "load", None, args.file)),
    ("investigation", "export"): lambda settings, args: asyncio.run(_investigation(settings, args.id, args.file)),
    ("investigation", "load"): lambda settings, args: asyncio.run(_investigation(settings, None, args.file)),
    ("bench", "fitness"): lambda settings, args: asyncio.run(_fitness(settings)),
    ("bench", "cases"): lambda settings, args: asyncio.run(_cases(settings, args.name)),
    ("bench", "tune"): lambda settings, args: asyncio.run(_tune(settings)),
    ("bench", "score"): lambda settings, args: asyncio.run(_score(settings, args.name)),
    ("bench", "confidence"): lambda settings, args: _confidence(settings),
    ("bench", "table"): lambda settings, args: asyncio.run(_table(settings)),
    ("bench", "evals"): lambda settings, args: asyncio.run(_evals(settings)),
    ("bench", "bakeoff"): lambda settings, args: asyncio.run(_bakeoff(settings)),
    ("bench", "broken"): lambda settings, args: _broken(),
    ("bench", "gate"): lambda settings, args: asyncio.run(_gate(settings, args.update)),
    ("bench", "run"): lambda settings, args: asyncio.run(
        _run(settings, args.name, args.budget, args.model, args.repeat)
    ),
    ("bench", "judge"): lambda settings, args: asyncio.run(
        _judge(settings, args.name, args.budget, args.repeat, args.limit)
    ),
    ("bench", "judge-scores"): lambda settings, args: _judge_scores(),
    ("bench", "judge-sample"): lambda settings, args: _judge_sample(args.out),
    ("bench", "three-way-run"): lambda settings, args: asyncio.run(
        _three_way_run(settings, args.budget, args.model, args.arm, args.limit)
    ),
    ("bench", "three-way"): lambda settings, args: _three_way(),
}


def _parser() -> argparse.ArgumentParser:
    """The parser of every command. `--help` lists the commands in the order that they are added here."""
    parser = argparse.ArgumentParser(prog="review-health")
    parser.add_argument("--database", type=Path, help="the SQLite file, instead of the TOML file's")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve the HTTP API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    sync = commands.add_parser("sync", help="copy one repository from GitHub into the store, as the API does")
    sync.add_argument("repo", help="owner/name, such as astral-sh/uv")
    sync.add_argument("--history-days", type=int, help="how far back a first sync reaches, instead of the TOML file's")
    recount = commands.add_parser("recount", help="count six signals again through GitHub's REST API, and compare")
    recount.add_argument("repo", help="owner/name, such as astral-sh/uv")
    recount.add_argument("start", metavar="from", type=date.fromisoformat, help="first day, such as 2026-11-10")
    recount.add_argument(
        "end", metavar="to", type=date.fromisoformat, help="the day after the last, such as 2026-11-24"
    )
    snapshot = commands.add_parser("snapshot", help="write a repository's records to a file with no login, or load one")
    snapshots = snapshot.add_subparsers(dest="action", required=True)
    export = snapshots.add_parser("export", help="write one repository's stored records to a snapshot file")
    export.add_argument("repo", help="owner/name, such as astral-sh/uv")
    export.add_argument("file", type=Path, help="the snapshot file to write, such as uv.jsonl.gz")
    load = snapshots.add_parser("load", help="put a snapshot into the store, with its sync state")
    load.add_argument("file", type=Path, help="a snapshot file")
    investigation = commands.add_parser("investigation", help="write a finished investigation to a file, or load one")
    investigations = investigation.add_subparsers(dest="action", required=True)
    saved = investigations.add_parser("export", help="write one finished investigation and its steps to a JSON file")
    saved.add_argument("id", help="the investigation's ID, from the API")
    saved.add_argument("file", type=Path, help="the JSON file to write")
    loaded = investigations.add_parser("load", help="put an investigation file into a store that holds its repository")
    loaded.add_argument("file", type=Path, help="an investigation file")
    _bench_parser(commands)
    return parser


def _bench_parser(commands: Commands) -> None:
    bench = commands.add_parser("bench", help="plant known problems in real history, and score what the service finds")
    benches = bench.add_subparsers(dest="action", required=True)
    benches.add_parser("fitness", help="count, for every bench repository, the periods with enough waits to judge")
    build = benches.add_parser("cases", help="build a set's case list from bench/bench.toml and the snapshots")
    build.add_argument("--set", dest="name", choices=SETS, default="tune", help="the repositories to build from")
    benches.add_parser("tune", help="try each detector threshold on the tuning repositories; held-out ones never")
    score = benches.add_parser("score", help="score the three layers on a set's committed case list, in full")
    score.add_argument("--set", dest="name", choices=SETS, default="tune", help="the repositories to score")
    benches.add_parser("confidence", help="fit the confidence table on the tuning runs, and write it")
    benches.add_parser("table", help="every score of every open set, as one table, with no model")
    benches.add_parser("evals", help="write config/evals.json: the held-out figures that the page's Evals tab shows")
    benches.add_parser("bakeoff", help="the robust score against five classic methods; write bench/bakeoff.json")
    benches.add_parser("broken", help="write bench/judge/broken.jsonl: good reports, each broken on purpose, by code")
    gated = benches.add_parser("gate", help="compare every score with bench/baseline.json; exit 1 if one fell")
    gated.add_argument("--update", action="store_true", help="write the current scores as the new baseline")
    paid = benches.add_parser("run", help="the one paid command: the real model on a set's drawn cases")
    paid.add_argument("--budget", type=float, required=True, help="the most this command may spend, in dollars")
    paid.add_argument("--model", help="a model with a price row in the TOML file, instead of the TOML file's model")
    paid.add_argument("--set", dest="name", choices=SETS, default="tune", help="the repositories to draw from")
    paid.add_argument("--repeat", type=int, default=1, help="2 or 3: run the agreement cases again")
    judged = benches.add_parser("judge", help="the paid judge: grade stored and broken reports on the rubric")
    judged.add_argument("--budget", type=float, required=True, help="the most this command may spend, in dollars")
    judged.add_argument("--set", dest="name", choices=judge_runner.SETS, help="grade one set only, instead of both")
    judged.add_argument("--repeat", type=int, choices=(1, 2), default=1, help="2: grade the seeded 40 a second time")
    judged.add_argument("--limit", type=int, help="grade at most this many reports now, such as 5 to measure the cost")
    benches.add_parser("judge-scores", help="the judge's scores from the stored grades, and against human labels")
    labelling = benches.add_parser("judge-sample", help="write the 30 reports for a person to label, and their key")
    labelling.add_argument("--out", type=Path, required=True, help="the labelling set to write, such as labels.json")
    arms = benches.add_parser("three-way-run", help="paid: the one-call arms on the held-out cases, then their grades")
    arms.add_argument("--budget", type=float, required=True, help="the most this command may spend, in dollars")
    arms.add_argument("--model", help="a model with a price row in the TOML file, instead of the TOML file's model")
    arms.add_argument("--arm", choices=three_way.NEW_ARMS, help="run one arm only, instead of both")
    arms.add_argument("--limit", type=int, help="run at most this many cases now, such as 3 to measure the cost")
    benches.add_parser("three-way", help="the loop against the one-call arms, from the stored runs and grades")


def _repo(full_name: str) -> RepoName | None:
    owner, _, name = full_name.partition("/")
    try:
        return RepoName(owner, name)
    except InvalidRepoName as error:
        print(f"{full_name!r} is not a repository name. {error}")
        return None


async def _sync(settings: Settings, full_name: str) -> int:
    """Run one sync in this process. The exit code is 0 when it is done."""
    repo = _repo(full_name)
    if repo is None:
        return 2
    if settings.github_token is None:
        print("Set GITHUB_TOKEN first: the sync reads GitHub with it.")
        return 2
    store = await Store.open(settings.database_path)
    client = GitHubClient(settings.github_token)
    job = SyncJob(repo, store, client, PageParser(settings), settings.history_days)
    started = time.monotonic()
    try:
        state = await job.run()
    finally:
        await client.aclose()
        await store.close()
    print(f"{repo}: {state.status} in {time.monotonic() - started:.1f} s, error code {state.error_code}")
    print(f"saved {job.saved} with {client.calls} GitHub calls and {client.points} rate points")
    print(f"covered from {state.covered_from} to {state.synced_through}; issues on GitHub: {state.has_issues}")
    return 0 if state.status == "done" else 1


async def _recount(settings: Settings, full_name: str, start: date, end: date) -> int:
    """Count six signals again through the REST API and print one table. The exit code is 0 on a full match."""
    repo = _repo(full_name)
    if repo is None:
        return 2
    if settings.github_token is None:
        print("Set GITHUB_TOKEN first: the recount reads GitHub with it.")
        return 2
    try:
        period = Period(start, end)
    except ValueError as error:
        print(error)
        return 2
    store = await Store.open(settings.database_path)
    counter = RestCounter(settings.github_token, settings.bot_logins)
    try:
        records, synced_through = await FindingService(store, settings.detector).records(str(repo), period, period)
        service = {name: SIGNALS[name](period, records) for name in RECOUNTED}
        recount, changed = await counter.count(repo, period, synced_through, records.has_issues)
    except NotCovered as gap:
        print(gap)
        return 2
    finally:
        await counter.aclose()
        await store.close()
    rows = compare(service, recount, changed)
    print(f"{repo} {period}: the service against a REST recount, ignoring events after {synced_through}")
    print(f"{'signal':<32}{'service':>10}{'recount':>10}  result")
    for row in rows:
        result = "match" if row.match else "MISMATCH"
        print(f"{row.signal:<32}{_shown(row.service):>10}{_shown(row.recount):>10}  {result}")
        if row.differs:
            print(f"{'':<32}differs: {', '.join(row.differs)}   (* changed after the sync)")
    print(f"{counter.calls} REST calls")
    return 0 if all(row.match for row in rows) else 1


def _shown(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f}" if float(value).is_integer() else f"{value:.2f}"


async def _snapshot(settings: Settings, action: str, full_name: str | None, file: Path) -> int:
    """Export one repository to a snapshot file, or load one. The exit code is 0 when it worked."""
    store = await Store.open(settings.database_path)
    try:
        if full_name is not None:
            snapshot = await Snapshot.from_store(store, full_name, settings.bot_logins)
            snapshot.write(file)
            done = "wrote"
        else:
            snapshot = Snapshot.read(file)
            await snapshot.to_store(store)
            done = "loaded"
    except (ValueError, OSError) as error:
        print(error)
        return 2
    finally:
        await store.close()
    state = snapshot.state
    print(f"{state.repo}: {done} {len(snapshot.pull_requests)} pull requests, {len(snapshot.reviews)} reviews and "
          f"{len(snapshot.issues)} issues; {file.stat().st_size} bytes")  # fmt: skip
    print(f"covered from {state.covered_from} to {state.synced_through}; issues on GitHub: {state.has_issues}")
    return 0


async def _investigation(settings: Settings, investigation_id: str | None, file: Path) -> int:
    """Export one finished investigation to a file, or load one. The exit code is 0 when it worked."""
    store = await Store.open(settings.database_path)
    try:
        if investigation_id is not None:
            saved = await InvestigationFile.from_store(store, investigation_id)
            saved.write(file)
            done = "wrote"
        else:
            saved = InvestigationFile.read(file)
            await saved.to_store(store)
            done = "loaded"
    except (ValueError, OSError) as error:
        print(error)
        return 2
    finally:
        await store.close()
    run = saved.investigation
    print(f"{run.repo} {run.period}: {done} investigation {run.id} by {run.model}, prompt version "
          f"{run.prompt_version}, {len(saved.steps)} steps, ${run.cost_usd:.3f}")  # fmt: skip
    return 0


async def _cases(settings: Settings, name: str) -> int:
    """Build and write one set's case list. The thresholds in the TOML file decide which periods are quiet."""
    config = BenchConfig.load()
    try:
        repos = config.repos(name)
    except HeldOutClosed as closed:
        print(closed)
        return 2
    history = await History.open([config.snapshot(repo) for repo in repos], settings.detector)
    try:
        built, notes = await cases.build(history, config, repos)
    finally:
        await history.close()
    cases.write(config.cases_file(name), built)
    print(f"{len(built)} cases in {config.cases_file(name).relative_to(config.root.parent)}, under threshold "
          f"{settings.detector.threshold} and watch {settings.detector.watch}")  # fmt: skip
    for repo in repos:
        counts = Counter(case.plant for case in built if case.repo == repo)
        print(f"  {repo}: " + ", ".join(f"{plant} {count}" for plant, count in counts.items()))
    for note in notes:
        print(f"  note: {note}")
    return 0


async def _fitness(settings: Settings) -> int:
    """Whether each repository in bench.toml fits: 8 or more bench periods with 10 or more first-review waits."""
    config = BenchConfig.load()
    for name, listed in config.repositories.items():
        repos = [repo for repo in listed if config.snapshot(repo).exists()]
        for repo in sorted(set(listed) - set(repos)):
            print(f"{name:<9}{repo:<28}no snapshot yet")
        history = await History.open([config.snapshot(repo) for repo in repos], settings.detector)
        try:
            for repo in repos:
                enough, periods = await cases.fitness(history, config, repo)
                verdict = "fits" if enough >= cases.FIT_PERIODS else "does not fit"
                print(f"{name:<9}{repo:<28}{enough:>3} of {periods} periods have 10 or more waits: {verdict}")
        finally:
            await history.close()
    return 0


async def _tune(settings: Settings) -> int:
    """Layer 1's threshold search, on the tuning repositories only, and the threshold that the fixed rule picks."""
    config = BenchConfig.load()
    if config.frozen:
        print("The tuned values are frozen: bench.toml says frozen = true. Tuning has ended.")
        return 2
    repos = config.repos("tune")
    history = await History.open([config.snapshot(repo) for repo in repos], settings.detector)
    try:
        table = await sweep(history, config, repos, settings.detector)
    finally:
        await history.close()
    print(f"Layer 1 on the tuning repositories: {', '.join(repos)}. Shares with their counts and 90% intervals.")
    _detector_table(table)
    chosen = choose(table)
    why = "it is the lowest threshold whose headline flag rate is 10% or less"
    if (chosen.flag_rate.value or 0.0) > MOST_FLAGS:
        why = "no threshold has a headline flag rate of 10% or less, so the rule takes the lowest flag rate"
    print(f"The rule picks threshold {chosen.threshold} and watch {chosen.watch}: {why}.")
    return 0


def _detector_table(table: list[DetectorScores]) -> None:
    sizes = sorted({k for row in table for k in row.recall})
    print(f"{'threshold':>9} {'watch':>5}  {'wait flagged, untouched':<26}{'any signal unusual':<26}"
          + "".join(f"{f'recall at {k:g}x':<26}" for k in sizes))  # fmt: skip
    for row in table:
        cells = [row.flag_rate, row.any_rate, *(row.recall.get(k) for k in sizes)]
        print(f"{row.threshold:>9} {row.watch:>5}  " + "".join(f"{str(cell):<26}" for cell in cells))


async def _measured(settings: Settings, name: str) -> gate.Measured:
    """Every score of one set. Raises HeldOutClosed for the held-out set before the freeze."""
    config = BenchConfig.load()
    repos = config.repos(name)
    listed, runs = cases.read(config.cases_file(name)), read_runs(config.root / "runs.jsonl")
    history = await History.open([config.snapshot(repo) for repo in repos], settings.detector)
    try:
        return await gate.measure(history, config, repos, listed, runs, settings.detector, ConfidenceTable.load())
    finally:
        await history.close()


async def _score(settings: Settings, name: str) -> int:
    """The three layers of one set, in full, under the TOML file's thresholds."""
    try:
        found = await _measured(settings, name)
    except HeldOutClosed as closed:
        print(closed)
        return 2
    print(f"The {name} set: {', '.join(BenchConfig.load().repositories[name])}. {found.cases} cases; "
          f"{found.periods} untouched periods.")  # fmt: skip
    print("Each share has its count and a 90% bootstrap interval over cases. Cases of one repository are not "
          "independent, so the intervals are too narrow.")  # fmt: skip
    print("\nLayer 1, the detector: is the wait flagged (unusual and up)?")
    _detector_table([found.layer1])
    print("\nLayer 2, the cause rules: on the full ledger of each judged case, which causes may be supported?")
    print(f"{'plant':<16}{'cases':>6}{'judged':>7}  {'planted cause':<26}{'and another too':<26}{'no cause':<26}"
          "other causes that may be supported")  # fmt: skip
    for row in found.layer2:
        others = ", ".join(f"{cause} {count}" for cause, count in row.others.most_common())
        cells = (row.supportable, row.ambiguous, row.restraint)
        print(f"{row.plant:<16}{row.cases:>6}{row.judged:>7}  " + "".join(f"{str(c):<26}" for c in cells) + others)
    for name_version, agent in found.layer3.items():
        model, version = name_version.split(" ")
        _agent_table(model, version, agent)
        if name_version in found.reliability:
            _reliability(found.reliability[name_version])
    return 0


async def _table(settings: Settings) -> int:
    """`make bench`: every score of every open set, as one table."""
    columns = {}
    for name in SETS:
        try:
            columns[name] = gate.flat(await _measured(settings, name))
        except HeldOutClosed:
            continue
    print("Every bench score: the share, its count and a 90% bootstrap interval over cases.")
    print(f"{'score':<52}" + "".join(f"{name:<34}" for name in columns))
    for row in dict.fromkeys(row for found in columns.values() for row in found):
        print(f"{row:<52}" + "".join(f"{str(found.get(row, '')):<34}" for found in columns.values()))
    return 0


async def _evals(settings: Settings) -> int:
    """`bench evals`: measure the held-out set as `make bench` does, and write the figures that the page shows."""
    try:
        found = await _measured(settings, evals.SET)
    except HeldOutClosed as closed:
        print(closed)
        return 2
    model, first, second = _judged()
    judge = judge_scores.summary(model, first, second, _human(first), _human_before(model)) if first else None
    summary = evals.summary(found, read_runs(BenchConfig.load().root / "runs.jsonl"), judge, _ablation())
    evals.write(summary)
    print(f"Wrote {evals.EVALS.name}: the {evals.SET} set, prompt version {summary['prompt_version']}.")
    print(json.dumps(evals.shown(summary), indent=2))
    return 0


async def _bakeoff(settings: Settings) -> int:
    """`bench bakeoff`: each method under one threshold rule, on layer 1's planted slowdowns. No model runs."""
    config = BenchConfig.load()
    try:
        tune, held = [await _bakeoff_samples(settings, config, name) for name in SETS]
    except HeldOutClosed as closed:
        print(closed)
        return 2
    summary = bakeoff.summary(tune, held, settings.detector)
    path = config.root / bakeoff.BAKEOFF.name
    bakeoff.write(summary, path)
    _bakeoff_table(summary)
    print(f"\nWrote {path.relative_to(config.root.parent)}.")
    return 0


async def _bakeoff_samples(settings: Settings, config: BenchConfig, name: str) -> bakeoff.Samples:
    repos = config.repos(name)
    slowdowns = [case for case in cases.read(config.cases_file(name)) if case.plant == "slowdown"]
    history = await History.open([config.snapshot(repo) for repo in repos], settings.detector)
    try:
        return await bakeoff.gather(history, config, repos, slowdowns, settings.detector)
    finally:
        await history.close()


def _bakeoff_table(summary: dict[str, Any]) -> None:
    rows, sizes = summary["rows"], [f"held-out {size}x" for size in summary["rows"][0]["recall"]]
    print("The bake-off: six ways to score the wait for a first review against its 8 baseline periods, on layer 1's "
          "planted slowdowns and untouched periods. Each share has its count and a 90% Wilson interval.")  # fmt: skip
    print(f"The rule, the same for every method. {summary['rule']} {summary['flat']}\n")
    _bakeoff_rows(rows, ["tuning recall", "tuning false flags", *sizes, "held-out false flags"])
    print(f"\nOptimistic, so kept apart. {summary['budget_rule']}\n")
    _bakeoff_rows(summary["budget"], [*sizes, "held-out false flags"])
    n = next(iter(rows[0]["recall"].values()))[1]
    print("\nWhat these figures cannot say:")
    print("- The held-out set was opened once already, for the first bench results. This is its second use.")
    print("- An untouched period is real history, and may hold a real slowdown. So a false flag may be a true one.")
    print("- The cases sit in periods that were quiet under the product at 5.0. That choice used the robust score.")
    print(f"- With {n} cases of a size, a gap of 3 or 4 cases is not shown to be real. The held-out differences that "
          "are larger than the intervals, where two 90% Wilson intervals do not overlap:")  # fmt: skip
    for view, label in (("rule", "under the rule"), ("budget", "in the optimistic view")):
        for line in summary["apart"][view] or ["none"]:
            print(f"    {label}: {line}")
    print(f"\nThe reading: {summary['reading']}")


def _bakeoff_rows(rows: list[dict[str, Any]], headers: list[str]) -> None:
    wide = 24
    print((f"{'method':<26}{'threshold':>9}  " + "".join(f"{header:<{wide}}" for header in headers)).rstrip())
    for row in rows:
        tuned = [row["tune"]["recall"], row["tune"]["false_flags"]] if "tune" in row else []
        cells = [*tuned, *row["recall"].values(), row["false_flags"]]
        print((f"{bakeoff.name_of(row):<26}{bakeoff.threshold_text(row['threshold']):>9}  "
               + "".join(f"{_wilson(cell):<{wide}}" for cell in cells)).rstrip())  # fmt: skip


def _wilson(counts: list[int]) -> str:
    low, high = bakeoff.wilson(*counts)
    return f"{counts[0]} of {counts[1]} [{low:.2f}, {high:.2f}]"


async def _gate(settings: Settings, update: bool) -> int:
    """`make gate`: each score against the committed baseline. The exit code is 1 when one fell past the margin."""
    path, now = BenchConfig.load().root / "baseline.json", dict[str, float | None]()
    for name in SETS:
        try:
            found = gate.flat(await _measured(settings, name))
        except HeldOutClosed:
            continue
        now |= {f"{name}/{row}": value.value for row, value in found.items()}
    if update:
        gate.write_baseline(path, 0.02, now)
        print(f"Wrote {len(now)} scores to {path.name}, with a margin of 0.02.")
        return 0
    margin, baseline = gate.read_baseline(path)
    fell = gate.fallen(baseline, now, margin)
    print(f"{len(baseline)} scores against the baseline, with a margin of {margin}: "
          + (f"{len(fell)} fell." if fell else "none fell."))  # fmt: skip
    for line in fell:
        print(f"  {line}")
    return 1 if fell else 0


def _reliability(found: confidence.Reliability) -> None:
    print("  confidence, by the key in config/confidence.json: bin, stated, observed share right")
    for name, stated, observed in found.bins:
        print(f"    {name:<10}{stated:<8}{observed}")
    (score, low, high), (base, base_low, base_high) = found.brier, found.constant
    print(f"  Brier score {score:.3f} [{low:.3f}, {high:.3f}]; a constant forecast at the tuning share right: "
          f"{base:.3f} [{base_low:.3f}, {base_high:.3f}]. Lower is better.")  # fmt: skip


def _agent_table(model: str, version: str, found: AgentScores) -> None:
    print(f"\nLayer 3, the agent: {model}, prompt version {version}, {found.runs} runs.")
    rows = [("cause match, flagged planted-cause cases", found.cause_match),
            ("restraint: slowdown, none, shrunk sample", found.restraint),
            ("end to end: flagged, then named", found.end_to_end), ("first report passed the checker", found.first_try),
            ("same cause in three runs", found.agreement)]  # fmt: skip
    for label, value in rows:
        print(f"  {label:<44}{value}")
    print(f"  {'ended as a template, by reason':<44}{dict(found.templates) or 'none'}")
    print("  per run, median and 90th percentile: " + ", ".join(
        f"{name} {middle:.3g} / {top:.3g}" for name, (middle, top) in found.spent.items()))  # fmt: skip
    print("  planted cause -> named cause: runs")
    for (planted, named), count in sorted(found.confusion.items()):
        print(f"    {planted:<28}-> {named:<28}{count}")


async def _run(settings: Settings, name: str, budget: float, model_id: str | None, repeat: int) -> int:
    """The paid runs of one set: print the plan and its cost, then run until done or until the budget could pass."""
    config, rules = BenchConfig.load(), replace(settings.agent, model=model_id or settings.agent.model)
    try:
        repos = config.repos(name)
    except HeldOutClosed as closed:
        print(closed)
        return 2
    if rules.model not in rules.prices or settings.anthropic_api_key is None:
        print(f"Set ANTHROPIC_API_KEY, and give {rules.model} a price row in the TOML file.")
        return 2
    listed, path = cases.read(config.cases_file(name)), config.root / "runs.jsonl"
    history = await History.open([config.snapshot(repo) for repo in repos], settings.detector)
    model = AnthropicModel(settings.anthropic_api_key, rules)
    try:
        hits = {case.id for case in listed if case.plant not in ALL_CASES and flagged(await history.finding(case))}
        chosen = draw(listed, hits, config.seed)
        chosen = agreement(chosen, config.seed) if repeat > 1 else chosen
        everything = read_runs(path)
        stored = latest(everything, rules.model, PROMPT_VERSION, repeat)
        todo = [case for case in chosen if case.id not in stored
                or (stored[case.id]["run"]["reason"] or "").startswith("model_error")]  # fmt: skip
        costs = [run["run"]["cost_usd"] for run in everything if (run["model"], run["prompt_version"]) == (
            rules.model, PROMPT_VERSION)]  # fmt: skip
        mean = sum(costs) / len(costs) if costs else None
        print(f"Plan: the {name} set, {rules.model}, prompt version {PROMPT_VERSION}, repeat {repeat}. {len(chosen)} "
              f"cases drawn: {dict(Counter(case.plant for case in chosen))}. {len(todo)} to run.")  # fmt: skip
        estimate = "not measured yet"
        if mean is not None:
            estimate = f"about ${len(todo) * mean:.2f}, at the measured ${mean:.3f} a run over {len(costs)} runs"
        print(f"Cost: {estimate}. Budget ${budget:.2f}: a run starts only while what is spent, plus "
              f"${2 * rules.max_dollars_per_run:.2f}, stays within it.")  # fmt: skip
        runner = Runner(history, model, rules, path, budget)
        for outcome in await runner.run(chosen, repeat):
            if outcome.saved:
                record, named = outcome.saved["run"], outcome.saved["report"]["likely_cause"]
                print(f"  {outcome.case.id}: named {named}, planted {outcome.case.cause}; {record['kind']} "
                      f"{record['reason'] or ''} ${record['cost_usd']:.3f}, {record['wall_seconds']:.0f} s, "
                      f"{record['model_turns']} turns, {record['submissions']} submissions")  # fmt: skip
    finally:
        await model.aclose()
        await history.close()
    total = sum(run["run"]["cost_usd"] for run in read_runs(path))
    stop = f" Stopped before {runner.stopped_at.id}: it could pass the budget." if runner.stopped_at else ""
    print(f"Spent ${runner.spent:.3f} now; ${total:.3f} on every stored run.{stop}")
    return 0


async def _judge(settings: Settings, name: str | None, budget: float, repeat: int, limit: int | None) -> int:
    """The judge's paid grades: print the plan and its cost, then grade until done or until the budget could pass."""
    config, judging = BenchConfig.load(), JudgeSettings.load()
    rules = replace(settings.agent, model=judging.model, effort=judging.effort, max_tokens=judging.max_tokens,
                    max_seconds=judging.max_seconds)  # fmt: skip
    if rules.model not in rules.prices or settings.anthropic_api_key is None:
        print(f"Set ANTHROPIC_API_KEY, and give {rules.model} a price row in the TOML file.")
        return 2
    everything = judge_runner.items(read_runs(config.root / "runs.jsonl"), read_runs(broken.BROKEN))
    chosen = judge_runner.again(everything, config.seed) if repeat == 2 else everything
    chosen = [item for item in chosen if name in (None, item.key["set"])]
    model = AnthropicModel(settings.anthropic_api_key, rules)
    price = rules.prices[rules.model]
    runner = JudgeRunner(Judge(model, rubric()), rules.model, price, rules.max_tokens, judge_runner.GRADES, budget)
    todo = runner.todo(chosen, repeat)[:limit]
    print(f"Plan: the judge {rules.model} at {rules.effort} effort, judge prompt version {JUDGE_PROMPT_VERSION}, "
          f"repeat {repeat}. {len(chosen)} reports chosen: {dict(Counter(item.key['set'] for item in chosen))}. "
          f"{len(todo)} to grade now.")  # fmt: skip
    judge = (rules.model, JUDGE_PROMPT_VERSION)
    measured = [grade for grade in read_grades()
                if grade["calls"] and (grade["judge_model"], grade["judge_prompt_version"]) == judge]  # fmt: skip
    estimate = "not measured yet"
    if measured:
        cost, calls = sum(grade["cost_usd"] for grade in measured), sum(grade["calls"] for grade in measured)
        estimate = (f"about ${len(todo) * cost / len(measured):.2f}, at the measured ${cost / len(measured):.4f} a "
                    f"grade and ${cost / calls:.4f} a call, over {len(measured)} grades")  # fmt: skip
    most = max((runner.ceiling(item) for item in todo), default=0.0)
    print(f"Cost: {estimate}. A grade costs at most ${most:.3f}: two calls at full length. Budget ${budget:.2f}: a "
          "grade starts only while what is spent, plus the most of every grade in flight, plus its own most, stays "
          "within it.")  # fmt: skip
    try:
        saved = await runner.run(todo, repeat)
    finally:
        await model.aclose()
    for grade in saved:
        failed = [line for line, entry in (grade["lines"] or {}).items() if not entry["pass"]]
        result = f"fails {', '.join(failed) or 'none'}" if grade["lines"] else f"no grade: {grade['error']}"
        print(f"  {grade['set']}/{grade['break'] or '-'}/{grade['model']}/{grade['case']}: {result}; "
              f"{grade['calls']} calls, ${grade['cost_usd']:.4f}, {grade['wall_seconds']:.0f} s")  # fmt: skip
    per_call = f", ${runner.spent / runner.calls:.4f} a call" if runner.calls else ""
    total = sum(grade["cost_usd"] for grade in read_grades())
    stop = f" Stopped before {runner.stopped_at.id}: it could pass the budget." if runner.stopped_at else ""
    print(f"Spent ${runner.spent:.4f} now on {len(saved)} grades and {runner.calls} calls{per_call}; "
          f"${total:.4f} on every stored grade.{stop}")  # fmt: skip
    return 0


def _judged() -> tuple[str, dict[tuple[object, ...], dict[str, Any]], dict[tuple[object, ...], dict[str, Any]]]:
    """The judge model, and its graded reports at repeat 1 and at repeat 2."""
    model, grades = JudgeSettings.load().model, read_grades()
    return model, judge_scores.graded(grades, model, 1), judge_scores.graded(grades, model, 2)


def _human(first: dict[tuple[object, ...], dict[str, Any]]) -> dict[str, judge_scores.Agreement] | None:
    """The person against the judge, or None while no labels are stored."""
    if not judge_scores.LABELS.exists():
        return None
    key = json.loads(judge_scores.KEY.read_text())
    return judge_scores.human(judge_scores.read_labels(judge_scores.LABELS, key), key, first)


def _human_before(model: str) -> dict[str, judge_scores.Agreement] | None:
    """The person against the judge's prompt version before this one, or None when it has no grades or no labels."""
    earlier = judge_scores.graded(read_grades(), model, 1, judge_scores.BEFORE)
    return _human(earlier) if earlier else None


def _judge_scores() -> int:
    """`bench judge-scores`: what the judge says of the stored and broken reports, and of itself. No model runs."""
    config = BenchConfig.load()
    model, first, second = _judged()
    if not first:
        print(f"No grades by {model} at judge prompt version {JUDGE_PROMPT_VERSION}: run `review-health bench judge`.")
        return 2
    runs = read_runs(config.root / "runs.jsonl")
    texts = {judge_scores.report_key(item.key): item.text
             for item in judge_runner.items(runs, read_runs(broken.BROKEN))}  # fmt: skip
    failed = [grade for grade in read_grades() if grade["lines"] is None and grade["judge_model"] == model
              and grade["judge_prompt_version"] == JUDGE_PROMPT_VERSION]  # fmt: skip
    print(f"The judge: {model}, judge prompt version {JUDGE_PROMPT_VERSION}. {len(first)} reports graded once, "
          f"{len(second)} of them twice; {len(failed)} grades failed. Each share has its count and a 90% bootstrap "
          "interval over reports.")  # fmt: skip
    shares = judge_scores.pass_shares(first)
    print("\nThe stored reports that pass each line, by writer model:")
    print(f"  {'line':<12}" + "".join(f"{name:<30}" for name in shares))
    for line in LINES:
        print(f"  {line:<12}" + "".join(f"{str(found[line]):<30}" for found in shares.values()))
    print("\nThe broken reports: failed on the line the break should fail (the catch rate); the same reports unbroken,")
    print("failed on that line already; and the other lines the judge failed on the broken ones.")
    print(f"  {'kind':<23}{'line':<12}{'caught':<30}{'unbroken, failed already':<30}other lines failed")
    for kind, catch in judge_scores.catches(first).items():
        others = ", ".join(f"{line} {count}" for line, count in catch.others.most_common()) or "none"
        print(f"  {kind:<23}{catch.line:<12}{str(catch.caught):<30}{str(catch.before):<30}{others}")
    print("\nSelf-agreement: the reports graded twice that got the same grade both times.")
    for line, found in judge_scores.self_agreement(first, second).items():
        print(f"  {line:<12}{found}")
    print(f"\nReasons whose every quote is in the text the judge read, word for word: "
          f"{judge_scores.quotes_in_text(first, texts)}")  # fmt: skip
    human = _human(first)
    if human is None:
        print(f"\nHuman labels: none yet. `review-health bench judge-sample --out <file>` writes the set to label; "
              f"the labels go in {judge_scores.LABELS.relative_to(config.root.parent)}.")  # fmt: skip
        return 0
    labelled = sum(human[LINES[0]].table)
    print(f"\nHuman labels against the judge, on {labelled} labelled reports that the judge graded. The table counts "
          "(person, judge): pass-pass, pass-fail, fail-pass, fail-fail.")  # fmt: skip
    _print_agreement(human)
    before = _human_before(model)
    if before:
        print(f"\nThe same labels against judge prompt version {judge_scores.BEFORE}. The person's labels shaped "
              f"version {JUDGE_PROMPT_VERSION}, so its kappa above is not a clean test.")  # fmt: skip
        _print_agreement(before)
    return 0


def _print_agreement(human: dict[str, judge_scores.Agreement]) -> None:
    """One row for each rubric line: the table, the raw agreement, and kappa with its interval."""
    for line, agreed in human.items():
        kappa = "-" if agreed.kappa is None else f"{agreed.kappa:.2f}"
        bounds = "" if agreed.low is None else f" [{agreed.low:.2f}, {agreed.high:.2f}]"
        note = f"  fewer than {judge_scores.FEW} fails from a rater: kappa means little" if agreed.few else ""
        raw = "-" if agreed.raw is None else f"{agreed.raw:.2f}"
        print(f"  {line:<12}{' '.join(f'{count:>3}' for count in agreed.table)}   agreement {raw}   kappa "
              f"{kappa}{bounds}{note}")  # fmt: skip


def _judge_sample(out: Path) -> int:
    """`bench judge-sample`: the labelling set, to `out`, and its key, beside the grades."""
    config = BenchConfig.load()
    runs, made = read_runs(config.root / "runs.jsonl"), read_runs(broken.BROKEN)
    everything = judge_runner.items(runs, made)
    listed = {case.id: case for name in SETS for case in cases.read(config.cases_file(name))}
    named, reports = judge_scores.reports_of(runs, made)
    chosen = judge_scores.sample(everything, listed, named, config.seed)
    labelling, key = judge_scores.labelling_files(chosen, reports, rubric())
    out.write_text(json.dumps(labelling, indent=2) + "\n")
    judge_scores.KEY.write_text(json.dumps(key, indent=2) + "\n")
    print(f"Wrote {len(chosen)} items to {out}, and their key to {judge_scores.KEY.relative_to(config.root.parent)}.")
    stored = Counter((item.key["model"], right(listed[item.key["case"]], named[judge_scores.report_key(item.key)]))
                     for item in chosen if item.key["set"] == "stored")  # fmt: skip
    for (model, found), count in sorted(stored.items()):
        print(f"  stored, {model}, {'right' if found else 'wrong'} cause: {count}")
    for kind, count in Counter(item.key["break"] for item in chosen if item.key["break"]).items():
        print(f"  broken, {kind}: {count}")
    return 0


def _broken() -> int:
    """Break good reports on purpose, by code, and write them with the line each should fail. No model runs."""
    config = BenchConfig.load()
    runs = read_runs(config.root / "runs.jsonl")
    built = broken.build(runs, config.seed)
    broken.write(built)
    print(f"Wrote {len(built)} broken reports to {broken.BROKEN.relative_to(config.root.parent)}, from "
          f"{len(broken.sources(runs))} first runs of {broken.SOURCE_MODEL} whose first report passed the "
          "checker:")  # fmt: skip
    for kind, (_, line) in broken.BREAKS.items():
        print(f"  {kind:<24}should fail {line:<12}{sum(item['break'] == kind for item in built)}")
    return 0


def _confidence(settings: Settings) -> int:
    """Fit the confidence table on the tuning runs: choose the key by Brier score, then write the table."""
    config = BenchConfig.load()
    by_id = {case.id: case for case in cases.read(config.cases_file("tune"))}
    runs = [run for run in read_runs(config.root / "runs.jsonl") if run["case"] in by_id]
    groups = {f"{model} {version}": [(by_id[i], run) for i, run in latest(runs, model, version).items()]
              for model, version in dict.fromkeys((run["model"], run["prompt_version"]) for run in runs)}  # fmt: skip
    if not groups:
        print("No tuning runs are stored: there is nothing to fit.")
        return 2
    threshold = settings.detector.threshold
    main = groups.get(f"{settings.agent.model} {PROMPT_VERSION}") or next(iter(groups.values()))
    key, briers = confidence.choose(main, threshold)
    print("Brier score of each key on the tuning runs: " + ", ".join(f"{k} {b:.4f}" for k, b in briers.items()))
    fitted = confidence.table(groups, key, threshold)
    TABLE.write_text(json.dumps(fitted.to_json(), indent=2) + "\n")
    print(f"Chose {key}; wrote {TABLE.relative_to(config.root.parent)}:")
    for name, found in fitted.tables.items():
        print(f"  {name}: share right {found['base_rate']}; " + ", ".join(
            f"{b} {v['right']}/{v['runs']} -> {v['confidence']}" for b, v in found["bins"].items()))  # fmt: skip
    return 0


def _three_way_plan(model: str, arms: list[str], cases_chosen: int, todo: Sequence[tuple[Any, str]], limit: int | None,
                    budget: float, ceiling: float) -> None:  # fmt: skip
    """Print what the paid command is about to do, and what it should cost at the cost of the stored runs."""
    stored = [run for run in read_runs(three_way.RUNS) if (run["model"], run["prompt_version"]) == (
        model, PROMPT_VERSION)]  # fmt: skip
    print(f"Plan: {model}, prompt version {PROMPT_VERSION}, arms {', '.join(arms)}, on the {cases_chosen} "
          f"{three_way.SET} cases with a stored loop run of it. {len(todo)} runs to do now"
          + (f", on the first {limit} cases that miss one." if limit else "."))  # fmt: skip
    for name in arms:
        costs = [run["run"]["cost_usd"] for run in stored if run["arm"] == name]
        left, mean = sum(each == name for _, each in todo), sum(costs) / max(len(costs), 1)
        estimate = (f"about ${left * mean:.2f}, at the measured ${mean:.4f} a run over {len(costs)} runs"
                    if costs else "not measured yet")  # fmt: skip
        print(f"  {name}: {left} to run; cost {estimate}.")
    print(f"Budget ${budget:.2f}, for the runs and then the grades: a run starts only while what is spent, plus "
          f"${ceiling:.2f}, stays within it.")  # fmt: skip


async def _three_way_run(settings: Settings, budget: float, model_id: str | None, arm: str | None,
                         limit: int | None) -> int:  # fmt: skip
    """The paid one-call arms on the held-out cases whose loop run of the model is stored, then the judge's grades of
    their reports: print the plan and its cost, then run and grade until done or until the budget could pass."""
    config, judging = BenchConfig.load(), JudgeSettings.load()
    rules = replace(settings.agent, model=model_id or settings.agent.model)
    judge_rules = replace(settings.agent, model=judging.model, effort=judging.effort, max_tokens=judging.max_tokens,
                          max_seconds=judging.max_seconds)  # fmt: skip
    if rules.model not in rules.prices or judging.model not in rules.prices or settings.anthropic_api_key is None:
        print(f"Set ANTHROPIC_API_KEY, and give {' and '.join(dict.fromkeys([rules.model, judging.model]))} a price "
              "row in the TOML file.")  # fmt: skip
        return 2
    arms = [arm] if arm else list(three_way.NEW_ARMS)
    listed = cases.read(config.cases_file(three_way.SET))
    chosen = three_way.loop_cases(listed, read_runs(config.root / "runs.jsonl"), rules.model)
    history = await History.open([config.snapshot(repo) for repo in config.repos(three_way.SET)], settings.detector)
    model, judge_model = AnthropicModel(settings.anthropic_api_key, rules), None
    try:
        runner = three_way.ArmRunner(history, model, rules, budget)
        todo = runner.todo(chosen, arms, limit)
        _three_way_plan(rules.model, arms, len(chosen), todo, limit, budget, runner.ceiling)
        saved = await runner.run(todo)
        for one in saved:
            record, case = one["run"], next(case for case in chosen if case.id == one["case"])
            print(f"  {one['arm']:<13}{case.id}: named {one['report']['likely_cause']}, planted {case.cause}; "
                  f"{record['kind']} {record['reason'] or ''} ${record['cost_usd']:.4f}, {record['wall_seconds']:.0f} "
                  f"s, {record['model_turns']} turns, {record['submissions']} submissions")  # fmt: skip
        stop = runner.stopped_at
        if stop:
            print(f"  Stopped before {stop[1]} on {stop[0].id}: it could pass the budget.")
        judge_model = AnthropicModel(settings.anthropic_api_key, judge_rules)
        grader = JudgeRunner(Judge(judge_model, rubric()), judging.model, rules.prices[judging.model],
                             judging.max_tokens, three_way.GRADES, budget - runner.spent)  # fmt: skip
        items = three_way.judge_items(read_runs(three_way.RUNS), rules.model, arms)
        grades = await grader.run(grader.todo(items, 1), 1)
        for grade in grades:
            failed = [line for line, entry in (grade["lines"] or {}).items() if not entry["pass"]]
            result = f"fails {', '.join(failed) or 'none'}" if grade["lines"] else f"no grade: {grade['error']}"
            print(f"  graded {grade['set']}/{grade['case']}: {result}; ${grade['cost_usd']:.4f}")
        if grader.stopped_at:
            print(f"  Stopped grading before {grader.stopped_at.id}: it could pass the budget.")
    finally:
        await model.aclose()
        if judge_model:
            await judge_model.aclose()
        await history.close()
    runs_total = sum(run["run"]["cost_usd"] for run in read_runs(three_way.RUNS))
    grades_total = sum(grade["cost_usd"] for grade in read_grades(three_way.GRADES))
    print(f"Spent ${runner.spent:.4f} on {len(saved)} runs and ${grader.spent:.4f} on {len(grades)} grades now; "
          f"${runs_total:.4f} on every stored three-way run, ${grades_total:.4f} on every three-way "
          "grade.")  # fmt: skip
    return 0


def _ablation() -> dict[str, Any] | None:
    """The three-way test's counts, from the stored runs and grades, or None while no one-call run is stored."""
    config = BenchConfig.load()
    listed = {case.id: case for case in cases.read(config.cases_file(three_way.SET))}
    runs, judge = read_runs(config.root / "runs.jsonl"), JudgeSettings.load().model
    return three_way_scores.summary(listed, runs, read_runs(three_way.RUNS), read_grades(),
                                    read_grades(three_way.GRADES), judge)  # fmt: skip


def _three_way() -> int:
    """`bench three-way`: does the agent's tool loop add anything over one plain model call? No model runs."""
    found = _ablation()
    if found is None:
        print("No one-call run is stored: run `review-health bench three-way-run` first.")
        return 2
    print("The three-way test: the agent's tool loop (loop), against one call with every fact the read tools could "
          "return (all_facts),\nand one call with the finding alone (finding_only). Same cases, model, report schema, "
          "checker and judge. No model runs.\nEach share is a count with its 90% Wilson interval; each median is per "
          "run.")  # fmt: skip
    wide, label = 24, 34
    heads = ["cause match", "restraint", "first report passed", "ended as a template"]
    print(f"\n{'model, arm':<{label}}" + "".join(f"{head:<{wide}}" for head in heads)
          + f"{'cost':>9}{'seconds':>9}{'input tokens':>14}")  # fmt: skip
    for model, entry in found["models"].items():
        for arm, row in entry["rows"].items():
            shares = [row[name] for name in ("cause", "restraint", "first_try", "templates")]
            cells = "".join(f"{three_way_scores.wilson_text(share):<{wide}}" for share in shares)
            print(f"{f'{model}, {arm}':<{label}}{cells}{'$' + format(row['median_cost_usd'], '.3f'):>9}"
                  f"{row['median_seconds']:>9.1f}{row['median_input_tokens']:>14,.0f}")  # fmt: skip
    print(f"\nThe judge ({found['judge_model']}): the graded reports that pass each rubric line. A template is not "
          "graded.")  # fmt: skip
    print(f"{'model, arm':<{label}}" + "".join(f"{line:<{wide}}" for line in LINES))
    for model, entry in found["models"].items():
        for arm, row in entry["rows"].items():
            print(f"{f'{model}, {arm}':<{label}}" + "".join(f"{three_way_scores.wilson_text(row[line]):<{wide}}"
                                                              for line in LINES))  # fmt: skip
    print("\nThe paired view: the arms share their cases, so each one-call arm is compared with the loop case by case. "
          "Per measure:\nthe cases both got right, only the loop, only the one-call arm, neither; and the exact "
          f"McNemar p on the cases only one got right.\nA p below {three_way_scores.CHANCE} counts as larger than "
          "chance.")  # fmt: skip
    for model, entry in found["models"].items():
        print(f"\n{model}, {entry['cases']} cases")
        print(f"  {'arm':<14}{'measure':<12}{'both':>6}{'only loop':>11}{'only arm':>10}{'neither':>9}{'p':>8}")
        for arm, measures in entry["paired"].items():
            for measure, view in measures.items():
                print(f"  {arm:<14}{measure:<12}{view['both']:>6}{view['only_loop']:>11}{view['only_arm']:>10}"
                      f"{view['neither']:>9}{view['p']:>8.3f}")  # fmt: skip
    beats = three_way_scores.larger_than_chance(found["models"])
    print("\nLarger than chance at this size: " + ("; ".join(beats) if beats else "none.") + " With about 37 cases, "
          "only a large difference can show: a gap of a few cases is not shown to be real.")  # fmt: skip
    print("\nWhat these figures cannot say:")
    for limit in found["limits"]:
        print(f"- {limit}")
    print(f"\nThe reading: {found['reading']}")
    return 0
