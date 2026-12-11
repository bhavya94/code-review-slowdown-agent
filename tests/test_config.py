import ast
import re
import sys
import tomllib
from pathlib import Path

from review_health.config import Price, Settings

TOKEN = "fake-token-for-tests"
KEY = "fake-model-key-for-tests"
ROOT = Path(__file__).resolve().parents[1]


def test_each_package_that_the_source_imports_is_a_declared_dependency() -> None:
    imported = set()
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                imported.add(node.module.split(".")[0])
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    assert imported - set(sys.stdlib_module_names) - {"review_health"} == {re.split("[<>=]", d)[0] for d in declared}


def _project_files() -> list[Path]:
    """Every file of the project, without the tool folders and the local data."""
    skipped, files = {".venv", "data", "dist", "__pycache__"}, []
    for path in ROOT.rglob("*"):
        folders = path.relative_to(ROOT).parts[:-1]
        if path.is_file() and not skipped & set(folders) and not any(name.startswith(".") for name in folders):
            files.append(path)
    return files


def test_no_file_holds_a_string_that_the_documented_secret_scan_matches() -> None:
    """Runs the documented pattern over the project's files. It needs no git, so it also runs in an exported copy."""
    pattern = re.search(r"^P='(.+)'$", (ROOT / "docs" / "security.md").read_text(), re.MULTILINE)
    assert pattern is not None
    scan, files = re.compile(pattern[1]), _project_files()
    assert len(files) > 100
    assert [str(path.relative_to(ROOT)) for path in files if scan.search(path.read_text(errors="ignore"))] == []


def test_token_comes_from_the_environment_and_stays_hidden() -> None:
    settings = Settings.load({"GITHUB_TOKEN": TOKEN, "ANTHROPIC_API_KEY": KEY})
    assert settings.github_token is not None
    assert settings.github_token.get_secret_value() == TOKEN
    assert TOKEN not in repr(settings) and KEY not in repr(settings)
    assert settings.secrets() == [TOKEN, KEY]


def test_no_token_means_no_secret() -> None:
    settings = Settings.load({})
    assert settings.github_token is None and settings.anthropic_api_key is None
    assert settings.secrets() == []


def test_rules_come_from_the_toml_file(tmp_path: Path) -> None:
    config = tmp_path / "review_health.toml"
    config.write_text(
        '[bots]\nextra_logins = ["Release-Train"]\n[paths]\ntest = "^tests/"\ndocs = "^docs/"\n'
        '[store]\ndatabase = "/srv/review-health/review_health.db"\n[sync]\nhistory_days = 120\n'
        "[detector]\nthreshold = 4.0\nwatch = 2.5\nrelative_floor = 0.2\nmin_n = 8\n"
        "[detector.absolute_floors]\nhours = 2.0\n"
        '[agent]\nmodel = "claude-sonnet-5-5"\neffort = "low"\nmax_tokens = 8000\n'
        "max_tool_calls = 4\nmax_turns = 6\nmax_seconds = 30\n"
        "max_dollars_per_run = 0.5\nmax_dollars_total = 2.0\n"
        "[agent.prices.claude-sonnet-5-5]\ninput = 2.0\noutput = 10.0\ncache_write = 2.5\ncache_read = 0.1\n"
    )
    settings = Settings.load({}, config)
    assert settings.bot_logins == {"release-train"}
    assert settings.test_path.search("tests/test_sync.py")
    assert not settings.test_path.search("crates/uv/tests/it/sync.rs")
    assert (settings.database_path, settings.history_days) == (Path("/srv/review-health/review_health.db"), 120)
    assert (settings.detector.threshold, settings.detector.min_n, settings.detector.absolute_floors) == (
        4.0,
        8,
        {"hours": 2.0},
    )
    assert settings.detector.watch == 2.5
    assert settings.agent.prices[settings.agent.model] == Price(input=2.0, output=10.0, cache_write=2.5, cache_read=0.1)
    assert (settings.agent.max_dollars_per_run, settings.agent.max_dollars_total) == (0.5, 2.0)


def test_bundled_patterns_sort_real_paths() -> None:
    settings = Settings.load({})
    tests = ["crates/uv/tests/it/pip_install.rs", "tests/test_store.py", "pkg/client_test.go", "web/app.test.ts"]
    docs = ["docs/guides/install.md", "README.md", "CHANGELOG.rst", "Doc/howto/logging.html"]
    neither = ["crates/uv-resolver/src/lib.rs", "Cargo.toml", "docs_build.py"]
    assert all(settings.test_path.search(path) for path in tests)
    assert all(settings.docs_path.search(path) for path in docs)
    assert not any(settings.test_path.search(path) or settings.docs_path.search(path) for path in neither)


def test_the_fake_model_is_test_code_and_lives_under_tests() -> None:
    defines = re.compile(r"^class (FakeModel|Turn)\b", re.MULTILINE)
    assert [path for path in (ROOT / "src").rglob("*.py") if defines.search(path.read_text())] == []
    assert (ROOT / "tests" / "fake_model.py").exists()
