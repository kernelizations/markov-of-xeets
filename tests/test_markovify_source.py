"""markovify may suggest sentences, but it must not bypass our quality gates."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

pytest.importorskip("markovify")

from generator import tokenize  # noqa: E402
from markovify_source import MarkovifySource, state_for  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "sample_tweets.txt"
CORPUS = [line.strip() for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_colder_creativity_uses_a_longer_context():
    assert state_for(0.6) > state_for(1.2)


def test_suggestions_pass_verbatim_and_word_floor():
    source = MarkovifySource(CORPUS)
    accepted = 0
    for _ in range(100):
        candidate = source.sample(random.Random(7), 0.85, 4)
        if candidate is None:
            continue
        accepted += 1
        assert not source._filter.is_copy(tokenize(candidate.text))
        assert candidate.n_words >= 4
        assert candidate.text[:1] == candidate.text[:1].upper()
        assert candidate.text[-1] in ".!?…"
    assert accepted > 0


def test_generate_works_with_markovify_enabled():
    import api
    import server

    job = server.Job("test")
    job.corpus = api.Corpus(CORPUS, None, 0, None, None, False)
    assert server.generate(job, 5, 0.85)
    assert "markov" in job.models
