#!/usr/bin/env python3
"""Compare generation quality across models and temperatures.

    python bench.py                        # fixture corpus, both models
    python bench.py tweets.js --n 30       # your own archive
    python bench.py my.txt --temp 1.0

Reports the numbers that matter for "does it read dumb":
  * returned / requested   — does it actually deliver a full batch
  * unique                 — are the cards distinct
  * avg words              — is it telegraphic or real sentences
  * longest shared run     — how much is lifted verbatim from the source
  * novelty                — share of word pairs the corpus never produced
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import api
from generator import MarkovModel, key_of, tokenize
from phrases import ClauseModel

DEFAULT_CORPUS = Path(__file__).parent / "tests" / "fixtures" / "sample_tweets.txt"


def load_corpus(path: Path) -> list[str]:
    if path.suffix.lower() in {".js", ".json"}:
        return api.prepare_tweets(api.load_files([path]), count=0, lang="any").tweets
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def longest_run(text: str, corpus: list[list[str]]) -> int:
    words = [key_of(t) for t in tokenize(text)]
    best = 0
    for source in corpus:
        for i in range(len(words)):
            for j in range(len(source)):
                n = 0
                while i + n < len(words) and j + n < len(source) and words[i + n] == source[j + n]:
                    n += 1
                best = max(best, n)
    return best


def trigrams(corpus: list[list[str]]) -> set[tuple[str, ...]]:
    out = set()
    for source in corpus:
        for i in range(len(source) - 2):
            out.add(tuple(source[i : i + 3]))
    return out


def novelty(text: str, grams: set) -> float:
    words = [key_of(t) for t in tokenize(text)]
    local = [tuple(words[i : i + 3]) for i in range(len(words) - 2)]
    if not local:
        return 0.0
    return sum(g not in grams for g in local) / len(local)


def report(name: str, candidates: list, corpus: list[list[str]], grams: set, n: int) -> None:
    texts = [c.text for c in candidates]
    words = [c.n_words for c in candidates]
    if candidates:
        runs = [longest_run(t, corpus) for t in texts[:10]]
        novel = sum(novelty(t, grams) for t in texts) / len(texts)
        print(
            f"{name:<22} {len(texts)}/{n}  unique {len(set(texts))}/{len(texts)}  "
            f"words {min(words)}-{max(words)} (avg {sum(words)/len(words):.1f})  "
            f"shared run avg {sum(runs)/len(runs):.1f} max {max(runs)}  "
            f"novelty {novel:.0%}"
        )
    else:
        print(f"{name:<22} 0/{n}  (nothing survived the filters)")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corpus", nargs="?", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("-n", "--num", type=int, default=20)
    parser.add_argument("--temp", type=float, default=0.85)
    parser.add_argument("--seed", type=int, default=11)
    args = parser.parse_args()

    texts = load_corpus(args.corpus)
    corpus = [[key_of(t) for t in tokenize(text)] for text in texts]
    grams = trigrams(corpus)
    print(f"corpus: {args.corpus} — {len(texts)} tweets, "
          f"{sum(len(c) for c in corpus)} tokens, temp {args.temp}\n")

    rng = random.Random(args.seed)
    word = MarkovModel(texts, order=3, max_shared_run=5)
    report("word order 3", word.generate_many(rng, args.num, temperature=args.temp), corpus, grams, args.num)

    rng = random.Random(args.seed)
    clause = ClauseModel(texts, order=2, max_shared_run=5)
    batch = clause.generate_many(rng, args.num, temperature=args.temp)
    report("hybrid clauses", batch, corpus, grams, args.num)

    print("\nsamples:")
    for candidate in batch[:6]:
        print(" -", candidate.text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
