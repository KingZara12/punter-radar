"""Settle picks against real results, score every source, and build the consensus."""
import math
from datetime import datetime, timedelta, timezone
from .config import MIN_SETTLED_FOR_PROVEN
from .timeutil import iso


def settle_one(market: str, sel: str, hg: int, ag: int) -> str | None:
    total = hg + ag
    if market == "1X2":
        return "win" if (sel == "home" and hg > ag) or (sel == "away" and ag > hg) or (sel == "draw" and hg == ag) else "loss"
    if market == "DC":
        ok = {"1X": hg >= ag, "X2": ag >= hg, "12": hg != ag}.get(sel)
        return None if ok is None else ("win" if ok else "loss")
    if market == "DNB":
        if hg == ag:
            return "void"
        return "win" if (sel == "home") == (hg > ag) else "loss"
    if market == "BTTS":
        both = hg > 0 and ag > 0
        return "win" if both == (sel == "yes") else "loss"
    if market == "OU":
        side, line = sel.split()
        line = float(line)
        return "win" if (total > line) == (side == "over") else "loss"
    return None


def settle(con) -> int:
    rows = con.execute("""SELECT p.id, p.market, p.selection, f.home_goals hg, f.away_goals ag
                          FROM picks p JOIN fixtures f ON f.fixture_id=p.fixture_id
                          WHERE p.result IS NULL AND f.finished=1 AND f.home_goals IS NOT NULL""").fetchall()
    for r in rows:
        con.execute("UPDATE picks SET result=? WHERE id=?", (settle_one(r["market"], r["selection"], r["hg"], r["ag"]), r["id"]))
    con.commit()
    return len(rows)


def wilson_lower(wins: int, n: int, z: float = 1.64) -> float:
    if n == 0:
        return 0.0
    p = wins / n
    return (p + z * z / (2 * n) - z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)) / (1 + z * z / n)


def leaderboard(con) -> list[dict]:
    """Only picks this tool captured BEFORE kickoff count. Old history read on a first visit is
    ignored, because a channel may already have deleted its losers by then."""
    rows = con.execute("""
        SELECT p.source_type, p.source, p.result, p.odds
        FROM picks p JOIN fixtures f ON f.fixture_id=p.fixture_id
        WHERE p.result IN ('win','loss') AND p.posted_at <> '' AND p.posted_at < f.kickoff
          AND replace(replace(p.captured_at,' ','T'),'Z','') < replace(f.kickoff,'Z','')""").fetchall()
    stats: dict[tuple, dict] = {}
    for r in rows:
        s = stats.setdefault((r["source_type"], r["source"]), {"n": 0, "wins": 0, "staked": 0, "profit": 0.0})
        s["n"] += 1
        s["wins"] += r["result"] == "win"
        if r["odds"]:
            s["staked"] += 1
            s["profit"] += (r["odds"] - 1) if r["result"] == "win" else -1
    out = []
    for (stype, src), s in stats.items():
        roi = s["profit"] / s["staked"] if s["staked"] >= 10 else None
        lb = wilson_lower(s["wins"], s["n"])
        proven = s["n"] >= MIN_SETTLED_FOR_PROVEN
        if proven and roi is not None:
            weight = max(0.25, min(3.0, 1 + roi * 4))
        elif proven:
            weight = max(0.25, min(3.0, lb / 0.5))
        else:
            weight = 1.0
        out.append({"source_type": stype, "source": src, "settled": s["n"], "wins": s["wins"],
                    "hit_rate": s["wins"] / s["n"], "hit_rate_floor": lb, "roi": roi,
                    "proven": proven, "weight": round(weight, 2)})
    out.sort(key=lambda x: (x["proven"], x["roi"] if x["roi"] is not None else -9, x["hit_rate_floor"]), reverse=True)
    return out


def consensus(con, hours_ahead: int = 48) -> tuple[list[dict], list[dict]]:
    """Return (by_selection, by_game) for fixtures kicking off soon. Scam channels excluded."""
    now = datetime.now(timezone.utc)
    lo, hi = iso(now - timedelta(hours=2)), iso(now + timedelta(hours=hours_ahead))
    weights = {(r["source_type"], r["source"]): r for r in leaderboard(con)}
    rows = con.execute("""
        SELECT p.*, f.home, f.away, f.kickoff, f.league
        FROM picks p JOIN fixtures f ON f.fixture_id=p.fixture_id
        LEFT JOIN channels c ON (p.source_type='telegram' AND c.username=p.source)
        WHERE f.kickoff BETWEEN ? AND ? AND (p.source_type<>'telegram' OR c.status='active')""",
                       (lo, hi)).fetchall()
    sel: dict[tuple, dict] = {}
    game: dict[str, dict] = {}
    for r in rows:
        key = (r["fixture_id"], r["market"], r["selection"])
        lb = weights.get((r["source_type"], r["source"]))
        w = lb["weight"] if lb else 1.0
        s = sel.setdefault(key, {"fixture_id": r["fixture_id"], "match": f"{r['home']} vs {r['away']}",
                                 "kickoff": r["kickoff"], "league": r["league"], "market": r["market"],
                                 "selection": r["selection"], "channels": set(), "sites": set(),
                                 "proven": set(), "weighted": 0.0, "odds": []})
        bucket = s["channels"] if r["source_type"] == "telegram" else s["sites"]
        if r["source"] not in bucket:
            bucket.add(r["source"])
            s["weighted"] += w
            if lb and lb["proven"] and w > 1:
                s["proven"].add(r["source"])
        if r["odds"]:
            s["odds"].append(r["odds"])
        g = game.setdefault(r["fixture_id"], {"match": s["match"], "kickoff": r["kickoff"], "league": r["league"],
                                              "sources": set(), "top_pick": None})
        g["sources"].add((r["source_type"], r["source"]))
    by_sel = []
    for s in sel.values():
        by_sel.append({**s, "n_channels": len(s["channels"]), "n_sites": len(s["sites"]),
                       "n_proven": len(s["proven"]), "weighted": round(s["weighted"], 2),
                       "avg_odds": round(sum(s["odds"]) / len(s["odds"]), 2) if s["odds"] else None})
    by_sel.sort(key=lambda x: (x["weighted"], x["n_channels"] + x["n_sites"]), reverse=True)
    for s in by_sel:
        g = game[s["fixture_id"]]
        if g["top_pick"] is None:
            g["top_pick"] = (s["market"], s["selection"])
    by_game = sorted(({**g, "n_sources": len(g["sources"])} for g in game.values()),
                     key=lambda g: g["n_sources"], reverse=True)
    return by_sel, by_game


def shared_codes(con, days: int = 2) -> list[dict]:
    since = iso(datetime.now(timezone.utc) - timedelta(days=days))
    return [dict(r) for r in con.execute("""
        SELECT bookie, code, COUNT(DISTINCT channel) channels, GROUP_CONCAT(DISTINCT channel) who,
               MIN(channel || '/' || post_id) first_post, MAX(decoded) decoded
        FROM codes WHERE posted_at >= ? GROUP BY bookie, code
        ORDER BY channels DESC, bookie LIMIT 200""", (since,))]


def recent_results(con, days: int = 2, limit: int = 60) -> list[dict]:
    """Finished games from the last `days` days: what sources picked and whether it won."""
    since = iso(datetime.now(timezone.utc) - timedelta(days=days))
    rows = con.execute("""
        SELECT f.fixture_id, f.home, f.away, f.kickoff, f.home_goals hg, f.away_goals ag,
               p.market, p.selection, p.result, COUNT(DISTINCT p.source_type || p.source) n
        FROM picks p JOIN fixtures f ON f.fixture_id=p.fixture_id
        LEFT JOIN channels c ON (p.source_type='telegram' AND c.username=p.source)
        WHERE f.finished=1 AND f.kickoff >= ? AND p.result IS NOT NULL
          AND (p.source_type<>'telegram' OR c.status='active')
        GROUP BY f.fixture_id, p.market, p.selection
        ORDER BY n DESC, f.kickoff DESC LIMIT ?""", (since, limit)).fetchall()
    return [dict(r) for r in rows]
