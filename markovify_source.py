"""markovify as an extra candidate source, behind our usual quality gates.

markovify reads smoother than a plain word chain, but `make_short_sentence`
mostly returns verbatim fragments of the corpus. So it is used only to suggest
sentences: every suggestion still has to pass the verbatim filter and the word
floor before it can reach a feed. If markovify is not installed, the app keeps
working with the built-in engines.
"""

from __future__ import annotations

import random

from generator import NOVELTY_BONUS, Candidate, VerbatimFilter, tokenize

try:
    import markovify
except ImportError:  # optional dependency
    markovify = None

TERMINALS = ".!?…。！？"


def state_for(temperature: float) -> int:
    """A colder dial asks for a longer context, so the sentence stays closer."""
    return 3 if temperature < 0.8 else 2


class MarkovifySource:
    def __init__(self, texts: list[str], max_shared_run: int = 5, max_chars: int = 280):
        if markovify is None:
            raise RuntimeError("markovify is not installed")
        joined = "\n".join(texts)
        self._models = {size: markovify.NewlineText(joined, state_size=size) for size in (2, 3)}
        self._filter = VerbatimFilter(texts, max_shared_run)
        self.max_chars = max_chars

    def sample(
        self, rng: random.Random, temperature: float, min_words: int
    ) -> Candidate | None:
        model = self._models[state_for(temperature)]
        text = model.make_short_sentence(self.max_chars, tries=10)
        if not text:
            return None
        text = text.strip()
        if text[:1].isalpha():
            text = text[0].upper() + text[1:]
        tokens = tokenize(text)
        words = [token for token in tokens if token[0].isalnum()]
        if len(words) < min_words or self._filter.is_copy(tokens):
            return None
        if text[-1] not in TERMINALS:
            text += "."
            tokens = tokenize(text)
        # Comparable to the hybrid's score, so MMR mixes sources instead of
        # always picking markovify's more conservative sentences.
        score = -0.5 + NOVELTY_BONUS * self._filter.novelty(tokens) + 0.1 * rng.random()
        return Candidate(text, tuple(tokens), score)
