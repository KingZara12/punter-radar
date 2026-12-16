"""SQLite storage. The database file is committed back to the repo by the daily workflow."""
import sqlite3
import os
from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS channels (
    username TEXT PRIMARY KEY,
    title TEXT, description TEXT, members INTEGER, language TEXT,
    found_via TEXT, status TEXT DEFAULT 'candidate',   -- candidate|active|scam_risk|offtopic|dead|private
    first_seen TEXT DEFAULT (datetime('now')), last_checked TEXT, last_post_id INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS posts (
    channel TEXT, post_id INTEGER, posted_at TEXT, text TEXT,
    captured_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (channel, post_id)
);
CREATE TABLE IF NOT EXISTS fixtures (
    fixture_id TEXT PRIMARY KEY, league TEXT, kickoff TEXT,
    home TEXT, away TEXT, home_goals INTEGER, away_goals INTEGER, finished INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT,          -- telegram|code|site
    source TEXT,               -- channel username / site name / bookie
    ref TEXT,                  -- post id / code / url
    fixture_id TEXT, market TEXT, selection TEXT, odds REAL,
    posted_at TEXT, captured_at TEXT DEFAULT (datetime('now')),
    result TEXT,               -- win|loss|void|NULL (unsettled)
    UNIQUE (source_type, source, fixture_id, market, selection)
);
CREATE TABLE IF NOT EXISTS codes (
    bookie TEXT, code TEXT, channel TEXT, post_id INTEGER, posted_at TEXT,
    decoded INTEGER DEFAULT 0,
    PRIMARY KEY (bookie, code, channel)
);
CREATE TABLE IF NOT EXISTS sites (
    name TEXT PRIMARY KEY, url TEXT, language TEXT, type TEXT,
    verified_tipster_records TEXT, notes TEXT, status TEXT, last_checked TEXT
);
CREATE INDEX IF NOT EXISTS idx_picks_fixture ON picks(fixture_id);
CREATE INDEX IF NOT EXISTS idx_fixtures_kickoff ON fixtures(kickoff);
"""


def connect(path: str = DB_PATH) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con
