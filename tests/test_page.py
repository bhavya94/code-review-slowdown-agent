"""The pages: / and /how, each served with its own content security policy, and built so that no API text is parsed as
markup."""

import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path

import httpx

from review_health.api.app import LONG_CACHE, create_app, static_version
from review_health.config import Settings

PAGE = Path(__file__).resolve().parents[1] / "src" / "review_health" / "api" / "page"
STATIC = sorted(path for path in (PAGE / "static").rglob("*") if path.is_file())
TYPES = {".js": {"text/javascript", "application/javascript"}, ".css": {"text/css"}, ".svg": {"image/svg+xml"},
         ".woff2": {"font/woff2"}, ".txt": {"text/plain"}}  # fmt: skip
CODE = {".html", ".js", ".css", ".svg"}  # what a browser reads for the page; a licence text is not one of them
UNSAFE = re.compile(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write")
# A script sets a style through the CSSOM's setProperty only, never as a style attribute, which the policy blocks.
STYLE_ATTRIBUTE = re.compile(r"""setAttribute\(\s*["']style|\.style\s*=[^=]|cssText|\bstyle:""")
URL = re.compile(r"\bhttps?://[^\s\"'`)<>]*")
VERSION = static_version(PAGE / "static")
HTML = [PAGE / "index.html", PAGE / "how.html"]
ALLOWED = {"http://www.w3.org/2000/svg"}  # the SVG namespace name: no request goes to it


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
        how = await client.get("/how")
    policy = "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    for reply in (page, how):
        assert (reply.status_code, mime(reply), reply.headers["content-security-policy"]) == (200, "text/html", policy)
        assert reply.headers["cache-control"] == "no-cache"
    assert f'<script type="module" src="/static/{VERSION}/js/main.js"></script>' in page.text
    assert f'<script type="module" src="/static/{VERSION}/js/how.js"></script>' in how.text
    assert (docs.status_code, health.json()) == (200, {"status": "ok"})
    assert "content-security-policy" not in docs.headers


async def test_each_static_file_is_served_with_its_content_type(tmp_path: Path) -> None:
    async with service(tmp_path / "empty.db") as client:
        replies = {path: await client.get(f"/static/{VERSION}/{path.relative_to(PAGE / 'static').as_posix()}")
                   for path in STATIC}  # fmt: skip
        missing = await client.get(f"/static/{VERSION}/js/no-such-module.js")
    assert {path.suffix for path in STATIC} == set(TYPES) and missing.status_code == 404
    assert [path.name for path, reply in replies.items() if reply.status_code != 200] == []
    assert [path.name for path, reply in replies.items() if mime(reply) not in TYPES[path.suffix]] == []
    assert all(reply.content == path.read_bytes() for path, reply in replies.items())


def test_no_script_parses_text_as_markup() -> None:
    scripts = {path.name: path.read_text() for path in STATIC if path.suffix == ".js"}
    assert "main.js" in scripts
    assert {name: UNSAFE.findall(text) for name, text in scripts.items() if UNSAFE.search(text)} == {}
    assert {name: STYLE_ATTRIBUTE.findall(text) for name, text in scripts.items() if STYLE_ATTRIBUTE.search(text)} == {}


def test_the_page_loads_nothing_from_another_origin_and_runs_no_inline_code() -> None:
    files = {path: path.read_text() for path in [*HTML, *STATIC] if path.suffix in CODE}
    assert {path.name: found for path, text in files.items() if (found := set(URL.findall(text)) - ALLOWED)} == {}
    for html in (files[path] for path in HTML):
        # Nothing is loaded from elsewhere, nor from a protocol-relative //host.
        assert re.findall(r'<(?!a\s)[^>]*\b(?:src|href)="(?!/static/)[^"]*"', html) == []
        assert set(re.findall(r'<a\s[^>]*\bhref="([^"]*)"', html)) == {"/", "/how"}  # links to this service's pages
        assert re.findall(r"<script(?![^>]*\bsrc=)|<style|\sstyle=|\son[a-z]+=", html) == []
        assert re.findall(r"url\((?!#)", html) == []  # an SVG part may name another part of the page, and nothing else
    assert [path.name for path, text in files.items() if "@import" in text] == []
    # In a style sheet, the one url() kind is a font file beside it, so it comes from the same versioned path.
    sheets = {path: text for path, text in files.items() if path.suffix == ".css"}
    found = {(path, link) for path, text in sheets.items() for link in re.findall(r"url\(([^)]*)\)", text)}
    assert found and all(re.fullmatch(r"[a-z0-9-]+\.woff2", link) and (path.parent / link).is_file()
                         for path, link in found)  # fmt: skip


def test_each_part_of_the_diagram_has_its_text_in_depth_as_a_template() -> None:
    html = (PAGE / "how.html").read_text()
    parts = re.findall(r'class="hit" data-k="([a-z]+)"', html)
    assert len(parts) == 17 and sorted(parts) == sorted(re.findall(r'<template id="deep-([a-z]+)">', html))


def test_each_font_is_declared_and_has_its_licence_beside_it() -> None:
    fonts = PAGE / "static" / "fonts"
    declared = set(re.findall(r"url\(([^)]*)\)", (fonts / "fonts.css").read_text()))
    assert declared == {path.name for path in fonts.glob("*.woff2")} and len(declared) == 4
    families = {re.sub(r"(-[0-9]{3})?-latin\.woff2$", "", name) for name in declared}
    assert {path.name for path in fonts.glob("*.txt")} == {f"{family}-OFL.txt" for family in families}
    assert all("SIL Open Font License, Version 1.1" in (fonts / f"{family}-OFL.txt").read_text() for family in families)


async def test_each_static_link_names_the_version_and_only_the_page_is_checked_again(tmp_path: Path) -> None:
    async with service(tmp_path / "empty.db") as client:
        page, how = await client.get("/"), await client.get("/how")
        script = await client.get(f"/static/{VERSION}/js/main.js")
        again = await client.get(f"/static/{VERSION}/js/main.js", headers={"If-None-Match": script.headers["etag"]})
        old_version = await client.get("/static/0123456789ab/js/main.js")
        no_version = await client.get("/static/js/main.js")
    links = [re.findall(r'(?:src|href)="(/static/[^"]*)"', reply.text) for reply in (page, how)]
    assert [len(found) for found in links] == [4, 5]
    assert all(link.startswith(f"/static/{VERSION}/") for found in links for link in found)
    assert page.headers["cache-control"] == "no-cache"
    assert (script.headers["cache-control"], again.status_code, again.headers["cache-control"]) == (
        LONG_CACHE, 304, LONG_CACHE)  # fmt: skip
    assert (old_version.status_code, no_version.status_code) == (404, 404)


def test_the_version_changes_with_any_byte_of_any_static_file(tmp_path: Path) -> None:
    (tmp_path / "js").mkdir()
    (tmp_path / "js" / "main.js").write_text("export const step = 1;\n")
    (tmp_path / "page.css").write_text("body { margin: 0; }\n")
    first = static_version(tmp_path)
    assert static_version(tmp_path) == first  # the same files give the same version
    (tmp_path / "js" / "main.js").write_text("export const step = 2;\n")
    second = static_version(tmp_path)
    (tmp_path / "js" / "extra.js").write_text("")
    assert len({first, second, static_version(tmp_path)}) == 3 and len(first) == 12
