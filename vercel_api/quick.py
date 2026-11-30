"""One-shot Vercel function: fetch a handle and return a generated batch.

The local Python server keeps jobs in memory and polls Apify, which does not
survive a serverless invocation. Here the whole request happens synchronously;
the frontend falls back to the local server when this route is absent.
"""

from __future__ import annotations

import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api
import server


def _run(data: dict) -> tuple[dict, int]:
    handle = str(data.get("handle", "")).lstrip("@")
    if not re.fullmatch(r"\w{1,15}", handle):
        return {"error": "enter a valid X handle"}, 400

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        return {"error": "APIFY_TOKEN is not set for this deployment"}, 400

    actor = os.environ.get("APIFY_ACTOR", api.KAITOEASYAPI_ACTOR)
    n = max(1, min(server.MAX_BATCH, int(data.get("n", 5))))
    temperature = max(0.5, min(1.3, float(data.get("temp", server.DEFAULT_TEMP))))

    try:
        rows = api.run_apify_actor(actor, handle, token, server.FETCH_COUNT)
        corpus = api.prepare_tweets(rows, server.USE_COUNT, lang="any")
        if not corpus.tweets:
            fallback = api.unfiltered(rows, server.USE_COUNT)
            if fallback.tweets:
                corpus = fallback
        if not corpus.tweets:
            return {"error": "no posts with text were returned for this account"}, 422

        job = server.Job(handle)
        job.corpus = corpus
        tweets = server.generate(job, n, temperature)
        warning = None
        if len(rows) < server.FETCH_COUNT:
            warning = (
                f"Apify returned only {len(rows)} of {server.FETCH_COUNT} requested posts. "
                "The actor may have found fewer, or hit a plan limit."
            )
        return {
            "tweets": tweets,
            "fetched": len(rows),
            "used": len(corpus.tweets),
            "avatar": corpus.avatar,
            "name": corpus.name,
            "verified": corpus.verified,
            "warning": warning,
        }, 200
    except (ValueError, OSError) as exc:
        return {"error": str(exc)}, 502


class handler(BaseHTTPRequestHandler):
    """Vercel's Python entrypoint: a handler class, not a plain function."""

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, TypeError):
            data = None
        body, status = ({"error": "invalid JSON body"}, 400) if data is None else _run(data)
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        pass
