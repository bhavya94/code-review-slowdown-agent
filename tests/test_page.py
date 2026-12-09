"""The page: served at / with its own content security policy, and built so that no API text is parsed as markup."""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx

from review_health.api.app import create_app
from review_health.config import Settings

PAGE = Path(__file__).resolve().parents[1] / "src" / "review_health" / "api" / "page"
STATIC = sorted(path for path in (PAGE / "static").rglob("*") if path.is_file())
TYPES = {".js": {"text/javascript", "application/javascript"}, ".css": {"text/css"}, ".svg": {"image/svg+xml"}}
UNSAFE = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write")
URL = re.compile(r"\bhttps?://[^\s\"'`)<>]*")
ALLOWED = {
    "https://github.com/",  # the template of a link to a pull request: the page builds the rest from a checked name
    "http://www.w3.org/2000/svg",  # the SVG namespace name: no request goes to it
}


@asynccontextmanager
async def service(database: Path) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(replace(Settings.load({}), database_path=database))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://service") as client:
            yield client


def mime(reply: httpx.Response) -> str:
    return reply.headers["content-type"].split(";")[0]


async def test_the_page_comes_with_its_policy_and_the_docs_stay_as_they_were(tmp_path: Path) -> None:
    async with service(tmp_path / "empty.db") as client:
        page, docs, health = await client.get("/"), await client.get("/docs"), await client.get("/healthz")
    assert (page.status_code, mime(page)) == (200, "text/html")
    policy = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    assert page.headers["content-security-policy"] == policy
    assert '<script type="module" src="/static/js/main.js"></script>' in page.text
    assert (docs.status_code, health.json()) == (200, {"status": "ok"})
    assert "content-security-policy" not in docs.headers


async def test_each_static_file_is_served_with_its_content_type(tmp_path: Path) -> None:
    async with service(tmp_path / "empty.db") as client:
        replies = {path: await client.get(f"/static/{path.relative_to(PAGE / 'static').as_posix()}") for path in STATIC}
        missing = await client.get("/static/js/no-such-module.js")
    assert {path.suffix for path in STATIC} == set(TYPES) and missing.status_code == 404
    assert [path.name for path, reply in replies.items() if reply.status_code != 200] == []
    assert [path.name for path, reply in replies.items() if mime(reply) not in TYPES[path.suffix]] == []
    assert all(reply.content == path.read_bytes() for path, reply in replies.items())


def test_no_script_parses_text_as_markup() -> None:
    scripts = {path.name: path.read_text() for path in STATIC if path.suffix == ".js"}
    assert "main.js" in scripts
    assert {name: UNSAFE.findall(text) for name, text in scripts.items() if UNSAFE.search(text)} == {}


def test_the_page_loads_nothing_from_another_origin_and_runs_no_inline_code() -> None:
    html = (PAGE / "index.html").read_text()
    files = {path.name: path.read_text() for path in [PAGE / "index.html", *STATIC]}
    assert {name: found for name, text in files.items() if (found := set(URL.findall(text)) - ALLOWED)} == {}
    assert re.findall(r'(?:src|href)="(?!/static/)[^"]*"', html) == []  # nor a protocol-relative //host
    assert re.findall(r"<script(?![^>]*\bsrc=)|<style|\sstyle=|\son[a-z]+=", html) == []
    assert [name for name, text in files.items() if "@import" in text or "url(" in text] == []
