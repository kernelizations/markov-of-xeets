#!/usr/bin/env python3
"""Generate tweets in your own voice with a coherence-focused Markov model.

Usage:
    python main.py tweets.js -n 5                 # X archive: full history, free
    python main.py tweets.js --count 0            # use every tweet in it
    python main.py dataset.json                   # Apify dataset exported as JSON
    python main.py my_tweets.txt --order 2        # one tweet per line
    python main.py my_tweets.txt --temp 1.0 -n 10 # more creative, bigger batch
    APIFY_TOKEN=... python main.py --apify-run RUN_ID
    APIFY_TOKEN=... python main.py --apify-user handle \
        --apify-actor owner/name --count 300
"""

from __future__ import annotations

import argparse
import logging
import os
import random
import sys
from pathlib import Path

import api
from generator import MarkovModel
from phrases import ClauseModel


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("sources", nargs="*", type=Path,
                   help="tweets.js, an Apify dataset export (.json) or a .txt file")
    p.add_argument("--apify-run", metavar="RUN_ID",
                   help="download the dataset of an existing Apify run")
    p.add_argument("--apify-user", metavar="HANDLE",
                   help="run an Apify actor for this handle (needs --apify-actor)")
    p.add_argument("--apify-actor", metavar="OWNER/NAME",
                   help=f"actor to run (default: {api.KAITOEASYAPI_ACTOR})")
    p.add_argument("-n", "--num", type=int, default=5, help="tweets to generate")
    p.add_argument("--count", type=int, default=300,
                   help="most recent tweets to learn from (0 = all); with --apify-user "
                        "it is also the number of items requested")
    p.add_argument("--lang", default="auto",
                   help="language to keep: a code like en or fr, 'auto' for the "
                        "dominant language (default), or 'any' for no filtering")
    p.add_argument("--tweet-language", default="en",
                   help="language passed to the Apify actor (default: en)")
    p.add_argument("--model", choices=("hybrid", "word"), default="hybrid",
                   help="hybrid seams only at clause boundaries (default), or a "
                        "plain word-level chain")
    p.add_argument("--order", type=int, default=0,
                   help="context length in tokens (0 = 2 for hybrid, 3 for word)")
    p.add_argument("--temp", type=float, default=0.85,
                   help="creativity: below 1 is safer, above 1 is wilder (0.5-1.3)")
    p.add_argument("--max-shared-run", type=int, default=5,
                   help="reject output sharing a verbatim run longer than this")
    p.add_argument("--explore", type=float, default=0.3,
                   help="chance to branch from a single-option context (0-1)")
    p.add_argument("--attempts", type=int, default=400, help="candidates per tweet")
    p.add_argument("--include-replies", action="store_true",
                   help="deprecated: replies are always included now")
    p.add_argument("--seed", type=int, default=None)
    args = p.parse_args(argv)
    if not 0 <= args.explore <= 1:
        p.error("--explore must be between 0 and 1")
    if not 0.5 <= args.temp <= 1.3:
        p.error("--temp must be between 0.5 and 1.3")
    if args.order and args.order < 1:
        p.error("--order must be >= 1")
    if not (args.sources or args.apify_run or args.apify_user):
        p.error("give a tweets file, --apify-run RUN_ID or --apify-user HANDLE")
    if args.apify_user and not args.apify_actor:
        p.error("--apify-user needs --apify-actor OWNER/NAME")
    if args.apify_actor and not args.apify_user:
        p.error("--apify-actor only applies together with --apify-user")
    if (args.apify_run or args.apify_user) and not os.environ.get("APIFY_TOKEN"):
        p.error("set the APIFY_TOKEN environment variable (never pass tokens as flags)")
    return args


def collect(args: argparse.Namespace) -> list[api.RawTweet]:
    """Gather raw tweets from every source the user asked for."""
    rows = api.load_files(args.sources)
    if args.apify_run or args.apify_user:
        token = os.environ["APIFY_TOKEN"]
        if args.apify_run:
            rows += api.load_apify_run(args.apify_run, token)
        if args.apify_user:
            rows += api.run_apify_actor(
                args.apify_actor or api.KAITOEASYAPI_ACTOR,
                args.apify_user,
                token,
                args.count,
                args.tweet_language,
            )
    return rows


def build_model(corpus: api.Corpus, args: argparse.Namespace):
    if args.model == "word":
        return MarkovModel(corpus.tweets, args.order or 3, args.max_shared_run)
    return ClauseModel(corpus.tweets, args.order or 2, args.max_shared_run)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # to stderr
    args = parse_args(argv)
    try:
        rows = collect(args)
        corpus = api.prepare_tweets(rows, args.count, args.lang)
        if not corpus.tweets:
            raise ValueError(
                "no usable tweets found (only posts made entirely of mentions, "
                "links or symbols are skipped; try --lang any)"
            )
        model = build_model(corpus, args)
    except (OSError, ValueError) as exc:  # includes JSON and decode errors
        print(f"error: {exc}", file=sys.stderr)
        return 1

    note = (f"; language {corpus.lang}, skipped {corpus.dropped} in other languages"
            if corpus.lang else "")
    print(f"read {len(rows)} posts, learned from {len(corpus.tweets)} tweets{note}",
          file=sys.stderr)
    if len(corpus.tweets) < 100:
        print("warning: small corpus; expect repetitive output (your X archive "
              "export has your full history)", file=sys.stderr)

    rng = random.Random(args.seed)
    options = {"attempts": args.attempts, "temperature": args.temp}
    if args.model == "hybrid":
        options["min_words"] = 8
    else:
        options.update(min_words=6, explore=args.explore)
    candidates = model.generate_many(rng, args.num, **options)

    for candidate in candidates:
        print(f"{candidate.text}\n")
    if len(candidates) < args.num:
        print(
            f"only produced {len(candidates)} of {args.num}: corpus too small or "
            f"filters too strict (try --temp 1.0 or --max-shared-run 6)",
            file=sys.stderr,
        )
        return 2 if not candidates else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
