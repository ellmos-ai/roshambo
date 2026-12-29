"""The archived demo app answering AWS Lambda Function URL events (demo/lambda_entry.py).

Verifies that the archived static demo handles Function-URL-shaped requests through
Mangum without touching CockroachDB or AWS:

* `/api/health` explicitly reports ``mode="archived-static-demo"`` and
  ``agent_execution=False``.
* All retired API/WebSocket routes and all mutating HTTP methods return HTTP 410 Gone
  with ``agent_execution=False``.
* `/` and `/live` serve static HTML with strict CSP headers (``connect-src 'none'``,
  ``form-action 'none'``), binary assets survive base64 round-trips, and unknown assets
  return 404.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("fastapi", reason="demo app dependencies not installed")
pytest.importorskip("mangum", reason="mangum is only needed for the Lambda entry point")

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from demo.lambda_entry import handler  # noqa: E402


def function_url_event(path: str, query: str = "", method: str = "GET") -> dict:
    """An HTTP request as AWS delivers it to a Lambda Function URL (payload format 2.0)."""
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": query,
        "headers": {"host": "example.lambda-url.eu-central-1.on.aws", "accept": "*/*"},
        "requestContext": {
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "203.0.113.7",
                "userAgent": "pytest",
            },
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }


def _decode(response: dict) -> str:
    body = response["body"]
    return base64.b64decode(body).decode("utf-8") if response["isBase64Encoded"] else body


def test_health_route_reports_archived_static_demo() -> None:
    response = handler(function_url_event("/api/health"), None)

    assert response["statusCode"] == 200
    body = json.loads(response["body"])
    assert body["mode"] == "archived-static-demo"
    assert body["agent_execution"] is False
    assert body["live_cluster"] is False


@pytest.mark.parametrize(
    ("path", "query"),
    [
        ("/api/status", ""),
        ("/api/claims", ""),
        ("/api/denials", ""),
        ("/api/recall", "query=billing+schema+migration&limit=3"),
        ("/api/live", "events=10"),
        ("/API/recall", "query=case-insensitive"),
        ("/api", ""),
        ("/ws", ""),
        ("/ws/chat", ""),
        ("/openapi.json", ""),
        ("/docs", ""),
        ("/redoc", ""),
    ],
)
def test_retired_api_and_docs_routes_return_410(path: str, query: str) -> None:
    response = handler(function_url_event(path, query), None)

    assert response["statusCode"] == 410
    body = json.loads(response["body"])
    assert body["mode"] == "archived-static-demo"
    assert body["agent_execution"] is False
    assert body["live_cluster"] is False


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
@pytest.mark.parametrize("path", ["/", "/live", "/api/health", "/api/recall", "/api/live"])
def test_mutating_methods_cannot_execute(method: str, path: str) -> None:
    response = handler(function_url_event(path, method=method), None)

    assert response["statusCode"] == 410
    body = json.loads(response["body"])
    assert body["agent_execution"] is False


def test_index_route_returns_archived_html_with_strict_csp() -> None:
    response = handler(function_url_event("/"), None)

    assert response["statusCode"] == 200
    assert "text/html" in response["headers"]["content-type"]
    csp = response["headers"]["content-security-policy"]
    assert "connect-src 'none'" in csp
    assert "form-action 'none'" in csp
    assert "unsafe-inline" not in csp
    html = _decode(response)
    assert "Archived demo" in html
    assert "ausschließlich" in html
    assert "Abläufe" in html


def test_binary_asset_survives_the_round_trip() -> None:
    on_disk = (REPO_ROOT / "assets" / "roshambo-favicon.png").read_bytes()

    response = handler(function_url_event("/assets/roshambo-favicon.png"), None)

    assert response["statusCode"] == 200
    assert response["isBase64Encoded"] is True
    assert base64.b64decode(response["body"]) == on_disk


def test_unknown_path_is_a_404_not_a_crash() -> None:
    response = handler(function_url_event("/does-not-exist"), None)

    assert response["statusCode"] == 404


def test_deploy_script_is_dsn_free_and_refreshes_the_description(tmp_path, monkeypatch) -> None:
    """No AWS call: boto3 is replaced by a mock."""
    from unittest.mock import MagicMock

    sys.path.insert(0, str(REPO_ROOT / "infra"))
    import deploy_demo_lambda as deploy

    options = deploy.build_parser().format_help()
    assert "cert" not in options
    assert deploy._demo_environment() == {"ROSHAMBO_ARCHIVE_MODE": "1"}

    boto3 = MagicMock()
    lam = boto3.client.return_value
    lam.exceptions.ResourceConflictException = type("Conflict", (Exception,), {})
    lam.exceptions.InvalidParameterValueException = type("Invalid", (Exception,), {})
    lam.create_function.side_effect = lam.exceptions.ResourceConflictException()
    lam.get_function_configuration.return_value = {"LastUpdateStatus": "Successful"}
    monkeypatch.setattr(deploy, "_import_boto3", lambda: boto3)
    zip_path = tmp_path / "demo.zip"
    zip_path.write_bytes(b"zip")

    assert deploy.main(["deploy", "--zip", str(zip_path), "--role-arn", "arn:test"]) == 0
    updated = lam.update_function_configuration.call_args.kwargs
    assert updated["Description"] == deploy.FUNCTION_DESCRIPTION
    assert updated["Environment"] == {"Variables": {"ROSHAMBO_ARCHIVE_MODE": "1"}}
