"""Getting tweets: local files, the Apify API, and cleaning them for training.

Supported inputs:
  * X archive export (tweets.js / tweets-partN.js)
  * Apify dataset, exported as JSON or downloaded from a run through the API
  * plain text, one tweet per line (newest first)

Nothing here knows about the Markov model. The result is a `Corpus`: a list of
clean strings plus a note about what the language filter did.

    rows = load_files([Path("tweets.js")]) + load_apify_run(run_id, token)
    corpus = prepare_tweets(rows, count=150, lang="auto")
"""

from __future__ import annotations

import html
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger(__name__)

APIFY_BASE = "https://api.apify.com/v2"
X_DATE_FORMAT = "%a %b %d %H:%M:%S %z %Y"
EPOCH = datetime.fromtimestamp(0, timezone.utc)
UNDETERMINED = frozenset({"und", "zxx", "qme", "qht", "qam", "qst"})  # X "no language" tags

URL_RE = re.compile(r"https?://\S+|\bt\.co/\S+", re.IGNORECASE)
MENTION_RE = re.compile(r"@\w+")
# A retweet prefix is a clean cut; the words after it are usable material.
RETWEET_RE = re.compile(r"^rt\s+@\w+\s*:?\s*", re.IGNORECASE)
# Reply mentions at either edge can be cut without breaking the sentence.
EDGE_MENTIONS_RE = re.compile(
    r"^(?:@\w+[\s,;:.!?]*)+|(?:\s+(?:cc|via))?(?:\s+@\w+)+$", re.IGNORECASE
)
SPACE_RE = re.compile(r"\s+")
WORD_RE = re.compile(r"[^\W_]", re.UNICODE)  # any script, not just ASCII

# Where dataset actors put the profile picture; searched recursively.
AVATAR_KEYS = (
    "profilePicture", "profile_picture", "profileImage", "profile_image",
    "profileImageUrl", "profile_image_url", "profile_image_url_https",
    "avatarUrl", "avatar_url", "profilePicUrl", "profilePicUrlHd",
)
AVATAR_DEPTH = 3

# Where the account's display name and verification flag live.
AUTHOR_KEYS = ("author", "user", "account", "userInfo", "user_info")
NAME_KEYS = ("name", "displayName", "display_name", "fullName", "full_name")
VERIFIED_KEYS = ("isVerified", "verified", "isBlueVerified", "is_blue_verified")

TEXT_KEYS = ("fullText", "full_text", "text", "content", "rawContent", "tweet_text")
# Different actors call the original tweet different things.
RETWEET_KEYS = ("retweet", "retweeted_tweet")

# Input schema used by kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest
KAITOEASYAPI_ACTOR = "kaitoeasyapi/twitter-x-data-tweet-scraper-pay-per-result-cheapest"

APIFY_HINTS = {
    401: "check your APIFY_TOKEN",
    402: "not enough Apify credits, or this actor is not available on your plan",
    408: "the run took over 5 minutes; start it in the Apify console and use --apify-run",
}


@dataclass(frozen=True)
class RawTweet:
    date: datetime
    text: str
    lang: str | None = None
    avatar: str | None = None
    name: str | None = None  # display name, when the source has one
    verified: bool = False


class Corpus(NamedTuple):
    tweets: list[str]
    lang: str | None  # language that was kept; None when unfiltered
    dropped: int  # tweets skipped for being in another language
    avatar: str | None = None  # the account's profile picture, when the source has one
    name: str | None = None  # the account's display name, when the source has one
    verified: bool = False


def find_avatar(value: object, depth: int = AVATAR_DEPTH) -> str | None:
    """Best-effort profile picture URL from a dataset item.

    Actors nest author metadata differently (author.profilePicture,
    user.profile_image_url, ...), so look for the known keys, then recurse.
    """
    if depth < 0 or not isinstance(value, dict):
        return None
    # Prefer the account's own author block: a quote or retweet carries another
    # user's avatar too, and that must never win.
    for key in AUTHOR_KEYS:
        author = value.get(key)
        if isinstance(author, dict):
            for avatar_key in AVATAR_KEYS:
                found = author.get(avatar_key)
                if isinstance(found, str) and found.startswith(("http://", "https://")):
                    return found
    for key in AVATAR_KEYS:
        found = value.get(key)
        if isinstance(found, str) and found.startswith(("http://", "https://")):
            return found
    for nested in value.values():
        found = find_avatar(nested, depth - 1)
        if found:
            return found
    return None


def find_author(value: object, depth: int = AVATAR_DEPTH) -> dict | None:
    """The dict that describes the account, however the actor wrapped it."""
    if depth < 0 or not isinstance(value, dict):
        return None
    for key in AUTHOR_KEYS:
        found = value.get(key)
        if isinstance(found, dict):
            return found
    for nested in value.values():
        if isinstance(nested, dict):
            found = find_author(nested, depth - 1)
            if found:
                return found
    return None


def find_name(item: object) -> str | None:
    """The account's display name, not its handle.

    Only author-like objects and explicit display-name keys are trusted: a bare
    "name" on a media/place object would otherwise win.
    """
    author = find_author(item)
    for source in (author,):
        if not isinstance(source, dict):
            continue
        for key in NAME_KEYS:
            found = source.get(key)
            if isinstance(found, str):
                name = SPACE_RE.sub(" ", found).strip().lstrip("@")
                if 0 < len(name) <= 80:
                    return name
    if isinstance(item, dict):  # explicit display-name keys only
        for key in ("displayName", "display_name", "fullName", "full_name"):
            found = item.get(key)
            if isinstance(found, str):
                name = SPACE_RE.sub(" ", found).strip().lstrip("@")
                if 0 < len(name) <= 80:
                    return name
    return None


def find_verified(item: object) -> bool:
    author = find_author(item)
    if not author:
        return False
    return any(author.get(key) is True for key in VERIFIED_KEYS)


# --------------------------------------------------------------------------- #
# Files
# --------------------------------------------------------------------------- #
def parse_date(value: str | None) -> datetime:
    try:
        return datetime.strptime(value or "", X_DATE_FORMAT)
    except ValueError:
        return EPOCH


def _from_item(item: object) -> RawTweet | None:
    """Understands X archive entries ({"tweet": {...}}) and Apify dataset items."""
    if not isinstance(item, dict):
        return None
    tweet = item.get("tweet", item)
    if not isinstance(tweet, dict):
        return None
    kind = str(tweet.get("type", "tweet")).lower()
    if "mock" in kind or "placeholder" in kind:
        return None
    text = next((tweet.get(key) for key in TEXT_KEYS if tweet.get(key)), None)
    # This actor truncates the outer `RT @who: ...` text but carries the whole
    # original in `retweet`. Prefer it so the corpus learns complete sentences.
    if tweet.get("isRetweet"):
        for key in RETWEET_KEYS:
            nested = tweet.get(key)
            if not isinstance(nested, dict):
                continue
            full = next((nested.get(k) for k in TEXT_KEYS if nested.get(k)), None)
            if isinstance(full, str) and full.strip():
                text = full
                break
    if not text:
        return None
    created = tweet.get("createdAt") or tweet.get("created_at")
    return RawTweet(
        parse_date(created),
        text,
        tweet.get("lang"),
        find_avatar(item),
        find_name(item),
        find_verified(item),
    )


def _from_items(items: object) -> list[RawTweet]:
    if not isinstance(items, list):
        raise ValueError("expected a JSON array of tweets")
    return [row for row in map(_from_item, items) if row]


def load_json(path: Path) -> list[RawTweet]:
    """An X archive (tweets.js) or an Apify dataset exported as JSON."""
    raw = path.read_text(encoding="utf-8")
    start = raw.find("[")
    if start < 0:
        raise ValueError(f"{path}: no JSON array found")
    return _from_items(json.loads(raw[start:]))


def load_lines(path: Path) -> list[RawTweet]:
    """Plain text, one tweet per line, newest first."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return [RawTweet(EPOCH, line) for line in lines if line.strip()]


def load_files(paths: list[Path]) -> list[RawTweet]:
    rows: list[RawTweet] = []
    for path in paths:
        is_json = path.suffix.lower() in {".js", ".json"}
        rows.extend(load_json(path) if is_json else load_lines(path))
    return rows


# --------------------------------------------------------------------------- #
# Apify
# --------------------------------------------------------------------------- #
def _apify_error(exc: urllib.error.HTTPError) -> str:
    detail = exc.read().decode("utf-8", "replace")
    try:
        detail = json.loads(detail)["error"]["message"]
    except (ValueError, KeyError, TypeError):
        detail = detail[:300]
    hint = APIFY_HINTS.get(exc.code)
    return f"Apify returned {exc.code}: {detail}" + (f" ({hint})" if hint else "")


def _apify_call(
    method: str,
    path: str,
    token: str,
    *,
    body: dict | None = None,
    params: dict | None = None,
    timeout: int = 60,
):
    url = APIFY_BASE + path + (f"?{urllib.parse.urlencode(params)}" if params else "")
    headers = {"Authorization": f"Bearer {token}", "User-Agent": "tweet-markov/1.0"}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:  # must precede URLError (its parent)
        raise ValueError(_apify_error(exc)) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise ValueError(f"could not reach Apify: {exc}") from exc


def apify_dataset_items(run_id: str, token: str) -> list:
    """Download the raw dataset of an existing run (results you already paid for)."""
    if not re.fullmatch(r"\w+", run_id):
        raise ValueError(f"invalid Apify run id: {run_id!r}")
    run = _apify_call("GET", f"/actor-runs/{run_id}", token).get("data", {})
    if run.get("status") in ("READY", "RUNNING"):
        raise ValueError(f"run {run_id} is still {run['status']}; retry once it finishes")
    dataset_id = run.get("defaultDatasetId")
    if not dataset_id:
        raise ValueError(f"run {run_id} not found or has no dataset")
    return _apify_call(
        "GET",
        f"/datasets/{dataset_id}/items",
        token,
        params={"format": "json", "clean": "true"},
        timeout=120,
    )


def load_apify_run(run_id: str, token: str) -> list[RawTweet]:
    return _from_items(apify_dataset_items(run_id, token))


def apify_body(actor: str, handle: str, count: int, tweet_language: str = "en") -> dict:
    """Input for either supported scraper actor.

    The cheap pay-per-result actor uses query syntax (`from`, `queryType` and
    `filter:*` flags); apidojo's uses the older `twitterHandles` form.
    """
    handle = handle.lstrip("@")
    if "kaitoeasyapi" in actor.lower():
        return {
            "from": handle,
            "maxItems": count,
            "queryType": "Latest",
            "include:nativeretweets": False,
            "filter:blue_verified": False,
            "filter:consumer_video": False,
            "filter:has_engagement": False,
            "filter:hashtags": False,
            "filter:images": False,
            "filter:links": False,
            "filter:media": False,
            "filter:mentions": False,
            "filter:native_video": False,
            "filter:nativeretweets": False,
            "filter:news": False,
            "filter:pro_video": False,
            "filter:quote": False,
            "filter:replies": False,
            "filter:safe": False,
            "filter:spaces": False,
            "filter:twimg": False,
            "filter:videos": False,
            "filter:vine": False,
            "min_retweets": 0,
            "min_faves": 0,
            "min_replies": 0,
            "-min_retweets": 0,
            "-min_faves": 0,
            "-min_replies": 0,
        }
    return {
        "twitterHandles": [handle],
        "maxItems": count,
        "sort": "Latest",
        "includeSearchTerms": False,
        "deliverMode": "perPost",
        "onlyImage": False,
        "onlyQuote": False,
        "onlyTwitterBlue": False,
        "onlyVerifiedUsers": False,
        "onlyVideo": False,
        "tweetLanguage": tweet_language,
    }


def run_apify_actor(
    actor: str, handle: str, token: str, count: int, tweet_language: str = "en"
) -> list[RawTweet]:
    """Run an actor synchronously for one handle. Apify bills per result."""
    if count <= 0:
        raise ValueError("--apify-user needs a positive --count (Apify bills per result)")
    handle = handle.lstrip("@")
    if not re.fullmatch(r"\w{1,15}", handle):
        raise ValueError(f"invalid X handle: {handle!r}")
    if not re.fullmatch(r"[\w.-]+[/~][\w.-]+", actor):
        raise ValueError(f"actor must look like owner/name, got {actor!r}")
    body = apify_body(actor, handle, count, tweet_language)
    log.info("running %s for @%s (up to %d items, billed by Apify)", actor, handle, count)
    items = _apify_call(
        "POST",
        f"/acts/{actor.replace('/', '~')}/run-sync-get-dataset-items",
        token,
        body=body,
        params={"format": "json", "clean": "true"},
        timeout=330,  # the sync endpoint gives up after 300s
    )
    return _from_items(items)


# --------------------------------------------------------------------------- #
# Cleaning
# --------------------------------------------------------------------------- #
def clean(raw: str) -> str | None:
    """Keep the words; drop only what would leave the sentence broken.

    Replies and retweets count as material: their leading mentions and "RT
    @who:" prefixes are cut off, however short the remainder is. A mention in
    the middle of a sentence cannot be removed without mangling the grammar,
    and a tweet made only of mentions, links or symbols has nothing to learn
    from, so those are the ones dropped.
    """
    text = html.unescape(raw).strip()
    text = RETWEET_RE.sub("", text)
    text = URL_RE.sub("", text)
    text = SPACE_RE.sub(" ", text).strip()
    text = EDGE_MENTIONS_RE.sub("", text).strip(" \t,;:.!?-")
    if MENTION_RE.search(text) or not WORD_RE.search(text):
        return None
    return text


def prepare_tweets(
    rows: list[RawTweet],
    count: int = 150,
    lang: str = "auto",
) -> Corpus:
    """Clean, dedupe, language-filter, then keep the `count` most recent (0 = all)."""
    rows = sorted(rows, key=lambda r: r.date, reverse=True)  # stable on ties
    seen: set[str] = set()
    kept: list[tuple[str, str | None]] = []
    for row in rows:
        text = clean(row.text)
        if text is not None and text.lower() not in seen:
            seen.add(text.lower())
            kept.append((text, row.lang))

    chosen: str | None = None
    if lang == "auto":
        tags = Counter(tag for _, tag in kept if tag and tag not in UNDETERMINED)
        chosen = tags.most_common(1)[0][0] if tags else None
    elif lang != "any":
        chosen = lang

    dropped = 0
    if chosen:  # mixing languages is a coherence killer; unknown tags are kept
        filtered = [
            (t, tag) for t, tag in kept
            if not tag or tag in UNDETERMINED or tag == chosen
        ]
        dropped, kept = len(kept) - len(filtered), filtered
    tweets = [t for t, _ in kept]
    avatar = next((row.avatar for row in rows if row.avatar), None)
    name = next((row.name for row in rows if row.name), None)
    verified = any(row.verified for row in rows)
    return Corpus(tweets[:count] if count else tweets, chosen, dropped, avatar, name, verified)


def unfiltered(rows: list[RawTweet], count: int = 150) -> Corpus:
    """Last resort: the newest posts as fetched, with no language/shape gate.

    Used only when the careful cleaning finds nothing at all (a feed of links,
    one-word posts, mentions or another script). Something is better than an
    empty page — the model can still learn word flow from messy source text.
    """
    rows = sorted(rows, key=lambda r: r.date, reverse=True)
    seen: set[str] = set()
    texts: list[str] = []
    for row in rows:
        text = SPACE_RE.sub(" ", html.unescape(row.text)).strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            texts.append(text)
    avatar = next((row.avatar for row in rows if row.avatar), None)
    name = next((row.name for row in rows if row.name), None)
    verified = any(row.verified for row in rows)
    return Corpus(texts[:count] if count else texts, None, 0, avatar, name, verified)


def unfiltered_items(items: list, count: int = 150) -> Corpus:
    """Last resort when even the text keys are unfamiliar to `_from_item`."""
    texts: list[str] = []
    avatar = name = None
    verified = False
    for item in items:
        if not isinstance(item, dict):
            continue
        tweet = item.get("tweet", item)
        if not isinstance(tweet, dict):
            continue
        raw = next((tweet.get(key) for key in TEXT_KEYS if tweet.get(key)), None)
        if isinstance(raw, str) and raw.strip():
            texts.append(SPACE_RE.sub(" ", raw).strip())
        avatar = avatar or find_avatar(item)
        name = name or find_name(item)
        verified = verified or find_verified(item)
    seen: set[str] = set()
    unique: list[str] = []
    for text in texts:  # newest first from the dataset
        if text.lower() not in seen:
            seen.add(text.lower())
            unique.append(text)
    return Corpus(unique[:count] if count else unique, None, 0, avatar, name, verified)