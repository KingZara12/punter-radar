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


def test_codes_ignore_words_and_promos():
    t = "Use promo code HUGO500 on 1XBET\nBOOKING CODE below\nDIGITAIN\nCorrect score 3X18X"
    assert codes.find_codes(t) == []
    assert ("bet9ja", "65Z6L5V") in codes.find_codes("Bet9ja: 65Z6L5V")


def test_site_skips_percentages():
    from radar.sites import scrape_generic, TeamLookup
    html = "<table><tr><td>Arsenal</td><td>Chelsea</td><td>45</td><td>12</td><td>43</td><td>2-1</td></tr></table>"
    assert scrape_generic(html, TeamLookup(FIXTURES), IDX) == []


def test_slips_build(monkeypatch):
    from radar import slips, http as h
    tmp = tempfile.mkdtemp()
    con = db.connect(os.path.join(tmp, "s.db"))
    for fx in FIXTURES:
        con.execute("INSERT INTO fixtures VALUES (:fixture_id,:league,:kickoff,:home,:away,:home_goals,:away_goals,:finished)", fx)
    for u in ("a", "b", "c"):
        con.execute("INSERT INTO channels(username,status) VALUES (?, 'active')", (u,))
        for txt in ("Arsenal vs Chelsea - Over 2.5", "Napoli v Lazio - GG", "Real Madrid vs Getafe: 1"):
            for pk in extract_picks(txt, IDX, iso(NOW)):
                con.execute("INSERT INTO picks(source_type,source,ref,fixture_id,market,selection,odds,posted_at) VALUES ('telegram',?,?,?,?,?,?,?)",
                            (u, "1", pk["fixture_id"], pk["market"], pk["selection"], pk["odds"], iso(NOW)))
    con.commit()
    ko_ms = int(datetime.fromisoformat(KO.replace("Z", "+00:00")).timestamp() * 1000)
    ev = lambda eid, h_, a_: {"eventId": eid, "homeTeamName": h_, "awayTeamName": a_, "estimateStartTime": ko_ms, "markets": [
        {"id": "1", "outcomes": [{"id": "1", "odds": "1.35", "isActive": 1}, {"id": "2", "odds": "4"}, {"id": "3", "odds": "7"}]},
        {"id": "18", "specifier": "total=2.5", "outcomes": [{"id": "12", "odds": "1.55", "isActive": 1}, {"id": "13", "odds": "2.4", "isActive": 1}]},
        {"id": "29", "outcomes": [{"id": "74", "odds": "1.70", "isActive": 1}, {"id": "76", "odds": "2.0", "isActive": 1}]}]}
    events = {"bizCode": 10000, "data": {"tournaments": [{"name": "X", "categoryName": "Y", "events": [
        ev("sr:match:1", "Arsenal FC", "Chelsea FC"), ev("sr:match:2", "SSC Napoli", "SS Lazio"), ev("sr:match:3", "Real Madrid", "Getafe CF")]}]}}
    sent = []

    def fake_get(url, **kw):
        if "pcUpcomingEvents" in url:
            return events if "pageNum=1&" in url else {"data": {"tournaments": []}}
        if "/orders/share/" in url:
            return {"data": {"outcomes": [1] * len(sent[-1]["selections"])}}
    def fake_post(url, body, **kw):
        sent.append(body)
        return 200, {"bizCode": 10000, "data": {"shareCode": f"ABC{len(sent)}"}}
    monkeypatch.setattr(h, "get", fake_get)
    monkeypatch.setattr(h, "post_json", fake_post)
    made = slips.build(con, min_lead_minutes=0)
    names = {m["slip"]: m for m in made}
    assert names["most"]["code"] and len(names["most"]["legs"]) == 3
    singles = [names[k]["legs"][0]["match"] for k in ("single1", "single2", "single3")]
    assert len(set(singles)) == 3 and len(names["double"]["legs"]) == 2 and len(names["treble"]["legs"]) == 3
    assert names["banker"]["legs"][0]["match"] in ("Real Madrid vs Getafe", "Arsenal vs Chelsea")
    assert all(l["odds"] <= 1.60 for l in names["banker"]["legs"])
    assert {s["outcomeId"] for s in sent[0]["selections"]} <= {"1", "12", "74"}
    report.DOCS_DIR = tmp
    report.build(con)
    assert "ABC" in open(os.path.join(tmp, "index.html"), encoding="utf-8").read()


def test_bet9ja_mapping():
    from radar.codes import _bet9ja_market
    assert _bet9ja_market("S_1X21_11", "1X2 1UP", "1", "a", "b") == ("1X2", "home")
    assert _bet9ja_market("S_GGNG_GG", "GG/NG", "GG", "a", "b") == ("BTTS", "yes")
    assert _bet9ja_market("S_DC_1X", "Double Chance", "1X", "a", "b") == ("DC", "1X")


def test_slip_results(monkeypatch):
    from radar import slips
    import json as _j
    tmp = tempfile.mkdtemp()
    con = db.connect(os.path.join(tmp, "r.db"))
    done = dict(FIXTURES[0], home_goals=3, away_goals=1, finished=1)       # Arsenal 3-1 Chelsea
    lost = dict(FIXTURES[1], home_goals=0, away_goals=0, finished=1)       # Napoli 0-0 Lazio
    for fx in (done, lost, FIXTURES[2]):
        con.execute("INSERT INTO fixtures VALUES (:fixture_id,:league,:kickoff,:home,:away,:home_goals,:away_goals,:finished)", fx)
    con.execute("CREATE TABLE slips (made_at TEXT, slip TEXT, title TEXT, code TEXT, total_odds REAL, legs TEXT, note TEXT)")
    legA = {"fixture_id": "espn:1", "match": "Arsenal vs Chelsea", "kickoff": KO, "market": "OU", "selection": "over 2.5", "odds": 1.5, "sources": 3, "proven": 0}
    legB = {"match": "Napoli vs Lazio", "kickoff": KO, "market": "BTTS", "selection": "yes", "odds": 1.7, "sources": 2, "proven": 0}
    legC = {"fixture_id": "espn:3", "match": "Real Madrid vs Getafe", "kickoff": KO, "market": "1X2", "selection": "home", "odds": 1.3, "sources": 2, "proven": 0}
    con.execute("INSERT INTO slips VALUES (?,?,?,?,?,?,?)", (iso(NOW), "banker", "Bankers", "AAA", 1.5, _j.dumps([legA]), "ok"))
    con.execute("INSERT INTO slips VALUES (?,?,?,?,?,?,?)", (iso(NOW), "most", "Most picked", "BBB", 2.55, _j.dumps([legA, legB]), "ok"))
    con.execute("INSERT INTO slips VALUES (?,?,?,?,?,?,?)", (iso(NOW), "value", "Value", "CCC", 1.3, _j.dumps([legC]), "ok"))
    con.commit()
    h = {x["slip"]: x for x in slips.history(con)}
    assert h["banker"]["result"] == "won" and h["banker"]["legs"][0]["score"] == "3-1"
    assert h["most"]["result"] == "lost" and h["most"]["legs_won"] == 1          # found by name, no fixture_id
    assert h["value"]["result"] == "pending"
    rec = {r["slip"]: r for r in slips.record(list(h.values()))}
    assert rec["banker"]["profit"] == 500 and rec["most"]["profit"] == -1000
    report.DOCS_DIR = tmp
    report.build(con)
    page = open(os.path.join(tmp, "index.html"), encoding="utf-8").read()
    assert "Slip track record" in page and "WON" in page and "LOST" in page


def test_misreads_fixed():
    # the real kappara line that was read as "draw"
    assert picks("17.12.26 23:00 Real Madrid – Getafe 2-0 — Real Madrid Draw No Bet (0 Handicap) @1.46") == \
        {("espn:3", "DNB", "home")}
    assert picks("17.12.26 21:00 Arsenal – Chelsea 1-1 — Away Team to Score @1.29") == set()
    assert picks("Arsenal – Chelsea 3-0 — Arsenal to Win & Under 5.5 Goals — Yes @1.49") == set()
    assert picks("Arsenal – Chelsea — Chelsea +2.5 Handicap @1.37") == set()
    assert picks("Arsenal – Chelsea — Chelsea Team Total Over 1.5 Goals @1.37") == set()
    assert picks("Napoli - Lazio 1/2 & 2/1") == set()
    assert picks("Arsenal – Chelsea: Yellow Cards Over 4.5\\nReal Madrid vs Getafe: 1") == {("espn:3", "1X2", "home")}
    assert picks("Arsenal – Chelsea 1-1 — Both Teams to Score — Yes @1.47") == {("espn:1", "BTTS", "yes")}
    assert picks("Arsenal – Chelsea 1-2 — Under 3.5 Goals 1.34") == {("espn:1", "OU", "under 3.5")}


def test_misreads_fixed_2():
    assert picks("21:00 Uhr Arsenal vs Chelsea Pick: Arsenal oder X @ 1,95") == {("espn:1", "DC", "1X")}
    assert picks("10.12.26 Napoli – Lazio 2-0 — 1X (Napoli or Draw) 1.39") == {("espn:2", "DC", "1X")}
    assert picks("16.12.26 23:00 Real Madrid - Getafe 1-3 Win and Under 5.5 Goals — Getafe: Yes 1.38") == set()
    assert picks("16.12.26 23:00 Real Madrid - Getafe 0-2 F2(0) 1.40") == {("espn:3", "DNB", "away")}
    assert picks("🏆 Conference League Arsenal - Chelsea\\n🏆\\nOverall odds\\nx\\n1") == set()


def test_asian_whole_lines_skipped():
    assert picks("16.12.26 22:30 Arsenal - Chelsea 2-1 Over 2 Goals 1.44") == set()
    assert picks("Arsenal - Chelsea | Over 2.5 | 1.6") == {("espn:1", "OU", "over 2.5")}


def test_evidence_shows_source_line():
    from radar import slips
    tmp = tempfile.mkdtemp()
    con = db.connect(os.path.join(tmp, "e.db"))
    for fx in FIXTURES:
        con.execute("INSERT INTO fixtures VALUES (:fixture_id,:league,:kickoff,:home,:away,:home_goals,:away_goals,:finished)", fx)
    text = "Today's tips\nArsenal vs Chelsea - Over 2.5 @1.65\nNapoli v Lazio - GG"
    con.execute("INSERT INTO posts(channel,post_id,posted_at,text) VALUES ('tipsterx', 77, ?, ?)", (iso(NOW), text))
    for pk in extract_picks(text, IDX, iso(NOW)):
        con.execute("INSERT INTO picks(source_type,source,ref,fixture_id,market,selection,odds,posted_at) VALUES ('telegram','tipsterx','77',?,?,?,?,?)",
                    (pk["fixture_id"], pk["market"], pk["selection"], pk["odds"], iso(NOW)))
    ev = slips.evidence(con, "espn:1", "OU", "over 2.5")
    assert ev[0]["line"].startswith("Arsenal vs Chelsea - Over 2.5") and ev[0]["link"] == "https://t.me/tipsterx/77"


def test_fulltime_result_next_line():
    assert picks("⚽️\nArsenal - Chelsea\n♦️\nFullTimeResult 1") == {("espn:1", "1X2", "home")}
