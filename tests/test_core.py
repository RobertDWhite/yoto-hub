import asyncio
import io
import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp()
os.environ["PUBLIC_BASE_URL"] = "https://yoto.example"

from yoto_hub import db, feeds, sync  # noqa: E402

RSS = b"""<?xml version="1.0"?>
<rss xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
<title>Test Cast</title><itunes:author>Someone</itunes:author>
<itunes:image href="https://img.example/a.png"/>
%s
</channel></rss>"""


def item(n: int) -> bytes:
    return (
        f"<item><title>Ep {n}</title><guid>g{n}</guid>"
        f"<pubDate>Mon, {n:02d} Jan 2024 10:00:00 +0000</pubDate>"
        f"<itunes:duration>{n}:30</itunes:duration>"
        f'<enclosure url="https://cdn.example/{n}.mp3?x=1" type="audio/mpeg" length="{n * 1000}"/></item>'
    ).encode()


def feed(n: int) -> bytes:
    return RSS % b"".join(item(i) for i in range(n, 0, -1))


def test_parse_duration():
    assert feeds.parse_duration("1:02:03") == 3723
    assert feeds.parse_duration("75") == 75
    assert feeds.parse_duration("12.5") == 12
    assert feeds.parse_duration("abc") == 0
    assert feeds.parse_duration(None) == 0


def test_parse_feed_and_volumes():
    f = feeds.parse_feed(feed(25))
    assert f.title == "Test Cast" and f.image_url == "https://img.example/a.png"
    assert len(f.episodes) == 25
    pid = db.execute("INSERT INTO podcasts (feed_url, volume_size, latest_size) VALUES ('u', 10, 5)")
    assert feeds.store_feed(pid, f)["added"] == 25
    p = db.row("SELECT * FROM podcasts WHERE id = ?", (pid,))
    vols = sync.plan(p, sync.episodes_for(pid))
    assert [v["idx"] for v in vols] == [0, 1, 2, 3]
    assert [len(v["episodes"]) for v in vols] == [5, 10, 10, 5]
    # volume 1 starts with the oldest episode; Latest is newest-first
    assert vols[1]["episodes"][0]["title"] == "Ep 1"
    assert vols[0]["episodes"][0]["title"] == "Ep 25"
    body = sync.card_body(p, vols[1])
    ch = body["content"]["chapters"][0]
    assert ch["tracks"][0]["type"] == "stream"
    assert ch["tracks"][0]["trackUrl"].startswith("https://yoto.example/m/")
    assert ch["tracks"][0]["trackUrl"].endswith(".mp3")
    assert ch["overlayLabel"] == "1" and ch["duration"] == 90
    assert "cardId" not in body
    assert sync.body_hash(body) == sync.body_hash(sync.card_body(p, vols[1], "abc12"))


def test_refetch_keeps_dropped_episodes_and_tokens():
    pid = db.execute("INSERT INTO podcasts (feed_url) VALUES ('u2')")
    feeds.store_feed(pid, feeds.parse_feed(feed(30)))
    tokens = {r["guid"]: r["token"] for r in db.rows("SELECT guid, token FROM episodes WHERE podcast_id = ?", (pid,))}
    # publisher trims the feed to the newest 20 and adds one
    trimmed = RSS % b"".join(item(i) for i in range(31, 11, -1))
    counts = feeds.store_feed(pid, feeds.parse_feed(trimmed))
    assert counts["added"] == 1
    eps = db.rows("SELECT guid, token FROM episodes WHERE podcast_id = ?", (pid,))
    assert len(eps) == 31
    assert all(tokens[e["guid"]] == e["token"] for e in eps if e["guid"] in tokens)


def _ep(title, ts, season=None, img=""):
    return {"title": title, "pub_date": ts, "season": season, "image_url": img}


def test_seasons_from_title_prefix():
    eps = [_ep("Autumn: Chapter 1 - A", 1_756_684_800, img="a1"), _ep("Autumn: Chapter 2 - B", 1_757_000_000, img="a2"),
           _ep("Winter: Chapter 1 - C", 1_764_288_000, img="w1"), _ep("Winter Special - D", 1_764_547_200),
           _ep("Winter: Chapter 2 - E", 1_764_806_400), _ep("Autumn: Chapter 1 - F", 1_788_220_800, img="a3")]
    got = sync.seasons(eps)
    assert [g["label"] for g in got] == ["Autumn 2025", "Winter 2025", "Autumn 2026"]
    assert [len(g["episodes"]) for g in got] == [2, 3, 1]
    assert [g["art_url"] for g in got] == ["a1", "w1", "a3"]


def test_seasons_numbered_and_fallback():
    got = sync.seasons([_ep("x", 1, 1), _ep("y", 2, 1), _ep("z", 3, 2)])
    assert [(g["label"], len(g["episodes"])) for g in got] == [("Season 1", 2), ("Season 2", 1)]
    # per-episode prefixes are not seasons
    assert sync.seasons([_ep(f"Ep {n}: t", n) for n in range(10)]) is None


def test_season_plan_titles():
    pid = db.execute("INSERT INTO podcasts (feed_url, title, split_mode, latest_size) VALUES ('u3', 'G', 'season', 0)")
    p = db.row("SELECT * FROM podcasts WHERE id = ?", (pid,))
    eps = [_ep("Spring: Chapter 1 - a", 1_772_000_000, img="s"), _ep("Spring: Chapter 2 - b", 1_772_600_000),
           _ep("Summer: Chapter 1 - c", 1_779_900_000, img="u")]
    for n, e in enumerate(eps):
        e.update(id=n, token=f"t{n}", enclosure_type="audio/mpeg", enclosure_url="https://x/a.mp3",
                 duration=60, length=1, cache_size=0)
    vols = sync.plan(p, eps)
    assert [v["title"] for v in vols] == ["G · Spring 2026", "G · Summer 2026"]
    body = sync.card_body(p, {**vols[0], "cover_url": "https://c", "icon_ref": "yoto:#i"})
    assert body["metadata"]["cover"]["imageL"] == "https://c"
    assert body["content"]["chapters"][0]["display"]["icon16x16"] == "yoto:#i"


def test_public_url_defaults_to_app_url(monkeypatch):
    import importlib
    from yoto_hub import config
    monkeypatch.setenv("APP_BASE_URL", "https://hub.example/")
    monkeypatch.delenv("PUBLIC_BASE_URL")
    c = importlib.reload(config)
    assert c.PUBLIC_BASE_URL == "https://hub.example"
    assert c.YOTO_REDIRECT_URI == "https://hub.example/auth/callback"
    monkeypatch.undo()
    importlib.reload(config)


def test_migration_adds_columns():
    import sqlite3
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE podcasts (id INTEGER PRIMARY KEY)")
    c.execute("CREATE TABLE episodes (id INTEGER PRIMARY KEY)")
    db._migrate(c)
    db._migrate(c)  # idempotent
    assert "split_mode" in [r[1] for r in c.execute("PRAGMA table_info(podcasts)")]
    assert {"season", "image_url"} <= {r[1] for r in c.execute("PRAGMA table_info(episodes)")}


def test_sections_by_rules():
    rules = sync.parse_rules("^Advent => Advent {year}\n^Day \\d+:|Summer Camp => Summer Camp {year}\n* => Main {school_year}")
    eps = [_ep("A is for X", 1_756_684_800), _ep("Advent: Day 1", 1_764_547_200, img="jt"),
           _ep("B is for Y", 1_768_000_000), _ep("Summer Camp Announcement", 1_774_224_000, img="logo"),
           _ep("Day 1: Tents", 1_774_656_000, img="hw"), _ep("Day 2: Hike", 1_774_742_400, img="hw2"),
           _ep("A is for Z", 1_788_220_800)]
    got = sync.sections(eps, rules, "logo")
    assert [(g["label"], len(g["episodes"])) for g in got] == [
        ("Main 2025–26", 2), ("Advent 2025", 1), ("Summer Camp 2026", 3), ("Main 2026–27", 1)]
    assert got[2]["art_url"] == "hw"
    assert sync.parse_rules(sync.rules_text(rules)) == rules
    import pytest
    with pytest.raises(ValueError):
        sync.parse_rules("(unclosed => x")
    with pytest.raises(ValueError):
        sync.parse_rules("no arrow here")


def test_shared_artwork_gets_labelled_covers(monkeypatch):
    from PIL import Image

    uploads, fetched = [], []

    async def fetch(url):
        fetched.append(url)
        colour = {"show": "white", "autumn": "orange"}.get(url.split("/")[-1][:-4], "green")
        return Image.new("RGB", (300, 300), colour)

    async def upload(data, mime, kind):
        uploads.append(Image.open(io.BytesIO(data)).size)
        return {"mediaUrl": f"https://covers.example/{len(uploads)}"}

    monkeypatch.setattr(sync, "_fetch_image", fetch)
    monkeypatch.setattr(sync.yoto, "upload_cover", upload)
    p = {"image_url": "https://example.com/show.jpg"}

    def vols():
        return [
            {"idx": 1, "label": "Vol 1", "art_url": ""},
            {"idx": 2, "label": "A–Z 2025–26", "art_url": ""},
            {"idx": 3, "label": "Autumn", "art_url": "https://example.com/autumn.jpg"},
            {"idx": 4, "label": "第一巻", "art_url": ""},
            {"idx": 5, "label": "Advent 2025", "art_url": "https://example.com/advent-1.jpg"},
            {"idx": 6, "label": "Advent 2026", "art_url": "https://example.com/advent-2.jpg"},
        ]

    first, again = vols(), vols()
    asyncio.run(sync.label_shared_covers(p, first))
    asyncio.run(sync.label_shared_covers(p, again))
    assert first[0]["cover_url"] != first[1]["cover_url"]
    assert "cover_url" not in first[2]  # its own artwork already tells it apart
    assert "cover_url" not in first[3]  # the bundled font can't draw it
    assert [v.get("cover_url") for v in again] == [v.get("cover_url") for v in first]
    # the same picture saved under two addresses still needs telling apart
    assert first[4]["cover_url"] != first[5]["cover_url"]
    assert uploads == [(1000, 1000)] * 4 and len(fetched) == 4
