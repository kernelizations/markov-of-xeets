"""The serverless function must work without a long-lived Python server."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from http.server import BaseHTTPRequestHandler

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("quick", ROOT / "vercel_api" / "quick.py")
quick = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(quick)

FIXTURE = ROOT / "tests" / "fixtures" / "kaitoeasyapi.json"


def test_entrypoint_is_a_request_handler():
    assert issubclass(quick.handler, BaseHTTPRequestHandler)
    assert callable(quick.handler.do_POST)


def test_quick_returns_a_batch_and_matching_counts(monkeypatch):
    rows = quick.api.load_files([FIXTURE])
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(quick.api, "run_apify_actor", lambda *args: rows)

    body, status = quick._run({"handle": "ancientgoons", "n": 5, "temp": 0.85})

    assert status == 200
    assert body["fetched"] == body["used"] == len(rows)
    assert 0 < len(body["tweets"]) <= 5
    assert body["name"] == "c 🇨🇮"


def test_quick_reports_a_missing_token(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    body, status = quick._run({"handle": "ancientgoons"})
    assert status == 400
    assert "APIFY_TOKEN" in body["error"]
