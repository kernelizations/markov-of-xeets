# markov-of-xeets

Fake tweets in a person's voice. The text engine is a hybrid of clause-level
seams, word-level chains and an optional markovify candidate source, with
verbatim, near-duplicate and shared-opening filters so a feed never shows the
same sentence twice.

## Local

```bash
pip install -r requirements.txt
python server.py                         # Apify mode
# or, with no API token / no limits:
python server.py tweets.js               # .js, .json or one-tweet-per-line .txt
```

Open `http://127.0.0.1:8000/` (set `PORT` to change it).

Environment variables:

- `APIFY_TOKEN` — required for Apify mode.
- `APIFY_ACTOR` — defaults to `kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest`.
- `APIFY_LANG` — language for the older `apidojo` actor (default `en`).

The fetch progress and the caption both use **300**: 300 posts are requested and
all of them are used, so the numbers cannot disagree.

## Vercel

The repo includes `vercel.json` and a single serverless function,
`/api/quick`. It fetches and generates in one request; the frontend detects
that route and skips the local polling flow. If it is missing, the app falls
back to the local Python server automatically.

1. Import the repo in Vercel (framework preset: Other).
2. Add the environment variable `APIFY_TOKEN`. Optionally add `APIFY_ACTOR`.
3. Deploy. `vercel --prod` works too.

`maxDuration` is set to 300 seconds. On a Hobby plan Vercel may cap functions at
60 seconds, so a 300-tweet scrape can time out; upgrade the plan or use local
mode with an X archive export.

## CLI

```bash
python main.py tweets.js -n 5 --temp 0.85
python main.py --apify-user ancientgoons --count 300 -n 5
```

## Tests

```bash
python -m pytest tests -q
```

Made with love by [@ancientgoons](https://x.com/ancientgoons). Not affiliated with X.
