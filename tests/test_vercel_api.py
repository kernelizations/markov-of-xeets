"""The serverless route must work without a long-lived Python server."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("quick", ROOT / "vercel_api" / "quick.py")
quick = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(quick)

FIXTURE = ROOT / "tests" / "fixtures" / "kaitoeasyapi.json"


class Request:
    def __init__(self, **body):
        self.body = json.dumps(body)


def test_quick_returns_a_batch_and_matching_counts(monkeypatch):
    rows = quick.api.load_files([FIXTURE])
    monkeypatch.setenv("APIFY_TOKEN", "test-token")
    monkeypatch.setattr(quick.api, "run_apify_actor", lambda *args: rows)

    response = quick.handler(Request(handle="ancientgoons", n=5, temp=0.85))
    body = json.loads(response["body"])

    assert response["statusCode"] == 200
    assert body["fetched"] == body["used"] == len(rows)
    assert 0 < len(body["tweets"]) <= 5
    assert body["name"] == "c 🇨🇮"


def test_quick_reports_a_missing_token(monkeypatch):
    monkeypatch.delenv("APIFY_TOKEN", raising=False)
    response = quick.handler(Request(handle="ancientgoons"))
    assert response["statusCode"] == 400
    assert "APIFY_TOKEN" in json.loads(response["body"])["error"]
