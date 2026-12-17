"""Free prediction websites. A generic table reader that works on most tip sites:
it finds the two cells naming a real fixture's teams, then reads the pick from the rest
of the row. Add a site-specific parser to ADAPTERS if a site needs one.
"""
import csv
import re
from bs4 import BeautifulSoup
from rapidfuzz import process, fuzz
from . import http
from .config import SITES_CSV
from .timeutil import iso
from .extract import norm_team, parse_market, parse_odds, split_teams, FixtureIndex


def load_sites(con):
    with open(SITES_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            con.execute("""INSERT INTO sites(name,url,language,type,verified_tipster_records,notes)
                           VALUES (:name,:url,:language,:type,:verified_tipster_records,:notes)
                           ON CONFLICT(name) DO UPDATE SET url=excluded.url, notes=excluded.notes""", row)
    con.commit()


class TeamLookup:
    def __init__(self, fixtures):
        self.by_name = {}
        for fx in fixtures:
            for side in ("home", "away"):
                self.by_name.setdefault(norm_team(fx[side]), []).append((fx, side))
        self.names = list(self.by_name)

    def find(self, text: str):
        t = norm_team(text)
        if len(t) < 3 or len(t) > 45:
            return []
        hit = process.extractOne(t, self.names, scorer=fuzz.token_set_ratio, score_cutoff=88)
        return self.by_name[hit[0]] if hit else []


def scrape_generic(html: str, lookup: TeamLookup, index: FixtureIndex) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    for bad in soup(["script", "style", "nav", "footer", "header"]):
        bad.decompose()
    picks, seen = [], set()
    rows = soup.select("tr") or soup.select("li, .match, .row")
    for row in rows:
        cells = [c.get_text(" ", strip=True) for c in row.find_all(["td", "th", "span", "a", "div"], recursive=True)]
        cells = [c for c in dict.fromkeys(cells) if c]
        row_text = " ".join(row.get_text(" ", strip=True).split())
        fx = None
        # Case 1: "Home vs Away" written in one cell
        for c in cells:
            st = split_teams(c)
            if st:
                fx, _ = index.match(st[0], st[1])
                if fx:
                    break
        # Case 2: home and away in separate cells
        if not fx:
            homes, aways = {}, {}
            for c in cells:
                for f, side in lookup.find(c):
                    (homes if side == "home" else aways)[f["fixture_id"]] = f
            common = set(homes) & set(aways)
            fx = homes[next(iter(common))] if common else None
        if not fx or fx["fixture_id"] in seen:
            continue
        mk = _site_market(cells, row_text, fx)
        if mk:
            seen.add(fx["fixture_id"])
            picks.append({"fixture_id": fx["fixture_id"], "market": mk[0], "selection": mk[1], "odds": parse_odds(row_text)})
    return picks


BARE_PICK = {"1": ("1X2", "home"), "X": ("1X2", "draw"), "2": ("1X2", "away"),
             "1X": ("DC", "1X"), "X2": ("DC", "X2")}
WORDY = re.compile(r"over|under|btts|gg|ng|both|goal|draw|home|away|win|dnb|plus|moins|m[aá]s|menos|[uü]st|alt", re.I)


def _site_market(cells, row_text, fx):
    """Sites put numbers everywhere (times, %, scores, odds), so bare digits are risky.
    1) a worded market anywhere in the row ("Over 2.5", "BTTS Yes"), else
    2) exactly one cell that is just 1 / X / 2 / 1X / X2. ("12" is skipped: it's usually a percentage.)"""
    rest = row_text
    for name in (fx["home"], fx["away"]):
        rest = rest.replace(name, " ")
    for c in cells:
        if WORDY.search(c):
            mk = parse_market(c, fx["home"], fx["away"])
            if mk and mk[0] != "1X2" or (mk and WORDY.search(c)):
                return mk
    bare = [BARE_PICK[c.strip().upper()] for c in cells if c.strip().upper() in BARE_PICK]
    return bare[0] if len(set(bare)) == 1 else None


ADAPTERS = {}  # e.g. {"Forebet": scrape_forebet} for sites where the generic reader misreads


def collect_sites(con, fixtures) -> int:
    load_sites(con)
    lookup, index = TeamLookup(fixtures), FixtureIndex(fixtures)
    now = iso()
    total = 0
    for site in con.execute("SELECT * FROM sites").fetchall():
        html = http.get(site["url"])
        status = "ok" if html else "unreachable"
        picks = []
        if html:
            picks = ADAPTERS.get(site["name"], scrape_generic)(html, lookup, index)
            if not picks:
                status = "no_picks_found"   # JS-heavy or needs an adapter
        for p in picks:
            con.execute("""INSERT OR IGNORE INTO picks(source_type,source,ref,fixture_id,market,selection,odds,posted_at)
                           VALUES ('site',?,?,?,?,?,?,?)""",
                        (site["name"], site["url"], p["fixture_id"], p["market"], p["selection"], p["odds"], now))
        total += len(picks)
        con.execute("UPDATE sites SET status=?, last_checked=? WHERE name=?", (f"{status} ({len(picks)})", now, site["name"]))
        con.commit()
        print(f"  site {site['name']}: {status}, {len(picks)} picks")
    return total
