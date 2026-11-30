"""Behaviour of the hybrid: clause seams, word-level generation inside a clause."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from generator import tokenize
from phrases import ClauseModel, split_clauses

FIXTURE = Path(__file__).parent / "fixtures" / "sample_tweets.txt"
CORPUS = [line.strip() for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]

TERMINALS = ".!?"


def test_split_clauses_keeps_terminators():
    tokens = tokenize("we shipped, then we learned. nobody cared!")
    assert split_clauses(tokens) == [
        (["we", "shipped"], ","),
        (["then", "we", "learned"], "."),
        (["nobody", "cared"], "!"),
    ]


def test_split_clauses_defaults_to_full_stop():
    assert split_clauses(["a", "b"]) == [(["a", "b"], ".")]


def test_split_clauses_ignores_punctuation_only_fragments():
    assert split_clauses([",", "hi", ","]) == [(["hi"], ",")]


def test_model_rejects_empty_corpus():
    with pytest.raises(ValueError):
        ClauseModel([])


def test_generate_is_deterministic_for_a_seed():
    first = ClauseModel(CORPUS).generate(random.Random(42))
    second = ClauseModel(CORPUS).generate(random.Random(42))
    assert first is not None and second is not None
    assert first.text == second.text


def test_generate_ends_with_terminal_punctuation():
    model = ClauseModel(CORPUS)
    rng = random.Random(11)
    for _ in range(10):
        out = model.generate(rng)
        if out is not None:
            assert out.text[-1] in TERMINALS, out.text


def test_generate_stays_within_char_limit():
    model = ClauseModel(CORPUS, max_chars=120)
    rng = random.Random(13)
    for _ in range(10):
        out = model.generate(rng)
        if out is not None:
            assert len(out.text) <= 120


def test_generate_many_returns_requested_number_distinct():
    model = ClauseModel(CORPUS)
    batch = model.generate_many(random.Random(4), 6)
    assert len(batch) == 6
    assert len({c.text for c in batch}) == 6
