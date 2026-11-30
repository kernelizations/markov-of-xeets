"""Reading profile pictures out of dataset items, whatever shape they arrive in."""

from __future__ import annotations

from pathlib import Path

from api import (
    EPOCH,
    RawTweet,
    KAITOEASYAPI_ACTOR,
    _from_item,
    apify_body,
    clean,
    find_avatar,
    find_name,
    find_verified,
    load_files,
    prepare_tweets,
    unfiltered,
)

SCRAPER_FIXTURE = Path(__file__).parent / "fixtures" / "tweet_scraper.json"
KAITOEASYAPI_FIXTURE = Path(__file__).parent / "fixtures" / "kaitoeasyapi.json"


def test_extracts_avatar_from_flat_item():
    item = {"full_text": "hello world", "author": {"profilePicture": "https://pbs.twimg.com/a.jpg"}}
    assert _from_item(item).avatar == "https://pbs.twimg.com/a.jpg"


def test_extracts_avatar_from_wrapped_tweet():
    item = {"tweet": {"fullText": "hello world here", "user": {"profile_image_url": "https://pbs.twimg.com/b.jpg"}}}
    assert _from_item(item).avatar == "https://pbs.twimg.com/b.jpg"


def test_avatar_is_none_when_missing():
    assert _from_item({"full_text": "hello world"}).avatar is None


def test_find_avatar_ignores_non_urls():
    assert find_avatar({"profilePicture": "not a url"}) is None


def test_find_avatar_survives_non_dict_values():
    assert find_avatar({"author": None, "meta": [1, 2]}) is None


def test_prepare_tweets_carries_avatar():
    rows = [RawTweet(EPOCH, "a tweet with enough words in it", None, "https://x/a.jpg")]
    corpus = prepare_tweets(rows, count=10)
    assert corpus.avatar == "https://x/a.jpg"


def test_prepare_tweets_avatar_none_without_one():
    rows = [RawTweet(EPOCH, "a tweet with enough words in it")]
    assert prepare_tweets(rows, count=10).avatar is None


def test_extracts_display_name_from_author():
    item = {"full_text": "hello world", "author": {"name": "Naval", "userName": "naval"}}
    assert _from_item(item).name == "Naval"


def test_extracts_display_name_from_wrapped_user():
    item = {"tweet": {"fullText": "hello world here", "user": {"displayName": "Paul Graham"}}}
    assert _from_item(item).name == "Paul Graham"


def test_ignores_bare_name_outside_an_author():
    item = {"full_text": "hello world", "media": {"name": "photo.jpg"}}
    assert find_name(item) is None


def test_display_name_is_none_when_missing():
    assert _from_item({"full_text": "hello world"}).name is None


def test_extracts_verified_flag():
    item = {"full_text": "hello world", "author": {"name": "Naval", "isVerified": True}}
    assert _from_item(item).verified is True


def test_verified_is_false_without_a_flag():
    item = {"full_text": "hello world", "author": {"name": "Naval"}}
    assert find_verified(item) is False


def test_prepare_tweets_carries_name_and_verified():
    rows = [RawTweet(EPOCH, "a tweet with enough words in it", name="Naval", verified=True)]
    corpus = prepare_tweets(rows, count=10)
    assert (corpus.name, corpus.verified) == ("Naval", True)


def test_new_tweet_scraper_items_load_with_the_right_profile():
    corpus = prepare_tweets(load_files([SCRAPER_FIXTURE]), 300)
    assert corpus.tweets == [
        "bad shot hyper windy day",
        "damn even the Golden Gate has started migrating to Rust",
        "wtf is a talking stage u mean being friends",
        "type of beats i make when im depressed",
    ]
    assert corpus.avatar == (
        "https://pbs.twimg.com/profile_images/2127166475811115008/Auh8kfEk_normal.jpg"
    )
    assert corpus.name == "c 🇨🇮"
    assert corpus.verified is False


def test_kaitoeasyapi_items_load_without_losing_posts():
    corpus = prepare_tweets(load_files([KAITOEASYAPI_FIXTURE]), 300, lang="any")
    assert corpus.tweets == [
        "unc got exposed again",
        "damn even the Golden Gate has started migrating to Rust",
        "seeing this is like seeing how your favorite childhood cartoon was made",
        "le genre de vidéo impossible à skip MDRRRR",
        "bandlab mixing",
    ]
    assert corpus.name == "c 🇨🇮"
    assert corpus.avatar == (
        "https://pbs.twimg.com/profile_images/2127166475811115008/Auh8kfEk_normal.jpg"
    )


def test_apify_input_matches_the_chosen_actor():
    cheap = apify_body(KAITOEASYAPI_ACTOR, "ancientgoons", 500)
    assert cheap["from"] == "ancientgoons"
    assert cheap["queryType"] == "Latest"
    assert "twitterHandles" not in cheap
    assert all(key.startswith(("filter:", "min_", "-min_")) or key in
               ("from", "maxItems", "queryType", "include:nativeretweets") for key in cheap)

    old = apify_body("apidojo/tweet-scraper", "@ancientgoons", 300)
    assert old["twitterHandles"] == ["ancientgoons"]
    assert old["sort"] == "Latest"
    assert "from" not in old


def test_short_posts_and_replies_survive_cleaning():
    assert clean("ok") == "ok"
    assert clean("@bob short reply") == "short reply"
    assert clean("@bob, nice one") == "nice one"
    assert clean("@bob @carl exactly") == "exactly"


def test_retweets_are_kept_without_the_prefix():
    assert clean("RT @bob: ship the thing") == "ship the thing"
    row = _from_item({"tweet": {"full_text": "RT @bob: ship it", "isRetweet": True}})
    assert row is not None and clean(row.text) == "ship it"


def test_only_unrecoverable_posts_are_dropped():
    assert clean("thanks @bob for the help") is None  # mid-sentence mention
    assert clean("@bob @carl") is None  # mentions only
    assert clean("https://t.co/abc") is None  # link only
    assert clean("🔥") is None  # no words to learn from


def test_non_latin_posts_keep_their_words():
    assert clean("これは短い投稿です") == "これは短い投稿です"
    assert prepare_tweets([RawTweet(EPOCH, "これは短い投稿です")], 10).tweets == ["これは短い投稿です"]


def test_unfiltered_keeps_everything_for_a_last_resort():
    rows = [RawTweet(EPOCH, text) for text in ("@bob @carl", "ok", "https://t.co/x")]
    assert unfiltered(rows, 10).tweets == ["@bob @carl", "ok", "https://t.co/x"]


def test_prepare_tweets_keeps_all_three_kinds():
    rows = [RawTweet(EPOCH, text) for text in ("@bob ok", "RT @carl: nice", "wow")]
    assert prepare_tweets(rows, count=10).tweets == ["ok", "nice", "wow"]
