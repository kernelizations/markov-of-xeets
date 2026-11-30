"""Behaviour of the word-level model: tokenisation, novelty gates, batch selection."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

from generator import MarkovModel, VerbatimFilter, detokenize, tokenize

FIXTURE = Path(__file__).parent / "fixtures" / "sample_tweets.txt"
CORPUS = [line.strip() for line in FIXTURE.read_text(encoding="utf-8").splitlines() if line.strip()]


def keys(text: str) -> list[str]:
    return [t.lower() for t in tokenize(text)]


def longest_shared_run(text: str, corpus: list[str]) -> int:
    words = keys(text)
    best = 0
    for source in corpus:
        src = keys(source)
        for i in range(len(words)):
            for j in range(len(src)):
                n = 0
                while i + n < len(words) and j + n < len(src) and words[i + n] == src[j + n]:
                    n += 1
                best = max(best, n)
    return best


# --- tokenisation -----------------------------------------------------------

def test_tokenize_splits_punctuation():
    assert tokenize("Hello, world!") == ["Hello", ",", "world", "!"]


def test_tokenize_keeps_contractions_whole():
    assert tokenize("don't stop") == ["don't", "stop"]


def test_tokenize_keeps_emoticon_whole():
    assert tokenize("lol :)") == ["lol", ":)"]


def test_detokenize_rejoins_punctuation():
    assert detokenize(["Hello", ",", "world", "!"]) == "Hello, world!"


def test_detokenize_hashtags_and_percentages():
    tokens = ["#", "build", "in", "public", "is", "100", "%", "good"]
    assert detokenize(tokens) == "#build in public is 100% good"


def test_detokenize_does_not_space_out_cjk_script():
    assert detokenize(["こ", "ん", "に", "ち", "は", "、", "世", "界"]) == "こんにちは、世界"


# --- model construction -----------------------------------------------------

def test_rejects_empty_corpus():
    with pytest.raises(ValueError):
        MarkovModel([])


def test_rejects_non_positive_order():
    with pytest.raises(ValueError):
        MarkovModel(CORPUS, order=0)


# --- generation -------------------------------------------------------------

def test_verbatim_filter_rejects_short_fragments():
    filter = VerbatimFilter(["the best code is the one you cancel"])
    assert filter.is_copy(tokenize("the best code"))
    assert not filter.is_copy(tokenize("the best meeting is live"))


def test_generate_is_deterministic_for_a_seed():
    first = MarkovModel(CORPUS, order=3).generate(random.Random(42))
    second = MarkovModel(CORPUS, order=3).generate(random.Random(42))
    assert first is not None and second is not None
    assert first.text == second.text


def test_generate_never_shares_more_than_max_shared_run():
    model = MarkovModel(CORPUS, order=3, max_shared_run=4)
    rng = random.Random(7)
    for _ in range(15):
        candidate = model.generate(rng)
        if candidate is None:
            continue
        assert longest_shared_run(candidate.text, CORPUS) <= 4, candidate.text


def test_generate_returns_clean_spacing():
    model = MarkovModel(CORPUS, order=3)
    rng = random.Random(3)
    for _ in range(10):
        candidate = model.generate(rng)
        if candidate is None:
            continue
        assert "  " not in candidate.text
        assert " ," not in candidate.text
        assert " ." not in candidate.text
        assert candidate.text == candidate.text.strip()


def test_generate_many_returns_requested_number_distinct():
    model = MarkovModel(CORPUS, order=3)
    batch = model.generate_many(random.Random(5), 8)
    assert len(batch) == 8
    assert len({c.text for c in batch}) == 8


def test_generate_many_handles_zero():
    assert MarkovModel(CORPUS, order=3).generate_many(random.Random(1), 0) == []


def test_temperature_changes_output():
    model = MarkovModel(CORPUS, order=3)
    cold = model.generate_many(random.Random(9), 5, temperature=0.60)
    hot = model.generate_many(random.Random(9), 5, temperature=1.15)
    assert {c.text for c in cold} != {c.text for c in hot}
