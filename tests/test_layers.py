"""Imports point down only: a module imports its own area or a lower layer, never a higher one."""

import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "review_health"
ORDER = [
    ["config", "logs"],
    ["store"],
    ["github"],
    ["signals"],
    ["finding"],
    ["sync", "recount", "agent"],
    ["bench"],
    ["api"],
    ["cli"],
]
LAYERS = {area: rank for rank, areas in enumerate(ORDER) for area in areas}


def area_of(path: Path) -> str:
    """`store/records.py` is in area `store`; `cli.py` is in area `cli`."""
    return path.relative_to(PACKAGE).parts[0].removesuffix(".py")


def imported_areas(path: Path) -> set[str]:
    areas: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module == "review_health":
            modules = [f"review_health.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules = [node.module]
        else:
            continue
        areas |= {module.split(".")[1] for module in modules if module.startswith("review_health.")}
    return areas


def modules() -> list[Path]:
    return [path for path in PACKAGE.rglob("*.py") if path != PACKAGE / "__init__.py"]


def test_every_area_has_a_layer() -> None:
    assert {area_of(path) for path in modules()} <= LAYERS.keys()


def test_imports_point_down() -> None:
    wrong = [
        f"{path.relative_to(PACKAGE)} imports {target}"
        for path in modules()
        for target in imported_areas(path)
        if target != area_of(path) and LAYERS[target] >= LAYERS[area_of(path)]
    ]
    assert wrong == []
