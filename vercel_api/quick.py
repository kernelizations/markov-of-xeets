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
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api
import server


def _reply(body: dict, status: int = 200) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }


def handler(request):
    try:
        data = json.loads(getattr(request, "body", "") or "{}")
    except (ValueError, TypeError):
        return _reply({"error": "invalid JSON body"}, 400)

    handle = str(data.get("handle", "")).lstrip("@")
    if not re.fullmatch(r"\w{1,15}", handle):
        return _reply({"error": "enter a valid X handle"}, 400)

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        return _reply({"error": "APIFY_TOKEN is not set for this deployment"}, 400)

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
            return _reply({"error": "no posts with text were returned for this account"}, 422)

        job = server.Job(handle)
        job.corpus = corpus
        tweets = server.generate(job, n, temperature)
        warning = None
        if len(rows) < server.FETCH_COUNT:
            warning = (
                f"Apify returned only {len(rows)} of {server.FETCH_COUNT} requested posts. "
                "The actor may have found fewer, or hit a plan limit."
            )
        return _reply({
            "tweets": tweets,
            "fetched": len(rows),
            "used": len(corpus.tweets),
            "avatar": corpus.avatar,
            "name": corpus.name,
            "verified": corpus.verified,
            "warning": warning,
        })
    except (ValueError, OSError) as exc:
        return _reply({"error": str(exc)}, 502)
