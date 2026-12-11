import ast
from datetime import date
from pathlib import Path

import httpx

from review_health.api import app as app_module
from review_health.api.app import create_app
from review_health.api.errors import ApiError

TOKEN = "fake-token-for-tests"


async def call(method: str, path: str, params: dict[str, str] | None = None) -> httpx.Response:
    """Call the real app, plus three routes that fail on purpose, so each error path can be reached."""
    app = create_app()

    async def period(start: date) -> dict[str, str]:
        return {"start": start.isoformat()}

    async def not_synced() -> None:
        raise ApiError(409, "not_synced", "astral-sh/uv has no data for this period.", {"repo": "astral-sh/uv"})

    async def crash() -> None:
        raise RuntimeError(f"GitHub refused {TOKEN}")

    app.add_api_route("/test/period", period)
    app.add_api_route("/test/not-synced", not_synced)
    app.add_api_route("/test/crash", crash)
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://service") as client:
        return await client.request(method, path, params=params)


async def test_healthz() -> None:
    reply = await call("GET", "/healthz")
    assert reply.status_code == 200
    assert reply.json() == {"status": "ok"}


async def test_api_reference_carries_the_project_name() -> None:
    reply = await call("GET", "/openapi.json")
    assert reply.json()["info"]["title"] == "code-review-slowdown-agent"


async def test_unknown_path_uses_the_error_shape() -> None:
    reply = await call("GET", "/v1/repos/astral-sh/uv/unknown")
    assert reply.status_code == 404
    assert reply.json() == {"error": {"code": "not_found", "message": "Not Found", "details": {}}}


async def test_wrong_method_uses_the_error_shape() -> None:
    reply = await call("POST", "/healthz")
    assert reply.status_code == 405
    assert reply.json()["error"]["code"] == "method_not_allowed"
    assert reply.headers["allow"] == "GET"


async def test_invalid_input_names_the_field_without_echoing_it() -> None:
    reply = await call("GET", "/test/period", params={"start": "2026-13-40"})
    assert reply.status_code == 422
    error = reply.json()["error"]
    assert error["code"] == "invalid_request"
    assert [item["field"] for item in error["details"]["errors"]] == ["query.start"]
    assert "2026-13-40" not in reply.text


async def test_route_error_uses_the_error_shape() -> None:
    reply = await call("GET", "/test/not-synced")
    assert reply.status_code == 409
    assert reply.json() == {
        "error": {
            "code": "not_synced",
            "message": "astral-sh/uv has no data for this period.",
            "details": {"repo": "astral-sh/uv"},
        }
    }


async def test_unexpected_error_hides_its_text() -> None:
    reply = await call("GET", "/test/crash")
    assert reply.status_code == 500
    assert reply.json()["error"]["code"] == "internal_error"
    assert TOKEN not in reply.text


def test_no_function_in_the_app_module_is_over_60_lines() -> None:
    tree = ast.parse(Path(app_module.__file__).read_text())
    sizes = {node.name: node.end_lineno - node.lineno + 1 for node in ast.walk(tree)
             if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.end_lineno}  # fmt: skip
    assert {name: size for name, size in sizes.items() if size > 60} == {}
