"""Real fixtures + results from ESPN's public scoreboard feed (no key, no signup).

Every pick must match a real fixture here, which filters out noise automatically.
"""
from datetime import date, timedelta
from . import http
from .timeutil import iso

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/{league}/scoreboard?dates={d}&limit=500"

# "all" covers most competitions; the named leagues are a fallback if "all" is thin.
LEAGUES = [
    "eng.1", "eng.2", "eng.3", "eng.4", "eng.fa", "eng.league_cup", "sco.1",
    "esp.1", "esp.2", "ita.1", "ita.2", "ger.1", "ger.2", "fra.1", "fra.2", "ned.1", "por.1",
    "bel.1", "tur.1", "gre.1", "aut.1", "sui.1", "den.1", "nor.1", "swe.1", "rus.1",
    "uefa.champions", "uefa.europa", "uefa.europa.conf", "usa.1", "mex.1", "bra.1", "arg.1",
    "col.1", "chi.1", "sau.1", "jpn.1", "kor.1", "aus.1", "rsa.1", "nga.1", "egy.1",
    "caf.nations", "conmebol.libertadores", "fifa.world", "fifa.friendly",
    "all",   # last: catches every competition not listed above
]


def _parse(event: dict, league: str):
    comp = (event.get("competitions") or [{}])[0]
    teams = {c.get("homeAway"): c for c in comp.get("competitors", [])}
    if "home" not in teams or "away" not in teams:
        return None
    status = (event.get("status") or {}).get("type") or {}
    finished = bool(status.get("completed"))

    def score(c):
        try:
            return int(c.get("score"))
        except (TypeError, ValueError):
            return None

    return {
        "fixture_id": f"espn:{event['id']}",
        "league": (event.get("league") or {}).get("slug") or league,
        "kickoff": iso(event.get("date", "")),
        "home": teams["home"]["team"].get("displayName", ""),
        "away": teams["away"]["team"].get("displayName", ""),
        "home_goals": score(teams["home"]) if finished else None,
        "away_goals": score(teams["away"]) if finished else None,
        "finished": 1 if finished else 0,
    }


def fetch_day(d: date, leagues=None) -> list[dict]:
    out, seen = [], set()
    for lg in leagues or LEAGUES:
        data = http.get(BASE.format(league=lg, d=d.strftime("%Y%m%d")), json=True)
        for ev in (data or {}).get("events", []):
            fx = _parse(ev, lg)
            if fx and fx["fixture_id"] not in seen:
                seen.add(fx["fixture_id"])
                out.append(fx)
    return out


def sync(con, days_back: int = 3, days_ahead: int = 2) -> int:
    """Store fixtures from a few days ago (for results) to a couple of days ahead."""
    today = date.today()
    n = 0
    for offset in range(-days_back, days_ahead + 1):
        for fx in fetch_day(today + timedelta(days=offset)):
            con.execute(
                """INSERT INTO fixtures VALUES (:fixture_id,:league,:kickoff,:home,:away,:home_goals,:away_goals,:finished)
                   ON CONFLICT(fixture_id) DO UPDATE SET home_goals=excluded.home_goals,
                   away_goals=excluded.away_goals, finished=excluded.finished, kickoff=excluded.kickoff""", fx)
            n += 1
    con.commit()
    return n
