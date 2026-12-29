"""Contract tests for the archived static demo views and asset isolation."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="demo app dependencies not installed")
pytest.importorskip("mangum", reason="mangum is only needed for the Lambda entry point")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from demo.lambda_entry import handler  # noqa: E402
from tests.test_demo_lambda_entry import _decode, function_url_event  # noqa: E402

STATIC_DIR = REPO_ROOT / "demo" / "static"


def test_live_page_is_served_as_static_archive() -> None:
    resp = handler(function_url_event("/live"), None)

    assert resp["statusCode"] == 200
    assert "text/html" in resp["headers"].get("content-type", "")
    csp = resp["headers"].get("content-security-policy", "")
    assert "connect-src 'none'" in csp
    assert "form-action 'none'" in csp
    html = _decode(resp)
    assert "live map (archived)" in html
    assert "ausschließlich" in html
    assert "static/live.js" in html
    assert "static/live.css" in html


def test_index_links_to_the_archived_live_map() -> None:
    resp = handler(function_url_event("/"), None)
    html = _decode(resp)
    assert 'href="live"' in html


def test_static_live_assets_are_served() -> None:
    for path, content_type in (
        ("/static/app.js", "javascript"),
        ("/static/live.js", "javascript"),
        ("/static/live.css", "text/css"),
    ):
        resp = handler(function_url_event(path), None)
        assert resp["statusCode"] == 200
        assert content_type in resp["headers"].get("content-type", "")


def test_frontend_contains_no_network_calls_or_inline_code() -> None:
    for name in ("app.js", "live.js", "index.html", "live.html"):
        text = (STATIC_DIR / name).read_text(encoding="utf-8")
        for forbidden in (
            "fetch(",
            "XMLHttpRequest",
            "WebSocket",
            "EventSource",
            "sendBeacon",
            "/api/",
        ):
            assert forbidden not in text, f"{name} unexpectedly references {forbidden!r}"

    for html_name in ("index.html", "live.html"):
        html = (STATIC_DIR / html_name).read_text(encoding="utf-8")
        assert "<style" not in html.lower()
        assert "style=" not in html.lower()


def test_demo_web_app_is_isolated_from_database_and_aws_modules() -> None:
    app_source = (REPO_ROOT / "demo" / "app.py").read_text(encoding="utf-8")
    assert "ROSHAMBO_DSN" not in app_source
    tree = ast.parse(app_source)
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.add(node.module.split(".")[0])
            if node.module.startswith("demo."):
                imported_roots.add(node.module)
    for forbidden in ("roshambo", "psycopg", "boto3", "demo.queries"):
        assert forbidden not in imported_roots
