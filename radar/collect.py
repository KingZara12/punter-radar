"""Daily crawl: read known channels, store new posts, extract picks/codes, discover new channels."""
import csv
import re
from datetime import datetime, timedelta, timezone
from . import telegram, codes, http
from .config import (SEEDS_CSV, BETTING_KEYWORDS, SCAM_KEYWORDS, OFFTOPIC_KEYWORDS,
                     MAX_NEW_CHANNELS_PER_RUN, PAGES_PER_CHANNEL)
from .extract import extract_picks, FixtureIndex
from .timeutil import iso

DIRECTORY_KEYWORDS = [
    "football tips", "betting tips", "football predictions", "soccer tips", "free tips", "tipster",
    "sure odds", "bet9ja", "sportybet", "booking code", "pronostic", "pronos", "pronosticos", "apuestas",
    "palpites", "apostas", "pronostici", "scommesse", "wetten tipps", "tahmin", "iddaa", "прогнозы",
    "ставки на спорт", "توقعات", "prediksi bola", "betting kenya", "betting ghana", "betting nigeria",
]


def load_seeds(con):
    with open(SEEDS_CSV, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            con.execute("""INSERT OR IGNORE INTO channels(username,title,members,language,found_via,status)
                           VALUES (?,?,?,?,?,?)""",
                        (r["username"].lower(), r["title"], int(r["members"] or 0), r["language"],
                         r["found_via"], "candidate" if r["status"] == "active" else r["status"]))
    con.commit()


def classify(page: telegram.ChannelPage) -> str:
    blob = " ".join([page.title, page.description] + [p.text for p in page.posts[:30]]).lower()
    head = f"{page.title} {page.description}".lower()
    if any(k in head for k in SCAM_KEYWORDS) or sum(blob.count(k) for k in SCAM_KEYWORDS) >= 3:
        return "scam_risk"
    bet_hits = sum(1 for k in BETTING_KEYWORDS if k in blob)
    off_hits = sum(1 for k in OFFTOPIC_KEYWORDS if k in head)
    if off_hits and bet_hits < 4:
        return "offtopic"
    return "active" if bet_hits >= 2 else "offtopic"


def process_channel(con, username: str, index: FixtureIndex, pages: int) -> set[str]:
    row = con.execute("SELECT * FROM channels WHERE username=?", (username,)).fetchone()
    page = telegram.fetch(username, pages=pages)
    now = iso()
    if page is None:
        con.execute("UPDATE channels SET last_checked=? WHERE username=?", (now, username))
        return set()
    if not page.is_public_channel:
        con.execute("UPDATE channels SET status=?, last_checked=? WHERE username=?",
                    ("dead" if not page.exists else "private", now, username))
        return set()

    status = row["status"] if row and row["status"] == "scam_risk" else classify(page)
    con.execute("""UPDATE channels SET title=?, description=?, members=?, status=?, last_checked=? WHERE username=?""",
                (page.title, page.description[:500], page.members, status, now, username))
    if status not in ("active", "scam_risk"):
        return set()

    last_id = row["last_post_id"] if row else 0
    if not last_id and pages < 2 and page.posts:   # first visit: grab a bit more history
        more = telegram.fetch(username, pages=2)
        page = more or page
    new_posts = [p for p in page.posts if p.post_id > (last_id or 0)]
    for p in new_posts:
        con.execute("INSERT OR IGNORE INTO posts(channel,post_id,posted_at,text) VALUES (?,?,?,?)",
                    (username, p.post_id, p.posted_at, p.text))
        for pk in extract_picks(p.text, index, p.posted_at):
            con.execute("""INSERT OR IGNORE INTO picks(source_type,source,ref,fixture_id,market,selection,odds,posted_at)
                           VALUES ('telegram',?,?,?,?,?,?,?)""",
                        (username, str(p.post_id), pk["fixture_id"], pk["market"], pk["selection"], pk["odds"], p.posted_at))
        for bookie, code in codes.find_codes(p.text):
            con.execute("INSERT OR IGNORE INTO codes(bookie,code,channel,post_id,posted_at) VALUES (?,?,?,?,?)",
                        (bookie, code, username, p.post_id, p.posted_at))
    if page.posts:
        con.execute("UPDATE channels SET last_post_id=? WHERE username=?",
                    (max(p.post_id for p in page.posts), username))
    con.commit()
    # only spread discovery from betting channels (scam channels link to more scams)
    return page.linked_usernames if status == "active" else set()


def decode_codes(con, index: FixtureIndex) -> int:
    n = 0
    for c in con.execute("SELECT * FROM codes WHERE decoded=0").fetchall():
        decoder = codes.DECODERS.get(c["bookie"])
        legs = decoder(c["code"]) if decoder else []
        for leg in legs:
            fx, swapped = index.match(leg["home"], leg["away"])
            if not fx:
                continue
            con.execute("""INSERT OR IGNORE INTO picks(source_type,source,ref,fixture_id,market,selection,odds,posted_at)
                           VALUES ('telegram',?,?,?,?,?,?,?)""",
                        (c["channel"], f"{c['bookie']}:{c['code']}", fx["fixture_id"], leg["market"],
                         leg["selection"], leg["odds"], c["posted_at"]))
            n += 1
        con.execute("UPDATE codes SET decoded=? WHERE bookie=? AND code=? AND channel=?",
                    (1 if legs else -1, c["bookie"], c["code"], c["channel"]))
        con.commit()
    return n


def discover_from_directory(con) -> int:
    """Pull more candidates from telegramchannels.me keyword searches (all languages)."""
    n = 0
    for kw in DIRECTORY_KEYWORDS:
        for pg in (1, 2, 3):
            html = http.get(f"https://telegramchannels.me/search?type=channel&search={kw}&page={pg}")
            if not html:
                break
            slugs = set(re.findall(r"telegramchannels\.me/channels/([A-Za-z][A-Za-z0-9_]{3,31})", html))
            for s in slugs:
                cur = con.execute("INSERT OR IGNORE INTO channels(username,found_via) VALUES (?,?)",
                                  (s.lower(), f"directory:{kw}"))
                n += cur.rowcount
    con.commit()
    return n


def run(con, fixtures: list[dict]):
    load_seeds(con)
    index = FixtureIndex(fixtures)
    known = [r["username"] for r in con.execute(
        "SELECT username FROM channels WHERE status IN ('active','scam_risk') ORDER BY members DESC")]
    candidates = [r["username"] for r in con.execute(
        "SELECT username FROM channels WHERE status='candidate' ORDER BY first_seen LIMIT ?",
        (MAX_NEW_CHANNELS_PER_RUN,))]
    print(f"Reading {len(known)} known channels + {len(candidates)} new candidates")
    discovered: set[str] = set()
    for i, u in enumerate(known + candidates, 1):
        discovered |= process_channel(con, u, index, PAGES_PER_CHANNEL)
        if i % 50 == 0:
            print(f"  {i} channels read")
    added = 0
    for u in discovered:
        added += con.execute("INSERT OR IGNORE INTO channels(username,found_via) VALUES (?,?)",
                             (u, "snowball")).rowcount
    con.commit()
    print(f"Discovered {added} new candidate channels via links/forwards")
    print(f"Decoded {decode_codes(con, index)} legs from booking codes")
    print(f"Re-read recent posts with the current reader: {reparse_recent(con, index)} picks")


def reparse_recent(con, index: FixtureIndex, days: int = 7) -> int:
    """Re-read recent posts with the current reader, so reader fixes also correct recent picks.
    Keeps each pick's original capture time, so the 'seen before kickoff' rule still holds."""
    since = iso(datetime.now(timezone.utc) - timedelta(days=days))
    posts = con.execute("""SELECT p.channel, p.post_id, p.posted_at, p.text, p.captured_at FROM posts p
                           JOIN channels c ON c.username=p.channel
                           WHERE c.status='active' AND p.posted_at >= ?""", (since,)).fetchall()
    n = 0
    for p in posts:
        con.execute("DELETE FROM picks WHERE source_type='telegram' AND source=? AND ref=?",
                    (p["channel"], str(p["post_id"])))
        for pk in extract_picks(p["text"], index, p["posted_at"]):
            n += con.execute("""INSERT OR IGNORE INTO picks(source_type,source,ref,fixture_id,market,selection,odds,
                                posted_at,captured_at) VALUES ('telegram',?,?,?,?,?,?,?,?)""",
                             (p["channel"], str(p["post_id"]), pk["fixture_id"], pk["market"], pk["selection"],
                              pk["odds"], p["posted_at"], p["captured_at"])).rowcount
    con.commit()
    return n
