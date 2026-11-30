"""Hybrid generation: seams only at clause boundaries, words invented inside.

A word-level chain has to splice mid-sentence, which is where output stops
reading like a person and starts reading like a collage. This model learns two
things instead:

  1. Clause flow — how often a clause of one kind (opening word + terminator)
     is followed by another, and when a tweet ends. Seams can only land on
     punctuation, which is where a reader already expects a break.
  2. Words inside a clause — a normal order-N chain, but the context never
     crosses a clause boundary and each clause is seeded with its real opening
     word. So the grammar of the opening survives, the middle is invented, and
     the length is whatever the corpus says.

Public surface matches MarkovModel: `generate(rng)` and `generate_many(rng, n)`.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict

from generator import (
    BACKOFF_PENALTY,
    END,
    MAX_CHARS,
    NOVELTY_BONUS,
    START,
    Candidate,
    VerbatimFilter,
    detokenize,
    ends_dangling,
    has_loop,
    is_balanced,
    key_of,
    next_token,
    select_diverse,
    tokenize,
)

TERMINATORS = frozenset(".,;:!?\u3001\u3002\uff01\uff1f")
SENTENCE_END = frozenset(".!?\u3002\uff01\uff1f")
MAX_CLAUSE_TOKENS = 14


def split_clauses(tokens: list[str]) -> list[tuple[list[str], str]]:
    """Split tokens into (words, terminator), keeping the punctuation."""
    clauses: list[tuple[list[str], str]] = []
    current: list[str] = []
    for token in tokens:
        if token in TERMINATORS:
            if current:
                clauses.append((current, token))
                current = []
        else:
            current.append(token)
    if current:
        clauses.append((current, "."))
    return clauses


class ClauseModel:
    def __init__(
        self,
        texts: list[str],
        order: int = 2,
        max_shared_run: int = 5,
        max_chars: int = MAX_CHARS,
        max_clauses: int = 4,
    ):
        if not texts:
            raise ValueError("cannot train on an empty corpus")
        if order < 1:
            raise ValueError("order must be >= 1")
        self.order = order
        self.max_chars = max_chars
        self.max_clauses = max_clauses
        self._filter = VerbatimFilter(texts, max_shared_run)
        # _tables[n][context] -> Counter of next token, all inside one clause
        self._tables: list[dict] = [{}] + [defaultdict(Counter) for _ in range(order)]
        self._flow: dict[tuple, Counter] = defaultdict(Counter)
        self._starts: Counter = Counter()
        self._case: dict[str, str] = {}
        self._learned = 0
        for text in texts:
            tokens = tokenize(text)
            if tokens:
                self._learn(tokens)
        if not self._learned:
            raise ValueError("corpus contains no usable tokens")

    # -- training ----------------------------------------------------------
    def _learn(self, tokens: list[str]) -> None:
        previous = None
        for words, term in split_clauses(tokens):
            opening = key_of(words[0])
            self._case.setdefault(opening, words[0])
            key = (opening, term)
            if previous is None:
                self._starts[key] += 1
            else:
                self._flow[previous][key] += 1
            previous = key
            self._learn_words(words)
        if previous is not None:
            self._flow[previous][None] += 1  # a tweet can end after any clause
        self._learned += 1

    def _learn_words(self, words: list[str]) -> None:
        padded = [START] * self.order + words + [END]
        keys = [key_of(w) for w in padded]
        for i in range(self.order, len(padded)):
            for n in range(1, self.order + 1):
                self._tables[n][tuple(keys[i - n : i])][padded[i]] += 1

    # -- generation --------------------------------------------------------
    def _clause(self, key: tuple[str, str], rng: random.Random, temperature: float):
        opening, term = key
        words = [self._case.get(opening, opening)]
        logp = 0.0
        dropped = 0
        steps = 0
        for _ in range(MAX_CLAUSE_TOKENS - 1):
            keys = [START] * (self.order - 1) + [key_of(w) for w in words]
            try:
                token, n, probability = next_token(
                    self._tables, self.order, keys, rng, 0.25, temperature
                )
            except RuntimeError:
                break
            steps += 1
            logp += math.log(probability)
            dropped += self.order - n
            if token == END:
                if len(words) >= 2:
                    break
                continue
            words.append(token)
        return words, term, logp, steps, dropped

    def _sample(self, rng: random.Random, temperature: float, min_words: int) -> Candidate | None:
        if not self._starts:
            return None
        key = rng.choices(list(self._starts), weights=list(self._starts.values()))[0]
        clauses = [self._clause(key, rng, temperature)]
        while len(clauses) < self.max_clauses:
            options = self._flow.get(key)
            if not options:
                break
            key = rng.choices(list(options), weights=list(options.values()))[0]
            if key is None:
                break
            clauses.append(self._clause(key, rng, temperature))

        tokens: list[str] = []
        logp = dropped = steps = 0
        for words, term, clause_logp, clause_steps, clause_dropped in clauses:
            tokens.extend(words)
            tokens.append(term)
            logp += clause_logp
            steps += clause_steps
            dropped += clause_dropped
        if not tokens or steps == 0:
            return None
        if tokens[-1] not in SENTENCE_END:
            tokens[-1] = "."
        text = detokenize(tokens)
        if text[:1].isalpha():
            text = text[0].upper() + text[1:]
        if len(text) > self.max_chars:
            return None
        candidate = Candidate(text, tuple(tokens), 0.0)
        if candidate.n_words < min_words:
            return None
        if not is_balanced(tokens) or ends_dangling(tokens) or has_loop(tokens):
            return None
        if self._filter.is_copy(tokens):
            return None
        novelty = self._filter.novelty(tokens)
        score = logp / steps - BACKOFF_PENALTY * dropped / steps + NOVELTY_BONUS * novelty
        return Candidate(text, tuple(tokens), score)

    def _pool(
        self,
        rng: random.Random,
        attempts: int,
        temperature: float,
        min_words: int,
    ) -> dict[str, Candidate]:
        pool: dict[str, Candidate] = {}
        for _ in range(attempts):
            candidate = self._sample(rng, temperature, min_words)
            if candidate is not None and candidate.text not in pool:
                pool[candidate.text] = candidate
        return pool

    def pool(
        self,
        rng: random.Random,
        attempts: int = 300,
        temperature: float = 0.85,
        min_words: int = 2,
    ) -> dict[str, Candidate]:
        """Build one pool; a caller can apply stricter word floors to it."""
        return self._pool(rng, attempts, temperature, min_words)

    def generate(
        self,
        rng: random.Random,
        attempts: int = 300,
        min_words: int = 8,
        top_k: int = 5,
        temperature: float = 0.85,
    ) -> Candidate | None:
        pool = self._pool(rng, attempts, temperature, min_words)
        if not pool:
            return None
        ranked = sorted(pool.values(), key=lambda c: c.score, reverse=True)
        return rng.choice(ranked[: max(1, top_k)])

    def generate_many(
        self,
        rng: random.Random,
        n: int,
        attempts: int = 300,
        min_words: int = 8,
        temperature: float = 0.85,
    ) -> list[Candidate]:
        if n <= 0:
            return []
        pool = self._pool(rng, attempts, temperature, min_words)
        return select_diverse(pool, n)
