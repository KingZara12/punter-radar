"""Daily SportyBet slips built from the consensus, each turned into a real booking code.

A booking code is just a shareable betslip: no account, no stake, no bet placed.
You load the code in the SportyBet app and decide yourself whether to bet.

Slips (each leg is one match; a match never appears twice in a slip):
  proven     picks backed by tipsters with a verified record (empty for the first weeks)
  banker     strongest agreement, short odds (<= 1.60), up to 4 legs
  most       the most-picked selections overall, up to 6 legs
  all        every game picked by 2+ sources, with its most-agreed pick (up to 40 legs)
  value      solid agreement at bigger odds (1.60 – 2.60), up to 4 legs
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

SLIP_RULES = [
    # name, title, filter, sort key, max legs
    ("proven", "Proven tipsters", lambda s: s["n_proven"] >= 1, lambda s: (-s["n_proven"], -s["weighted"]), 5),
    ("banker", "Bankers (short odds, strongest agreement)",
     lambda s: s["odds"] and s["odds"] <= 1.60 and s["n_sources"] >= 2, lambda s: (-s["weighted"], s["odds"]), 4),
    ("most", "Most picked", lambda s: s["n_sources"] >= 2, lambda s: (-s["n_sources"], -s["weighted"]), 6),
    ("all", "All of today's picks (the top pick for every game picked by 2+ sources)",
     lambda s: s["n_sources"] >= 2, lambda s: (-s["n_sources"], -s["weighted"]), 40),
    ("value", "Value (bigger odds, solid agreement)",
     lambda s: s["odds"] and 1.60 < s["odds"] <= 2.60 and s["n_sources"] >= 2, lambda s: (-s["weighted"], -s["odds"]), 4),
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
    for name, title, keep, order, max_legs in SLIP_RULES:
        legs, seen = [], set()
        for s in sorted(filter(keep, priced), key=order):
            if s["fixture_id"] in seen:
                continue
            seen.add(s["fixture_id"])
            legs.append(s)
            if len(legs) >= max_legs:
                break
        if not legs:
            continue
        code, note = book(legs)
        if code and not verify(code, len(legs)):
            note = "booked, but SportyBet dropped some games (odds changed or market closed)"
        total = 1.0
        for l in legs:
            total *= l["odds"] or 1
        leg_info = [{"match": l["match"], "kickoff": l["kickoff"], "market": l["market"],
                     "selection": l["selection"], "odds": l["odds"], "sources": l["n_sources"],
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
