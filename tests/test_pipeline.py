"""Offline tests: run with `python -m pytest -q` (no network needed)."""
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from radar import telegram, codes, rank, db, report, config
from radar.extract import extract_picks, FixtureIndex, parse_market, split_teams
from radar.timeutil import iso

NOW = datetime.now(timezone.utc)
KO = iso(NOW + timedelta(hours=5))
FIXTURES = [
    {"fixture_id": "espn:1", "league": "eng.1", "kickoff": KO, "home": "Arsenal", "away": "Chelsea",
     "home_goals": None, "away_goals": None, "finished": 0},
    {"fixture_id": "espn:2", "league": "ita.1", "kickoff": KO, "home": "Napoli", "away": "Lazio",
     "home_goals": None, "away_goals": None, "finished": 0},
    {"fixture_id": "espn:3", "league": "esp.1", "kickoff": KO, "home": "Real Madrid", "away": "Getafe",
     "home_goals": None, "away_goals": None, "finished": 0},
    {"fixture_id": "espn:4", "league": "eng.1", "kickoff": KO, "home": "Manchester United", "away": "Tottenham Hotspur",
     "home_goals": None, "away_goals": None, "finished": 0},
    {"fixture_id": "espn:5", "league": "tur.1", "kickoff": KO, "home": "Galatasaray", "away": "Fenerbahçe",
     "home_goals": None, "away_goals": None, "finished": 0},
    {"fixture_id": "espn:6", "league": "fra.1", "kickoff": KO, "home": "Paris Saint-Germain", "away": "Lyon",
     "home_goals": None, "away_goals": None, "finished": 0},
]
IDX = FixtureIndex(FIXTURES)


def picks(text):
    return {(p["fixture_id"], p["market"], p["selection"]) for p in extract_picks(text, IDX, iso(NOW))}


def test_english_formats():
    t = "🔥 TODAY'S SLIP 🔥\nArsenal vs Chelsea - Over 2.5 @1.65\n⚽ Napoli v Lazio\n👉 GG\n15:00 Real Madrid - Getafe: 1"
    assert picks(t) == {("espn:1", "OU", "over 2.5"), ("espn:2", "BTTS", "yes"), ("espn:3", "1X2", "home")}


def test_aliases_and_reversed_order():
    assert ("espn:4", "1X2", "home") in picks("Man Utd vs Spurs\nMan Utd win")
    # teams written reversed: "1" means the first-named team (Tottenham) = away
    assert ("espn:4", "1X2", "away") in picks("Spurs vs Man United: 1")


def test_other_languages():
    assert ("espn:5", "BTTS", "yes") in picks("Galatasaray - Fenerbahce KG Var")
    assert ("espn:6", "DC", "1X") in picks("PSG x Lyon ➜ 1X (1.30)")
    assert ("espn:6", "OU", "over 1.5") in picks("Ligue 1: PSG - Lyon\nPlus de 1,5 buts")
    assert ("espn:3", "OU", "under 3.5") in picks("Real Madrid vs Getafe | Menos de 3.5")


def test_noise_ignored():
    assert picks("Join VIP now!! 100% sure. Contact @admin") == set()
    assert picks("Liverpool vs Everton - Over 2.5") == set()   # not a real fixture in the window


def test_odds_parsed():
    out = extract_picks("Arsenal vs Chelsea - Over 2.5 @1.65", IDX, iso(NOW))
    assert out[0]["odds"] == 1.65


def test_split_teams_rejects_scores():
    assert split_teams("Final score 2 - 1") is None


TG_HTML = """
<div class="tgme_channel_info_header_title"><span>Mega Tips NG</span></div>
<div class="tgme_channel_info_description">Free football tips daily. Sportybet codes. Join @bigoddsng</div>
<div class="tgme_channel_info_counter"><span class="counter_value">12.4K</span><span class="counter_type">subscribers</span></div>
<div class="tgme_widget_message" data-post="megatipsng/101">
  <div class="tgme_widget_message_text">Arsenal vs Chelsea - Over 2.5<br>Sportybet code: BC7XK2</div>
  <a class="tgme_widget_message_date"><time datetime="2026-12-16T08:00:00+00:00"></time></a>
</div>
<div class="tgme_widget_message" data-post="megatipsng/102">
  <a class="tgme_widget_message_forwarded_from_name" href="https://t.me/surewinners/55">Sure Winners</a>
  <div class="tgme_widget_message_text">Napoli v Lazio GG. More at <a href="https://t.me/pronoking">t.me/pronoking</a></div>
  <a class="tgme_widget_message_date"><time datetime="2026-12-16T09:00:00+00:00"></time></a>
</div>"""


def test_telegram_parse_and_discovery():
    page = telegram.parse_page("megatipsng", TG_HTML)
    assert page.title == "Mega Tips NG" and page.members == 12400
    assert [p.post_id for p in page.posts] == [101, 102]
    assert page.posts[0].posted_at == "2026-12-16T08:00:00Z"
    assert {"bigoddsng", "surewinners", "pronoking"} <= page.linked_usernames


def test_codes():
    found = codes.find_codes("Sportybet code: BC7XK2\nBet9ja booking 3RTYU9Q\nOdds 2.50 TOTAL")
    assert ("sportybet", "BC7XK2") in found and ("bet9ja", "3RTYU9Q") in found
    assert not any(c == "TOTAL" for _, c in found)


def test_settlement():
    assert rank.settle_one("OU", "over 2.5", 2, 1) == "win"
    assert rank.settle_one("OU", "under 2.5", 2, 1) == "loss"
    assert rank.settle_one("BTTS", "yes", 1, 0) == "loss"
    assert rank.settle_one("DC", "X2", 1, 1) == "win"
    assert rank.settle_one("DNB", "home", 0, 0) == "void"
    assert rank.settle_one("1X2", "draw", 2, 2) == "win"


def test_end_to_end_report():
    tmp = tempfile.mkdtemp()
    config.DOCS_DIR = report.DOCS_DIR = tmp
    con = db.connect(os.path.join(tmp, "t.db"))
    for fx in FIXTURES:
        con.execute("INSERT INTO fixtures VALUES (:fixture_id,:league,:kickoff,:home,:away,:home_goals,:away_goals,:finished)", fx)
    for u in ("a", "b", "c", "scammer"):
        con.execute("INSERT INTO channels(username,status) VALUES (?,?)", (u, "scam_risk" if u == "scammer" else "active"))
    for u in ("a", "b", "c", "scammer"):
        for pk in extract_picks("Arsenal vs Chelsea - Over 2.5 @1.70", IDX, iso(NOW)):
            con.execute("INSERT INTO picks(source_type,source,ref,fixture_id,market,selection,odds,posted_at) VALUES ('telegram',?,?,?,?,?,?,?)",
                        (u, "1", pk["fixture_id"], pk["market"], pk["selection"], pk["odds"], iso(NOW)))
    con.commit()
    by_sel, by_game = rank.consensus(con)
    assert by_sel[0]["match"] == "Arsenal vs Chelsea" and by_sel[0]["n_channels"] == 3   # scammer excluded
    report.build(con)
    assert "Arsenal vs Chelsea" in open(os.path.join(tmp, "index.html"), encoding="utf-8").read()


def test_site_table_reader():
    from radar.sites import scrape_generic, TeamLookup
    html = """<table>
      <tr><td>20:00</td><td><a>Arsenal</a></td><td><a>Chelsea</a></td><td>45 30 25</td><td class=pred>Over 2.5</td></tr>
      <tr><td>18:30</td><td>Napoli - Lazio</td><td>BTTS Yes</td></tr>
      <tr><td>Some ad row</td></tr></table>"""
    got = {(p["fixture_id"], p["market"], p["selection"]) for p in scrape_generic(html, TeamLookup(FIXTURES), IDX)}
    assert got == {("espn:1", "OU", "over 2.5"), ("espn:2", "BTTS", "yes")}


def test_real_world_slip():
    t = """🇳🇬 SATURDAY BANKER SLIP 🇳🇬
1️⃣ Arsenal vs Chelsea ➡️ Over 1.5
2️⃣ Real Madrid vs Getafe ➡️ Home Win
3️⃣ Napoli vs Lazio ➡️ X2
Total odds: 4.20
SportyBet code: 7HG4KL"""
    assert picks(t) == {("espn:1", "OU", "over 1.5"), ("espn:3", "1X2", "home"), ("espn:2", "DC", "X2")}
