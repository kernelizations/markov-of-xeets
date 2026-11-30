"""A Markov text generator tuned for coherence, with a creativity dial.

Compared with a plain order-N chain, this adds:
  1. Backoff: try the longest context first, fall back to shorter ones.
  2. Case-insensitive contexts (more joins), original casing kept in output.
  3. Punctuation-aware tokens, so "problem," and "problem" share a state and
     output spacing/casing is correct.
  4. Temperature: sharpens (accurate) or flattens (creative) the next-word
     distribution instead of pretending model order is a quality dial.
  5. Anti-regurgitation by longest allowed verbatim run, plus a novelty bonus
     so the ranking prefers recombination over memorised chunks.
  6. Structural checks: balanced quotes/brackets, no dangling endings, no loops.
  7. Best-of-k, then MMR selection so a batch of n is both good and varied.

This module is pure: no I/O, and no knowledge of where the text came from.

    model = MarkovModel(texts, order=3)
    tweets = model.generate_many(random.Random(42), 5, temperature=0.85)
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

START, END = "\x02", "\x03"  # sentinels that can never appear in real text
MAX_CHARS = 280
MAX_WORDS = 80
BACKOFF_PENALTY = 0.5  # score cost per order dropped when joining contexts
NOVELTY_BONUS = 0.35  # score reward for adjacent words the corpus never used
DIVERSITY = 0.8  # MMR penalty for repeating a batch neighbour's trigrams

# Emoticons first (so ":)" stays one token), then words/contractions, then
# every remaining symbol on its own.
TOKEN_RE = re.compile(
    r"[:;=]-?[()\[\]dDpP/\\|]+"
    r"|[A-Za-z0-9]+(?:['\u2019][A-Za-z0-9]+)*"
    r"|[^\sA-Za-z0-9]"
)
EMOTICON_RE = re.compile(r"^[:;=]-?[()\[\]dDpP/\\|]+$")
BRACKET_PAIRS = (("(", ")"), ("[", "]"), ("\u201c", "\u201d"), ("\u00ab", "\u00bb"))

NO_SPACE_BEFORE = frozenset(",.;:!?%)]}\u2019\u201d\u2026-/")
NO_SPACE_AFTER = frozenset("([{\u2018\u201c$#@-/")
# Scripts that do not use spaces between words (Japanese, Chinese, Korean).
CJK_RE = re.compile(r"^[\u3000-\u303f\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef\uac00-\ud7af]$")
TERMINAL = ".!?\u2026\u3002\uff01\uff1f"

# Words a finished thought should not end on.
DANGLING = frozenset(
    "a an the and or but nor to of in on at by for with from into onto about "
    "as if than my your our their his her its be been is are was were do does "
    "did can could will would should may might must have has had they them we "
    "you it he she us i there this that these those not no".split()
)


# --------------------------------------------------------------------------- #
# Tokens
# --------------------------------------------------------------------------- #
def tokenize(text: str) -> list[str]:
    """Split into words, punctuation and emoticons; contractions stay whole."""
    return TOKEN_RE.findall(text)


def detokenize(tokens: list[str]) -> str:
    """Join tokens back with typographically sane spacing."""
    out = ""
    previous = ""
    for token in tokens:
        if not out:
            out = token
        elif (
            token in NO_SPACE_BEFORE
            or previous in NO_SPACE_AFTER
            or (CJK_RE.match(token) and CJK_RE.match(previous))
        ):
            out += token
        else:
            out += " " + token
        previous = token
    return out


def key_of(token: str) -> str:
    return token if token in (START, END) else token.lower()


def is_balanced(tokens: list[str]) -> bool:
    core = [t for t in tokens if not EMOTICON_RE.match(t)]  # ":)" is not a bracket
    if core.count('"') % 2:
        return False
    return all(core.count(a) == core.count(b) for a, b in BRACKET_PAIRS)


def ends_dangling(tokens: list[str]) -> bool:
    for token in reversed(tokens):
        if token and token[0].isalnum():
            return token.lower().rstrip("'\u2019") in DANGLING
    return False


def has_loop(tokens: list[str]) -> bool:
    """Reject outputs that repeat a phrase ("then standups, then standups")."""
    keys = [key_of(t) for t in tokens]
    trigrams = [tuple(keys[i : i + 3]) for i in range(len(keys) - 2)]
    return len(trigrams) != len(set(trigrams))


def _gram_set(tokens: tuple[str, ...], size: int = 3) -> set[tuple[str, ...]]:
    keys = [key_of(t) for t in tokens]
    return {tuple(keys[i : i + size]) for i in range(len(keys) - size + 1)}


def _jaccard(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


# --------------------------------------------------------------------------- #
# Copy detection and novelty
# --------------------------------------------------------------------------- #
class VerbatimFilter:
    """Blocks copies and rewards word pairs the corpus never produced."""

    def __init__(self, texts: list[str], max_shared_run: int = 5):
        if max_shared_run < 1:
            raise ValueError("max_shared_run must be >= 1")
        self.max_shared_run = max_shared_run
        self.size = max_shared_run + 1
        self._blocked: set[tuple[str, ...]] = set()
        self._trigrams: set[tuple[str, ...]] = set()
        # Every fragment up to the blocked run length, so a short candidate can
        # be checked with a set lookup instead of scanning every source tweet.
        self._fragments: set[tuple[str, ...]] = set()
        for text in texts:
            keys = [key_of(t) for t in tokenize(text)]
            if not keys:
                continue
            for i in range(len(keys)):
                for j in range(i + 1, min(len(keys), i + self.size) + 1):
                    self._fragments.add(tuple(keys[i:j]))
            for i in range(len(keys) - self.size + 1):
                self._blocked.add(tuple(keys[i : i + self.size]))
            for i in range(len(keys) - 2):
                self._trigrams.add(tuple(keys[i : i + 3]))

    def is_copy(self, tokens: list[str]) -> bool:
        keys = [key_of(t) for t in tokens]
        if len(keys) <= self.size and tuple(keys) in self._fragments:
            return True  # verbatim copy, or a fragment of one
        return any(
            tuple(keys[i : i + self.size]) in self._blocked
            for i in range(len(keys) - self.size + 1)
        )

    def novelty(self, tokens: list[str]) -> float:
        """Share of adjacent-word triples that never occurred in the corpus."""
        keys = [key_of(t) for t in tokens]
        grams = [tuple(keys[i : i + 3]) for i in range(len(keys) - 2)]
        if not grams:
            return 0.0
        return sum(gram not in self._trigrams for gram in grams) / len(grams)


# --------------------------------------------------------------------------- #
# Sampling
# --------------------------------------------------------------------------- #
def next_token(
    tables: list[dict],
    order: int,
    keys: list[str],
    rng: random.Random,
    explore: float = 0.0,
    temperature: float = 1.0,
):
    """Pick the next token with backoff. Returns (token, order_used, probability).

    `probability` is the raw model probability, independent of temperature, so
    scoring stays comparable across creativity settings.
    """
    for n in range(order, 0, -1):
        counts = tables[n].get(tuple(keys[-n:]))
        if not counts:
            continue  # backoff: unseen context at this order
        if n > 1 and len(counts) == 1 and explore and rng.random() < explore:
            continue  # deterministic context: drop an order to allow branching
        words = list(counts)
        total = sum(counts.values())
        if temperature == 1.0:
            weights = [counts[w] for w in words]
        else:
            exponent = 1.0 / max(temperature, 1e-6)
            weights = [counts[w] ** exponent for w in words]
        word = rng.choices(words, weights=weights)[0]
        return word, n, counts[word] / total
    raise RuntimeError("order-1 context must always exist")  # invariant


def select_diverse(pool: dict[str, "Candidate"], n: int) -> list["Candidate"]:
    """Greedy max-marginal-relevance: good candidates that don't echo each other."""
    items = [(candidate, _gram_set(candidate.tokens)) for candidate in pool.values()]
    chosen: list[tuple[Candidate, set]] = []
    while items and len(chosen) < n:
        if not chosen:
            index = max(range(len(items)), key=lambda i: items[i][0].score)
        else:
            index = max(
                range(len(items)),
                key=lambda i: items[i][0].score
                - DIVERSITY * max(_jaccard(items[i][1], seen) for _, seen in chosen),
            )
        chosen.append(items.pop(index))
    return [candidate for candidate, _ in chosen]


# --------------------------------------------------------------------------- #
# Model
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Candidate:
    text: str
    tokens: tuple[str, ...]
    score: float

    @property
    def words(self) -> tuple[str, ...]:
        return tuple(t for t in self.tokens if t[0].isalnum())

    @property
    def n_words(self) -> int:
        return len(self.words)


class MarkovModel:
    def __init__(
        self,
        texts: list[str],
        order: int = 3,
        max_shared_run: int = 5,
        max_chars: int = MAX_CHARS,
    ):
        if order < 1:
            raise ValueError("order must be >= 1")
        if not texts:
            raise ValueError("cannot train on an empty corpus")
        self.order = order
        self.max_chars = max_chars
        self._filter = VerbatimFilter(texts, max_shared_run)
        # _tables[n][context of n keys] -> Counter of next (original-case) tokens
        self._tables: list[dict] = [{}] + [defaultdict(Counter) for _ in range(order)]
        self._learned = 0
        for text in texts:
            tokens = tokenize(text)
            if tokens:
                self._learn(tokens)
        if not self._learned:
            raise ValueError("corpus contains no usable tokens")

    def _learn(self, tokens: list[str]) -> None:
        padded = [START] * self.order + tokens + [END]
        keys = [key_of(w) for w in padded]
        for i in range(self.order, len(padded)):
            for n in range(1, self.order + 1):
                self._tables[n][tuple(keys[i - n : i])][padded[i]] += 1
        self._learned += 1

    def _sample(self, rng: random.Random, explore: float, temperature: float) -> Candidate | None:
        keys = [START] * self.order
        tokens: list[str] = []
        logp = 0.0
        dropped = 0
        steps = 0
        while True:
            token, n, probability = next_token(
                self._tables, self.order, keys, rng, explore, temperature
            )
            steps += 1
            logp += math.log(probability)
            dropped += self.order - n
            if token == END:
                break
            tokens.append(token)
            keys.append(key_of(token))
            if len(tokens) > MAX_WORDS:
                return None
        if not tokens:
            return None
        if tokens[-1] not in TERMINAL and not EMOTICON_RE.match(tokens[-1]):
            tokens.append(".")
        text = detokenize(tokens)
        if text[:1].isalpha():
            text = text[0].upper() + text[1:]
        if len(text) > self.max_chars:
            return None
        novelty = self._filter.novelty(tokens)
        score = logp / steps - BACKOFF_PENALTY * dropped / steps + NOVELTY_BONUS * novelty
        return Candidate(text, tuple(tokens), score)

    def _acceptable(self, candidate: Candidate, min_words: int) -> bool:
        if candidate.n_words < min_words:
            return False
        tokens = list(candidate.tokens)
        if not is_balanced(tokens) or ends_dangling(tokens) or has_loop(tokens):
            return False
        return not self._filter.is_copy(tokens)

    def _pool(
        self,
        rng: random.Random,
        attempts: int,
        explore: float,
        temperature: float,
        min_words: int,
    ) -> dict[str, Candidate]:
        pool: dict[str, Candidate] = {}
        for _ in range(attempts):
            candidate = self._sample(rng, explore, temperature)
            if (
                candidate is not None
                and candidate.text not in pool
                and self._acceptable(candidate, min_words)
            ):
                pool[candidate.text] = candidate
        return pool

    def pool(
        self,
        rng: random.Random,
        attempts: int = 400,
        explore: float = 0.3,
        temperature: float = 0.85,
        min_words: int = 2,
    ) -> dict[str, Candidate]:
        """Build one pool; a caller can apply stricter word floors to it."""
        return self._pool(rng, attempts, explore, temperature, min_words)

    def generate(
        self,
        rng: random.Random,
        attempts: int = 400,
        explore: float = 0.3,
        min_words: int = 4,
        top_k: int = 5,
        temperature: float = 0.85,
    ) -> Candidate | None:
        """One candidate, picked randomly among the top few (keeps quality high
        without returning the same text forever).
        """
        pool = self._pool(rng, attempts, explore, temperature, min_words)
        if not pool:
            return None
        ranked = sorted(pool.values(), key=lambda c: c.score, reverse=True)
        return rng.choice(ranked[: max(1, top_k)])

    def generate_many(
        self,
        rng: random.Random,
        n: int,
        attempts: int = 400,
        explore: float = 0.3,
        min_words: int = 4,
        temperature: float = 0.85,
    ) -> list[Candidate]:
        """Build one pool, then return `n` good and mutually distinct candidates."""
        if n <= 0:
            return []
        pool = self._pool(rng, attempts, explore, temperature, min_words)
        return select_diverse(pool, n)
