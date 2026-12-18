"""Daily SportyBet slips built from the consensus, each turned into a real booking code.

A booking code is just a shareable betslip: no account, no stake, no bet placed.
You load the code in the SportyBet app and decide yourself whether to bet.

Slips (each leg is one match; a match never appears twice in a slip):
  proven     picks backed by tipsters with a verified record (empty for the first weeks)
  banker     strongest agreement, short odds (<= 1.60), up to 4 legs
  most       the most-picked selections overall, up to 6 legs
  all        every game picked by 2+ sources, with its most-agreed pick (up to 40 legs)
  medium     3+ sources at odds 1.60 – 2.60, up to 4 legs
Every leg needs 2+ tipster channels, or 1 tipster plus 2+ websites (websites alone never qualify). Slips with no proven
tipster behind them are labelled "unverified".
"""
import json
from datetime import datetime, timedelta, timezone
from . import http
from .extract import team_score
from .rank import consensus
from .timeutil import iso

COUNTRY = "ng"
EVENTS_URL = ("https://www.sportybet.com/api/{cc}/factsCenter/pcUpcomingEvents?sportId=sr%3Asport%3A1"
              "&marketId=1%2C18%2C10%2C29%2C11&pageSize=100&pageNum={page}&option=1")
SHARE_URL = "https://www.sportybet.com/api/{cc}/orders/share"
HEADERS = {"Referer": "https://www.sportybet.com/ng/", "Origin": "https://www.sportybet.com",
           "Content-Type": "application/json"}

# our (market, selection) -> SportyBet (marketId, outcomeId); totals also need a specifier
SPORTY = {
    ("1X2", "home"): ("1", "1"), ("1X2", "draw"): ("1", "2"), ("1X2", "away"): ("1", "3"),
    ("DC", "1X"): ("10", "9"), ("DC", "12"): ("10", "10"), ("DC", "X2"): ("10", "11"),
    ("DNB", "home"): ("11", "4"), ("DNB", "away"): ("11", "5"),
    ("BTTS", "yes"): ("29", "74"), ("BTTS", "no"): ("29", "76"),
}

# Every leg needs 2+ real tipster channels, or 1 tipster backed by 2+ prediction websites.
# Websites alone never qualify:
# on 17 Dec a "home win" leg came from two websites alone and lost 0-6.
MIN_TIPSTERS = 2

# Small slips: fewer games, so one upset sinks less. Shown in their own highlighted row.
SMALL_RULES = [
    ("single1", "🎯 Single #1 – the strongest pick", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_proven"], -s["weighted"]), 1),
    ("single2", "🎯 Single #2", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_proven"], -s["weighted"]), 1),
    ("single3", "🎯 Single #3", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_proven"], -s["weighted"]), 1),
    ("double", "✌️ Double – the 2 strongest picks", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_proven"], -s["weighted"]), 2),
    ("treble", "🔺 Treble – the 3 strongest picks", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_proven"], -s["weighted"]), 3),
]
SMALL = {r[0] for r in SMALL_RULES}

SLIP_RULES = [
    # name, title, filter, sort key, max legs
    ("proven", "Proven tipsters", lambda s: s["n_proven"] >= 1, lambda s: (-s["n_proven"], -s["weighted"]), 5),
    ("banker", "Bankers (short odds, strongest agreement)",
     lambda s: s["odds"] and s["odds"] <= 1.60 and s["n_sources"] >= 2, lambda s: (-s["weighted"], s["odds"]), 4),
    ("most", "Most picked", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_sources"], -s["weighted"]), 6),
    ("all", "All of today's picks (the top pick for every game picked by 2+ sources)",
     lambda s: s["n_sources"] >= 2, lambda s: (-s["n_sources"], -s["weighted"]), 40),
    ("medium", "Medium odds (1.60–2.60, 3+ sources)",
     lambda s: s["odds"] and 1.60 < s["odds"] <= 2.60 and s["n_sources"] >= 3, lambda s: (-s["weighted"], -s["odds"]), 4),
]


def fetch_events(max_pages: int = 15) -> list[dict]:
    events = []
    for page in range(1, max_pages + 1):
        data = http.get(EVENTS_URL.format(cc=COUNTRY, page=page), json=True, headers=HEADERS)
        tours = ((data or {}).get("data") or {}).get("tournaments") or []
        if not tours:
            break
        for t in tours:
            for ev in t.get("events") or []:
                ev["_league"] = f"{t.get('categoryName', '')} {t.get('name', '')}".strip()
                events.append(ev)
    return events


def match_event(events, home, away, kickoff):
    try:
        ko = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
    except ValueError:
        ko = None
    best, best_s = None, 0
    for ev in events:
        if ko and ev.get("estimateStartTime"):
            st = datetime.fromtimestamp(ev["estimateStartTime"] / 1000, tz=timezone.utc)
            if abs((st - ko).total_seconds()) > 3 * 3600:
                continue
        s = min(team_score(home, ev.get("homeTeamName", "")), team_score(away, ev.get("awayTeamName", "")))
        if s > best_s:
            best, best_s = ev, s
    return best if best_s >= 85 else None


def outcome_for(ev, market, selection):
    """Find SportyBet's ids and current odds for our pick inside one event."""
    if market == "OU":
        side, line = selection.split()
        want_mid, want_oid, want_spec = "18", ("12" if side == "over" else "13"), f"total={line}"
    else:
        ids = SPORTY.get((market, selection))
        if not ids:
            return None
        want_mid, want_oid, want_spec = ids[0], ids[1], None
    for m in ev.get("markets") or []:
        if str(m.get("id")) != want_mid:
            continue
        if want_spec and m.get("specifier") != want_spec:
            continue
        for o in m.get("outcomes") or []:
            if str(o.get("id")) == want_oid and str(o.get("isActive", 1)) in ("1", "True", "true"):
                try:
                    odds = float(o.get("odds"))
                except (TypeError, ValueError):
                    odds = None
                return {"eventId": ev["eventId"], "marketId": want_mid, "specifier": want_spec,
                        "outcomeId": want_oid, "odds": odds}
    return None


def book(selections: list[dict]) -> tuple[str | None, str]:
    """Ask SportyBet for a booking code for these selections. Returns (code, note)."""
    sel = [{"eventId": s["eventId"], "marketId": s["marketId"], "specifier": s["specifier"],
            "outcomeId": s["outcomeId"]} for s in selections]
    for body in ({"selections": sel}, {"outcomes": sel}, {"selections": sel, "type": 1}):
        status, resp = http.post_json(SHARE_URL.format(cc=COUNTRY), body, headers=HEADERS)
        if isinstance(resp, dict):
            code = ((resp.get("data") or {}).get("shareCode")) if resp.get("bizCode") in (10000, "10000") else None
            if code:
                return code, "ok"
        last = f"HTTP {status}: {str(resp)[:160]}"
    return None, f"SportyBet refused the booking ({last})"


def verify(code: str, expected: int) -> bool:
    data = http.get(f"https://www.sportybet.com/api/{COUNTRY}/orders/share/{code}", json=True, headers=HEADERS)
    outs = ((data or {}).get("data") or {}).get("outcomes") or []
    return len(outs) == expected


def build(con, min_lead_minutes: int = 30, horizon_hours: int = 24) -> list[dict]:
    con.execute("""CREATE TABLE IF NOT EXISTS slips (
        made_at TEXT, slip TEXT, title TEXT, code TEXT, total_odds REAL, legs TEXT, note TEXT)""")
    by_sel, _ = consensus(con, hours_ahead=horizon_hours)
    now = datetime.now(timezone.utc)
    soon = iso(now + timedelta(minutes=min_lead_minutes))
    cands = [s for s in by_sel if s["kickoff"] >= soon]
    if not cands:
        print("Slips: no upcoming picks")
        return []
    events = fetch_events()
    print(f"Slips: {len(cands)} candidate picks, {len(events)} SportyBet events")
    priced = []
    for s in cands:
        home, away = s["match"].split(" vs ", 1)
        ev = match_event(events, home, away, s["kickoff"])
        oc = outcome_for(ev, s["market"], s["selection"]) if ev else None
        if oc:
            priced.append({**s, **oc, "odds": oc["odds"] or s["avg_odds"],
                           "n_sources": s["n_channels"] + s["n_sites"]})
    made = []
    stamp = iso()
    singles_used: set = set()
    for name, title, keep, order, max_legs in SMALL_RULES + SLIP_RULES:
        legs, seen = [], (set(singles_used) if name.startswith("single") else set())
        eligible = [s for s in priced if s["n_channels"] >= MIN_TIPSTERS or s["n_proven"] >= 1
                    or (s["n_channels"] >= 1 and s["n_sites"] >= 2)]
        for s in sorted(filter(keep, eligible), key=order):
            if s["fixture_id"] in seen:
                continue
            seen.add(s["fixture_id"])
            legs.append(s)
            if len(legs) >= max_legs:
                break
        if not legs:
            continue
        if name.startswith("single"):
            singles_used.add(legs[0]["fixture_id"])
        code, note = book(legs)
        if code and not verify(code, len(legs)):
            note = "booked, but SportyBet dropped some games (odds changed or market closed)"
        total = 1.0
        for l in legs:
            total *= l["odds"] or 1
        if not any(l["n_proven"] for l in legs):
            title = f"{title} · unverified (no proven tipsters yet)"
        leg_info = [{"fixture_id": l["fixture_id"], "match": l["match"], "kickoff": l["kickoff"], "market": l["market"],
                     "selection": l["selection"], "odds": l["odds"], "sources": l["n_sources"],
                     "tipsters": l["n_channels"], "sites": l["n_sites"],
                     "evidence": evidence(con, l["fixture_id"], l["market"], l["selection"]),
                     "proven": l["n_proven"]} for l in legs]
        con.execute("INSERT INTO slips VALUES (?,?,?,?,?,?,?)",
                    (stamp, name, title, code, round(total, 2), json.dumps(leg_info), note))
        made.append({"slip": name, "title": title, "code": code, "total_odds": round(total, 2),
                     "legs": leg_info, "note": note})
        print(f"  slip {name}: {len(legs)} legs, code={code or '-'} ({note})")
    con.commit()
    return made


def latest(con) -> list[dict]:
    try:
        stamp = con.execute("SELECT MAX(made_at) FROM slips").fetchone()[0]
    except Exception:
        return []
    if not stamp:
        return []
    rows = con.execute("SELECT * FROM slips WHERE made_at=?", (stamp,)).fetchall()
    return [{**dict(r), "legs": json.loads(r["legs"])} for r in rows]


# ---------------- results ----------------
def _fixture_for(con, leg):
    if leg.get("fixture_id"):
        r = con.execute("SELECT * FROM fixtures WHERE fixture_id=?", (leg["fixture_id"],)).fetchone()
        if r:
            return r
    return con.execute("SELECT * FROM fixtures WHERE home || ' vs ' || away = ? AND kickoff = ?",
                       (leg["match"], leg["kickoff"])).fetchone()


def leg_result(con, leg) -> dict:
    """Adds result ('win'|'loss'|'void'|'pending') and score to one leg."""
    from .rank import settle_one
    fx = _fixture_for(con, leg)
    if not fx or not fx["finished"] or fx["home_goals"] is None:
        return {**leg, "result": "pending", "score": None}
    res = settle_one(leg["market"], leg["selection"], fx["home_goals"], fx["away_goals"])
    return {**leg, "result": res or "pending", "score": f"{fx['home_goals']}-{fx['away_goals']}"}


def slip_result(legs: list[dict]) -> str:
    rs = [l["result"] for l in legs]
    if "loss" in rs:
        return "lost"
    if "pending" in rs:
        return "pending"
    return "won" if "win" in rs else "void"


def history(con, days: int = 14) -> list[dict]:
    """Every slip made in the last `days` days (latest run per day per slip type), with results."""
    try:
        rows = con.execute("SELECT * FROM slips ORDER BY made_at DESC").fetchall()
    except Exception:
        return []
    since = iso(datetime.now(timezone.utc) - timedelta(days=days))
    out, seen = [], set()
    for r in rows:
        if r["made_at"] < since:
            break
        day = r["made_at"][:10]
        if (day, r["slip"]) in seen:          # keep the last run of each day (most complete picks)
            continue
        seen.add((day, r["slip"]))
        legs = [leg_result(con, l) for l in json.loads(r["legs"])]
        out.append({**dict(r), "day": day, "legs": legs, "result": slip_result(legs),
                    "legs_won": sum(l["result"] == "win" for l in legs)})
    return out


def record(hist: list[dict]) -> list[dict]:
    """Per slip type: how often it won, and what ₦1,000 on each would have returned."""
    by = {}
    for h in hist:
        s = by.setdefault(h["slip"], {"slip": h["slip"], "title": h["title"], "played": 0, "won": 0,
                                      "lost": 0, "pending": 0, "profit": 0.0, "legs": 0, "legs_won": 0})
        if h["result"] == "pending":
            s["pending"] += 1
            continue
        s["played"] += 1
        s["legs"] += len(h["legs"])
        s["legs_won"] += h["legs_won"]
        if h["result"] == "won":
            s["won"] += 1
            s["profit"] += 1000 * (h["total_odds"] - 1)
        elif h["result"] == "lost":
            s["lost"] += 1
            s["profit"] -= 1000
    return list(by.values())


def evidence(con, fixture_id: str, market: str, selection: str, limit: int = 6) -> list[dict]:
    """Where a pick came from: each source and the exact line it posted, so misreads are easy to spot."""
    from rapidfuzz import fuzz
    fx = con.execute("SELECT home, away FROM fixtures WHERE fixture_id=?", (fixture_id,)).fetchone()
    out = []
    for p in con.execute("""SELECT source_type, source, ref FROM picks
                            WHERE fixture_id=? AND market=? AND selection=? LIMIT ?""",
                         (fixture_id, market, selection, limit)):
        line = ""
        if p["source_type"] == "telegram" and p["ref"].isdigit() and fx:
            post = con.execute("SELECT text FROM posts WHERE channel=? AND post_id=?",
                               (p["source"], int(p["ref"]))).fetchone()
            if post:
                lines = [l for l in post["text"].splitlines() if l.strip()]
                scored = [(max(fuzz.partial_ratio(fx["home"].lower(), l.lower()),
                               fuzz.partial_ratio(fx["away"].lower(), l.lower())), i) for i, l in enumerate(lines)]
                if scored:
                    _, i = max(scored)
                    line = " ⏎ ".join(lines[i:i + 2])[:160]
        elif p["source_type"] == "telegram":
            line = f"booking code {p['ref']}"
        out.append({"type": p["source_type"], "source": p["source"], "line": line,
                    "link": f"https://t.me/{p['source']}/{p['ref']}" if p["ref"].isdigit() else p["ref"]})
    return out
