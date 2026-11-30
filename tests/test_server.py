"""Batch-level behaviour: repeats are a bug the feed can see, so guard them."""

from __future__ import annotations

from pathlib import Path

import api
import server

FIXTURE = Path(__file__).parent / "fixtures" / "sample_tweets.txt"
CORPUS = [line.strip() for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


def make_job(texts: list[str]) -> server.Job:
    job = server.Job("test")
    job.corpus = api.Corpus(list(texts), len(texts), 0, None, None, False)
    return job


def test_run_job_reports_real_count_and_falls_back_to_raw_posts(monkeypatch):
    rows = [api.RawTweet(api.EPOCH, text) for text in ("@bob @carl", "https://t.co/x", "🔥")]
    monkeypatch.setattr(server, "LOCAL_FILES", [])
    monkeypatch.setattr(server, "fetch_apify", lambda job: rows)
    job = server.Job("test")
    server.run_job(job)
    assert job.status == "done"
    assert job.fetched == job.total == len(rows)
    assert "3 of 300" in job.warning
    assert job.corpus.tweets == ["@bob @carl", "https://t.co/x", "🔥"]


def test_tiny_corpus_keeps_every_language(monkeypatch):
    rows = [
        api.RawTweet(api.EPOCH, "this is an english post", "en"),
        api.RawTweet(api.EPOCH, "ceci est un message francais", "fr"),
    ]
    monkeypatch.setattr(server, "LOCAL_FILES", [])
    monkeypatch.setattr(server, "fetch_apify", lambda job: rows)
    job = server.Job("test")
    server.run_job(job)
    assert len(job.corpus.tweets) == 2


def test_run_job_survives_an_unfamiliar_dataset_shape(monkeypatch):
    items = [
        {"tweet": {"full_text": "@bob @carl"}},
        {"content": "hello"},
        {"tweet": {"text": "https://t.co/x"}},
    ]

    def fake_fetch(job):
        job.raw_items = items
        return []  # nothing matched _from_item's expected keys

    monkeypatch.setattr(server, "LOCAL_FILES", [])
    monkeypatch.setattr(server, "fetch_apify", fake_fetch)
    job = server.Job("test")
    server.run_job(job)
    assert job.status == "done"
    assert job.fetched == len(items)
    assert job.corpus.tweets == ["@bob @carl", "hello", "https://t.co/x"]


def test_generate_never_repeats_a_tweet_across_batches():
    job = make_job(CORPUS)
    first = server.generate(job, 10, 0.85)
    second = server.generate(job, 10, 0.85)
    assert first and second
    assert set(first).isdisjoint(second)


def test_generate_avoids_tweets_that_read_the_same():
    job = make_job(CORPUS[:5])
    batch = server.generate(job, 10, 0.85)
    assert batch
    sets = [server._word_set(text) for text in batch]
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            assert server._similar(sets[i], sets[j]) < server.NEAR_DUPLICATE


def test_generate_avoids_cards_with_the_same_opening():
    job = make_job(CORPUS)
    batch = server.generate(job, 20, 0.85)
    openings = [server._opening(text) for text in batch]
    assert len(openings) == len(set(openings))


def test_reset_lets_a_replaced_feed_generate_again():
    job = make_job(CORPUS[:5])
    assert server.generate(job, 5, 0.85)
    assert server.generate(job, 5, 0.85, reset=True)


def test_generate_leaves_history_untouched_when_it_has_nothing():
    job = make_job(CORPUS[:1])
    before = set(job.seen)
    assert server.generate(job, 5, 0.85) == []
    assert job.seen == before
