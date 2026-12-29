"""Archived static Roshambo demo web app.

The CockroachDB x AWS Hackathon has ended, so the public demo surface no longer
connects to CockroachDB, AWS Bedrock, S3, or any agent runtime. It serves the
archived dashboard (``/``) and static map view (``/live``) backed exclusively by
fixed local example data in the browser, and returns HTTP 410 Gone for all
former live data and mutation routes.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

STATIC_DIR = Path(__file__).parent / "static"
ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"

CSP_POLICY = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'none'; "
    "font-src 'self'; "
    "form-action 'none'; "
    "base-uri 'none'; "
    "object-src 'none'; "
    "frame-ancestors 'none'"
)

RETIRED_PAYLOAD: dict[str, Any] = {
    "mode": "archived-static-demo",
    "agent_execution": False,
    "live_cluster": False,
    "detail": (
        "Live demo APIs and CockroachDB/AWS connections are retired. "
        "The archive displays static local examples only."
    ),
    "archive": "/",
}

HEALTH_PAYLOAD: dict[str, Any] = {
    "status": "ok",
    "mode": "archived-static-demo",
    "agent_execution": False,
    "live_cluster": False,
    "detail": (
        "Archived hackathon demo — static local examples only, "
        "no CockroachDB or AWS execution."
    ),
}

_RETIRED_EXACT_PATHS = {"/api", "/ws", "/openapi.json", "/docs", "/redoc"}
_ALLOWED_READ_METHODS = {"GET", "HEAD"}


def _security_headers(status_code: int) -> dict[str, str]:
    return {
        "Content-Security-Policy": CSP_POLICY,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Cache-Control": "public, max-age=300" if status_code == 200 else "no-store",
    }


def _apply_security_headers(response: Response) -> Response:
    for key, value in _security_headers(response.status_code).items():
        response.headers.setdefault(key, value)
    return response


def _is_retired_api_path(path: str) -> bool:
    lowered = path.lower().rstrip("/") or "/"
    if lowered == "/api/health":
        return False
    if lowered in _RETIRED_EXACT_PATHS:
        return True
    return lowered.startswith(("/api/", "/ws/", "/docs/", "/redoc/"))


app = FastAPI(
    title="Roshambo demo (archived)",
    root_path=os.environ.get("ROSHAMBO_DEMO_ROOT_PATH", ""),
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.middleware("http")
async def archive_guard_middleware(request: Request, call_next: Any) -> Response:
    # Enforce read-only archive boundaries before routing so mutating methods and
    # case-variant API/WS paths (e.g. /API/recall) never fall through.
    if request.method.upper() not in _ALLOWED_READ_METHODS:
        return _apply_security_headers(JSONResponse(status_code=410, content=RETIRED_PAYLOAD))
    if _is_retired_api_path(request.url.path):
        return _apply_security_headers(JSONResponse(status_code=410, content=RETIRED_PAYLOAD))
    response = await call_next(request)
    return _apply_security_headers(response)


@app.api_route("/api/health", methods=["GET", "HEAD"])
def api_health() -> dict[str, Any]:
    return HEALTH_PAYLOAD


if STATIC_DIR.is_dir():

    @app.api_route("/", methods=["GET", "HEAD"])
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.api_route("/live", methods=["GET", "HEAD"])
    def live_map() -> FileResponse:
        return FileResponse(STATIC_DIR / "live.html")

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

if ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")
