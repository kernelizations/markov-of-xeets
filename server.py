#!/usr/bin/env python3
"""Serve the web UI and expose api.py / generator.py as a small JSON API.

    APIFY_TOKEN=... python server.py    # default: kaitoeasyapi pay-per-result scraper
    APIFY_ACTOR=owner/name python server.py
    python server.py tweets.js          # local test mode: ignores the handle, no Apify

Endpoints
    POST /api/fetch     {handle}                    -> {job}
    GET  /api/status?job=ID                         -> {status, fetched, total, used, error}
    POST /api/stop      {job}                       stop fetching, keep what was collected
    POST /api/generate  {job, n, temp}              -> {tweets}   (temp = creativity)
"""

from __future__ import annotations

import json
import os
import random
import re
import sys
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from dotenv import load_dotenv
import api
from generator import MarkovModel, select_diverse
from markovify_source import MarkovifySource
from phrases import ClauseModel

load_dotenv()  # load APIFY_TOKEN and APIFY_ACTOR from .env if present

STATIC = Path(__file__).parent / "web"
FETCH_COUNT = 300  # tweets requested from Apify
USE_COUNT = 300  # all of them are used — no silent 500 → 300 drop
FINAL_STATES = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}
MAX_JOBS = 20
DEFAULT_TEMP = 0.85
MAX_BATCH = 20
NEAR_DUPLICATE = 0.75  # word-set overlap that makes two tweets read the same
SAME_OPENING = 5  # shared first words that make two cards look like a copy

LOCAL_FILES: list[Path] = []
JOBS: dict[str, "Job"] = {}


class Job:
    def __init__(self, handle: str):
        self.id = uuid.uuid4().hex[:12]
        self.handle = handle
        self.status = "running"  # running | done | error
        self.fetched = 0
        self.total = FETCH_COUNT
        self.error: str | None = None
        self.warning: str | None = None
        self.corpus: api.Corpus | None = None
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.gen_lock = threading.Lock()
        self.seen: set[str] = set()
        self.models: dict[str, object] = {}
        self.raw_items: list = []  # unparsed dataset items, for the last resort

    def public(self) -> dict:
        return {
            "status": self.status,
            "fetched": self.fetched,
            "total": self.total,
            "used": len(self.corpus.tweets) if self.corpus else 0,
            "avatar": self.corpus.avatar if self.corpus else None,
            "name": self.corpus.name if self.corpus else None,
            "verified": self.corpus.verified if self.corpus else False,
            "error": self.error,
            "warning": self.warning,
        }


def fetch_apify(job: Job) -> list[api.RawTweet]:
    """Start an actor run, follow its progress, then download the dataset."""
    token = os.environ.get("APIFY_TOKEN")
    actor = os.environ.get("APIFY_ACTOR", api.KAITOEASYAPI_ACTOR)
    if not token:
        raise ValueError("set APIFY_TOKEN (or start the server with a tweets file)")
    body = api.apify_body(actor, job.handle, job.total, os.environ.get("APIFY_LANG", "en"))
    call = api._apify_call  # reuse the error handling of api.py
    run = call("POST", f"/acts/{actor.replace('/', '~')}/runs", token, body=body)["data"]
    run_id, dataset_id, aborted = run["id"], run["defaultDatasetId"], False
    while True:
        if job.stop.is_set() and not aborted:
            call("POST", f"/actor-runs/{run_id}/abort", token)
            aborted = True
        status = call("GET", f"/actor-runs/{run_id}", token)["data"]["status"]
        items = call("GET", f"/datasets/{dataset_id}", token)["data"].get("itemCount", 0)
        job.fetched = min(items, job.total)
        if status in FINAL_STATES:
            break
        time.sleep(2)
    if status in ("FAILED", "TIMED-OUT"):
        raise ValueError(f"the Apify run {status.lower()}")
    job.raw_items = api.apify_dataset_items(run_id, token)
    return api._from_items(job.raw_items)


def run_job(job: Job) -> None:
    try:
        if LOCAL_FILES:
            rows = api.load_files(LOCAL_FILES)
            job.fetched = job.total = len(rows)
        else:
            rows = fetch_apify(job)
        if not LOCAL_FILES and len(rows) < job.total:
            job.warning = (
                f"Apify returned only {len(rows)} of {job.total} requested posts. "
                "The actor may have found fewer, or hit a plan limit — "
                "you can also load a tweets.js / tweets.json / tweets.txt file locally."
            )
        # The progress poll can finish before the dataset has a count; report
        # what was actually downloaded, not the last emitted progress value.
        job.fetched = job.total = len(rows) or len(job.raw_items)
        # The actor already returns what it found; do not drop languages too.
        corpus = api.prepare_tweets(rows, USE_COUNT, lang="any")
        if not corpus.tweets:  # a feed of links/mentions/one-word posts
            fallback = api.unfiltered(rows, USE_COUNT)
            if not fallback.tweets and job.raw_items:
                fallback = api.unfiltered_items(job.raw_items, USE_COUNT)
            if fallback.tweets:
                corpus = fallback
        if not corpus.tweets:
            raise ValueError("no posts with text were returned for this account — try another handle")
        job.corpus = corpus
        job.status = "done"
    except (OSError, ValueError) as exc:
        job.error, job.status = str(exc), "error"


def start_job(data: dict) -> str:
    handle = str(data.get("handle", "")).lstrip("@")
    if not re.fullmatch(r"\w{1,15}", handle):
        raise ValueError("enter a valid X handle (letters, digits and _, up to 15 characters)")
    job = Job(handle)
    JOBS[job.id] = job
    while len(JOBS) > MAX_JOBS:
        JOBS.pop(next(iter(JOBS)))
    threading.Thread(target=run_job, args=(job,), daemon=True).start()
    return job.id


def _models(job: Job) -> tuple[ClauseModel, MarkovModel]:
    with job.lock:
        if "hybrid" not in job.models:
            job.models["hybrid"] = ClauseModel(job.corpus.tweets, order=2)
            job.models["word"] = MarkovModel(job.corpus.tweets, order=3)
            # A small or repetitive corpus only yields copies from markovify.
            if len(set(t.lower() for t in job.corpus.tweets)) >= 20:
                try:
                    job.models["markov"] = MarkovifySource(job.corpus.tweets)
                except RuntimeError:
                    pass  # optional dependency is not installed
        return job.models["hybrid"], job.models["word"]


def _word_set(text: str) -> set[str]:
    """Content words of a tweet, lowercased, used to spot near-duplicates."""
    return {token.lower() for token in re.findall(r"[A-Za-z0-9']+", text)}


def _similar(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def _opening(text: str) -> tuple[str, ...]:
    """The first few words, where a repeated sentence is most obvious."""
    return tuple(re.findall(r"[A-Za-z0-9']+", text.lower())[:SAME_OPENING])


def generate(job: Job, n: int, temperature: float, reset: bool = False) -> list[str]:
    """One diverse batch. Hybrid first; word-level fills any shortfall.

    Small corpora can fail the quality floor on the first pass, so the floor is
    relaxed a little at a time. Tweets already shown for this job are excluded,
    so "generate more" never appends the same line twice. A batch can come back
    short when the corpus has nothing new left — that is a real answer, not an
    error. `reset` clears the history when the feed itself is being replaced.
    """
    with job.gen_lock:
        if reset:
            job.seen.clear()
        hybrid, word = _models(job)
        markov = job.models.get("markov")
        exclude = set(job.seen)
        shown = [_word_set(text) for text in exclude]
        openings = {_opening(text) for text in exclude}
        tweets: list[str] = []

        def add(candidate) -> None:
            if candidate.text in exclude or candidate.text in tweets:
                return
            opening = _opening(candidate.text)
            if opening in openings:
                return  # same sentence opener as a tweet already on screen
            words = _word_set(candidate.text)
            if any(_similar(words, other) >= NEAR_DUPLICATE for other in shown):
                return  # reads the same as a tweet already on screen
            tweets.append(candidate.text)
            shown.append(words)
            openings.add(opening)

        # Build each pool once. The relaxation loop only changes the word floor,
        # so resampling everything six times only adds latency.
        rng = random.Random()
        hybrid_pool = hybrid.pool(rng, attempts=400, temperature=temperature)
        word_pool = word.pool(rng, attempts=500, temperature=temperature)
        markov_pool: list = []
        if markov is not None:
            for _ in range(150):
                candidate = markov.sample(rng, temperature, 4)
                if candidate is not None:
                    markov_pool.append(candidate)

        for min_words in (8, 7, 6, 4, 3, 2):
            for candidate in select_diverse(
                {text: c for text, c in hybrid_pool.items() if c.n_words >= min_words},
                n - len(tweets),
            ):
                add(candidate)
            if len(tweets) >= n:
                break
            for candidate in select_diverse(
                {text: c for text, c in word_pool.items() if c.n_words >= min_words},
                n - len(tweets),
            ):
                add(candidate)
            if len(tweets) >= n:
                break
            if markov_pool:
                for candidate in markov_pool:
                    if candidate.n_words >= min_words:
                        add(candidate)
                    if len(tweets) >= n:
                        break
            if len(tweets) >= n:
                break

        job.seen.update(tweets)
        return tweets[:n]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(STATIC), **kwargs)

    def reply(self, data: dict, code: int = 200) -> None:
        payload = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path != "/api/status":
            return super().do_GET()
        job = JOBS.get(parse_qs(url.query).get("job", [""])[0])
        self.reply(job.public() if job else {"error": "unknown job"}, 200 if job else 404)

    def do_POST(self) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            data = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/api/fetch":
                return self.reply({"job": start_job(data)})
            job = JOBS.get(data.get("job"))
            if job is None:
                return self.reply({"error": "unknown job"}, 404)
            if self.path == "/api/stop":
                job.stop.set()
                return self.reply({})
            if self.path == "/api/generate":
                if job.status != "done":
                    return self.reply({"error": "tweets are not ready yet"}, 409)
                n = max(1, min(MAX_BATCH, int(data.get("n", 5))))
                temperature = max(0.5, min(1.3, float(data.get("temp", DEFAULT_TEMP))))
                tweets = generate(job, n, temperature, reset=bool(data.get("reset")))
                if not tweets:
                    return self.reply(
                        {"error": "no new tweets left — this account's posts are too similar. Try a different handle."},
                        422,
                    )
                return self.reply({"tweets": tweets})
            self.reply({"error": "not found"}, 404)
        except (ValueError, TypeError) as exc:  # bad JSON, bad numbers, validation errors
            self.reply({"error": str(exc)}, 400)


def main() -> None:
    LOCAL_FILES.extend(Path(arg) for arg in sys.argv[1:])
    port = int(os.environ.get("PORT", 8000))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    mode = "local file" if LOCAL_FILES else "Apify"
    print(f"serving on http://127.0.0.1:{port} ({mode} mode)", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
