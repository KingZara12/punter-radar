"""Turn messy tipster text (any language) into structured picks matched to real fixtures.

Example lines it understands:
    "Arsenal vs Chelsea - Over 2.5 @1.65"
    "⚽ Napoli v Lazio\n👉 GG"
    "15:00 Real Madrid - Getafe: 1"
    "PSG x Lyon ➜ 1X (1.30)"
    "Galatasaray - Fenerbahçe KG Var"
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from rapidfuzz import fuzz, process

# ---------- team-name normalisation ----------
ALIASES = {
    "man utd": "manchester united", "man united": "manchester united", "mufc": "manchester united",
    "man city": "manchester city", "mcfc": "manchester city", "spurs": "tottenham hotspur",
    "tottenham": "tottenham hotspur", "wolves": "wolverhampton wanderers", "newcastle": "newcastle united",
    "forest": "nottingham forest", "nottm forest": "nottingham forest", "brighton": "brighton hove albion",
    "west ham": "west ham united", "leeds": "leeds united", "psg": "paris saint germain",
    "paris sg": "paris saint germain", "om": "marseille", "ol": "lyon", "inter": "internazionale",
    "inter milan": "internazionale", "barca": "barcelona", "atleti": "atletico madrid",
    "atl madrid": "atletico madrid", "bayern": "bayern munich", "bayern munchen": "bayern munich",
    "gladbach": "borussia monchengladbach", "dortmund": "borussia dortmund", "bvb": "borussia dortmund",
    "leverkusen": "bayer leverkusen", "rb leipzig": "leipzig", "juve": "juventus", "napoli": "napoli",
    "roma": "as roma", "sporting": "sporting cp", "benfica": "benfica", "porto": "fc porto",
    "ajax": "ajax", "psv": "psv eindhoven", "celtic": "celtic", "rangers": "rangers",
    "gala": "galatasaray", "fener": "fenerbahce", "besiktas": "besiktas",
}
STOP = {"fc", "cf", "sc", "afc", "ac", "as", "ss", "club", "cd", "sd", "ud", "rc", "fk", "sk", "bk",
        "if", "the", "de", "calcio", "1"}


def norm_team(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = ALIASES.get(s, s)
    return " ".join(w for w in s.split() if w not in STOP) or s


def team_score(a: str, b: str) -> float:
    a, b = norm_team(a), norm_team(b)
    if not a or not b:
        return 0
    if a == b:
        return 100
    s = fuzz.token_set_ratio(a, b)
    if min(len(a), len(b)) >= 5:
        s = max(s, fuzz.partial_ratio(a, b) - 5)
    return s


# ---------- market parsing (multilingual) ----------
OVER = r"(?:over|ov|o|plus\s+de|m[aá]s\s+de|mais\s+de|pi[uù]\s+di|[uü]ber|[uü]st|больше|тб|بیشتر|أكثر)"
UNDER = r"(?:under|un|u|moins\s+de|menos\s+de|meno\s+di|unter|alt|меньше|тм|کمتر|أقل)"
LINE = r"\(?\s*(\d{1,2}(?:[.,]5))\s*\)?"

# Bets the tool must NOT simplify: combos, handicaps, team totals, cards, HT/FT, etc.
# Reading "Win & Under 5.5" as just "Under 5.5" or "Away team to score" as "Away win" gives false picks.
SKIP_RE = re.compile(
    r"&|\band\b|\+\s*\d|-\s*\d+[.,]5\b|handicap|\bah\b|asian|team\s*total|\btt\b|"
    r"(?<!teams )(?<!teams\s)to\s*score|scorer|clean\s*sheet|to\s*nil|corner|card|booking|penalt|"
    r"\bhalf\b|halves|\bht\b|\bft\b|\d\s*/\s*\d|[12x]\s*/\s*[12x]|either|exact|correct\s*score|"
    r"\b(?:over|under)\s*\d+(?![.,]\d)\b|"          # whole-number Asian lines like "Over 2 Goals"
    r"\bshots?\b|offside|throw|minute|\d+\s*'|1st|2nd|first|second|odd/even|win\s*to",
    re.I)
def _skip(text: str) -> bool:
    t = re.sub(r"\b\d+\s*[-:]\s*\d+\b", " ", EMOJI.sub(" ", text))      # predicted scores like 2-0
    t = re.sub(r"\(?\b0\s*(?:\.0\s*)?handicap\)?|\(?\bah\s*0\)?", " ", t, flags=re.I)   # "0 handicap" = DNB
    return bool(SKIP_RE.search(t))


DNB_RE = re.compile(r"draw\s*no\s*bet|\bdnb\b", re.I)

MARKET_RULES = [
    (re.compile(rf"(?<![a-z]){OVER}\s*{LINE}", re.I), lambda m: ("OU", f"over {m.group(1).replace(',', '.')}")),
    (re.compile(rf"(?<![a-z]){UNDER}\s*{LINE}", re.I), lambda m: ("OU", f"under {m.group(1).replace(',', '.')}")),
    (re.compile(r"\b(?:btts\s*(?:no|n)|ng|no\s*goal|kg\s*yok|обе\s*не\s*забьют|ambos\s*n[aã]o\s*marcam)\b", re.I),
     lambda m: ("BTTS", "no")),
    (re.compile(r"\b(?:btts(?:\s*(?:yes|y))?|gg|goal\s*goal|both\s*teams?\s*to\s*score|ambos\s*marca[nm]|"
                r"kg\s*var|обе\s*забьют|oz|les\s*deux\s*[ée]quipes\s*marquent|bts)\b", re.I),
     lambda m: ("BTTS", "yes")),
    (re.compile(r"(?<![\w.])(1x|x1)(?![\w.])", re.I), lambda m: ("DC", "1X")),
    (re.compile(r"(?<![\w.])(x2|2x)(?![\w.])", re.I), lambda m: ("DC", "X2")),
    (re.compile(r"(?<![\w.])(12)(?![\w.:])", re.I), lambda m: ("DC", "12")),
    (re.compile(r"\b(?:home\s*dnb|dnb\s*1|1\s*dnb)\b", re.I), lambda m: ("DNB", "home")),
    (re.compile(r"\b(?:away\s*dnb|dnb\s*2|2\s*dnb)\b", re.I), lambda m: ("DNB", "away")),
    (re.compile(r"\b(?:draw|nul|match\s*nul|empate|pareggio|beraberlik|ничья|unentschieden)\b", re.I),
     lambda m: ("1X2", "draw")),
    (re.compile(r"\b(?:home\s*win|home|w1|п1|ganador\s*local|victoire\s*domicile)\b", re.I),
     lambda m: ("1X2", "home")),
    (re.compile(r"\b(?:away\s*win|away|w2|п2|ganador\s*visitante|victoire\s*ext[ée]rieur)\b", re.I),
     lambda m: ("1X2", "away")),
    (re.compile(r"(?<![\w.,:@])1(?![\w.,:])"), lambda m: ("1X2", "home")),
    (re.compile(r"(?<![\w.,:@])2(?![\w.,:])"), lambda m: ("1X2", "away")),
    (re.compile(r"(?<![\w.,:@])x(?![\w.,:])", re.I), lambda m: ("1X2", "draw")),
]
ODDS_RE = re.compile(r"(?:@|odds?\s*:?\s*|cote\s*:?\s*|cuota\s*:?\s*|кф\.?\s*|\()\s*(\d{1,2}[.,]\d{1,2})\)?", re.I)

# Team-vs-team line. Separator order matters: explicit "vs" first, then dashes.
VS_RE = re.compile(r"^(?P<a>.+?)\s+(?:vs\.?|v\.?|x|×)\s+(?P<b>.+)$", re.I)
DASH_RE = re.compile(r"^(?P<a>.+?)\s+[-–—]\s+(?P<b>.+)$")
RIGHT_CUT = re.compile(r"\s*(?:\s[-–—]\s|:|\||\(|@|→|➜|➡|👉|=>|>>|\bpick\b|\btip\b)\s*", re.I)
LEFT_JUNK = re.compile(r"^[\W\d_]*?(?:\d{1,2}[:.h]\d{2}\s*)?", re.U)
EMOJI = re.compile(r"[\U0001F000-\U0001FAFF☀-➿️]+")


def _clean_left(s: str) -> str:
    s = EMOJI.sub(" ", s)
    if ": " in s:                       # "EPL: Arsenal" -> "Arsenal"
        s = s.rsplit(": ", 1)[1]
    s = LEFT_JUNK.sub("", s)
    return s.strip(" .*-_#|[]")


def parse_market(text: str, home: str = "", away: str = "", written: dict | None = None):
    """Return (market, selection) or None. Team names written as the pick count too.
    `written` = {"home": "Man Utd", "away": "Spurs"}: how the tipster spelled the teams."""
    t = re.sub(r"\b\d+\s*[-:]\s*\d+\b", " ", EMOJI.sub(" ", text))   # drop predicted scores like 0-2
    if _skip(t):
        return None
    m0 = re.search(r"\b(?:F|H|AH)\s*([12])\s*\(\s*0(?:[.,]0)?\s*\)", t, re.I)
    if m0:
        return ("DNB", "home" if m0.group(1) == "1" else "away")
    if re.search(r"\b(?:or|oder|ou|o|ili|или)\b", t, re.I) and re.search(r"\b(?:x|draw|nul|empate|pareggio|ничья)\b", t, re.I):
        low_t = norm_team(t)
        for side, team in [("home", home), ("away", away)] + list((written or {}).items()):
            nt = norm_team(team)
            if nt and len(nt) >= 3 and (nt in low_t or fuzz.partial_ratio(nt, low_t) >= 90):
                return ("DC", "1X" if side == "home" else "X2")
        m1 = re.search(r"\b(1x|x2)\b", t, re.I)
        return ("DC", m1.group(1).upper()) if m1 else None
    if DNB_RE.search(t):
        if re.search(r"\b(home|1)\b", t, re.I):
            return ("DNB", "home")
        if re.search(r"\b(away|2)\b", t, re.I):
            return ("DNB", "away")
        for side, team in [("home", home), ("away", away)] + list((written or {}).items()):
            nt = norm_team(team)
            if nt and len(nt) >= 3 and (nt in norm_team(t) or fuzz.partial_ratio(nt, norm_team(t)) >= 90):
                return ("DNB", side)
        return None
    for rx, build in MARKET_RULES:
        m = rx.search(t)
        if m:
            return build(m)
    low = norm_team(t)
    names = [("home", home), ("away", away)] + list((written or {}).items())
    for side, team in names:
        nt = norm_team(team)
        raw = re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFKD", team).encode("ascii", "ignore").decode().lower()).strip()
        raw_low = re.sub(r"[^a-z0-9 ]", " ", unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower())
        hit = (nt and len(nt) >= 4 and (nt in low or (len(nt) <= len(low) and fuzz.partial_ratio(nt, low) >= 90))) or \
              (raw and len(raw) >= 3 and re.search(rf"\b{re.escape(raw)}\b", raw_low))
        if hit:
            nt = nt if nt in low else raw
            if re.search(r"\b(?:win|to\s*win|gagne|gana|vence|vince|kazan|победа|ml)\b", t, re.I) \
                    or len(raw_low.split()) <= len(nt.split()) + 1:
                return ("1X2", side)
    return None


def parse_odds(text: str):
    m = ODDS_RE.search(text)
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    return v if 1.01 <= v <= 50 else None


def split_teams(line: str):
    """Return (team_a, team_b, rest_of_line) or None."""
    line = EMOJI.sub(" ", line).strip()
    for rx in (VS_RE, DASH_RE):
        m = rx.match(line)
        if m:
            a = _clean_left(m.group("a"))
            right = m.group("b")
            parts = RIGHT_CUT.split(right, maxsplit=1)
            b = parts[0].strip(" .*-_#|[]")
            rest = right[len(parts[0]):] if len(parts) > 1 else ""
            if 2 <= len(a) <= 40 and 2 <= len(b) <= 40 and re.search(r"[^\W\d_]", a) and re.search(r"[^\W\d_]", b):
                return a, b, rest
    return None


# ---------- fixture matching ----------
class FixtureIndex:
    """Fast fuzzy lookup: rapidfuzz scans all team names in C, then we refine the top hits."""

    def __init__(self, fixtures: list[dict]):
        self.fixtures = fixtures
        self.by_name: dict[str, list[tuple[dict, str]]] = {}
        for fx in fixtures:
            for side in ("home", "away"):
                self.by_name.setdefault(norm_team(fx[side]), []).append((fx, side))
        self.names = list(self.by_name)
        self._cache: dict[str, dict[str, list[tuple[dict, str, float]]]] = {}

    def _sides(self, name: str):
        key = norm_team(name)
        if key not in self._cache:
            hits = process.extract(key, self.names, scorer=fuzz.token_set_ratio, limit=12, score_cutoff=70)
            found = {}
            for cand, _, _ in hits:
                sc = team_score(name, cand)
                for fx, side in self.by_name[cand]:
                    found.setdefault(fx["fixture_id"], []).append((fx, side, sc))
            self._cache[key] = found
        return self._cache[key]

    def match(self, a: str, b: str, around: datetime | None = None, threshold: int = 82):
        sa, sb = self._sides(a), self._sides(b)
        best, best_score, swapped = None, 0, False
        for fid in set(sa) & set(sb):
            for fx, side_a, sc_a in sa[fid]:
                for _, side_b, sc_b in sb[fid]:
                    if side_a == side_b:
                        continue
                    if around and fx.get("kickoff"):
                        try:
                            ko = datetime.fromisoformat(fx["kickoff"].replace("Z", "+00:00"))
                            if not (around - timedelta(hours=3) <= ko <= around + timedelta(hours=72)):
                                continue
                        except ValueError:
                            pass
                    sc = min(sc_a, sc_b)
                    if sc > best_score:
                        best, best_score, swapped = fx, sc, side_a == "away"
        if best and best_score >= threshold:
            return best, swapped
        return None, False


def extract_picks(text: str, index: FixtureIndex, posted_at: str | None = None) -> list[dict]:
    """Find every (fixture, market, selection) pick in a post."""
    around = None
    if posted_at:
        try:
            around = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))  # stored as ...Z
        except ValueError:
            around = None
    if around is None:
        around = datetime.now(timezone.utc)

    lines = [l for l in text.splitlines() if l.strip()]
    picks = []
    for i, line in enumerate(lines):
        st = split_teams(line)
        if not st:
            continue
        a, b, rest = st
        fx, swapped = index.match(a, b, around)
        if not fx:
            continue
        # words after the 2nd team on the same line ("Fenerbahce KG Var" -> "KG Var")
        b_tokens = b.split()
        tail = ""
        target = norm_team(fx["away"] if not swapped else fx["home"])
        for k in range(1, len(b_tokens)):
            if fuzz.ratio(norm_team(" ".join(b_tokens[:k])), target) >= 88:
                tail = " ".join(b_tokens[k:])
                break
        # market on the same line, else the next 1–2 lines that aren't another fixture
        candidates = [f"{tail} {rest}".strip(), rest, tail]
        if _skip(f"{rest} {tail}"):          # the line's own market is one we can't settle simply
            continue
        same_line = re.sub(r"\b\d+\s*[-:]\s*\d+\b|@?\s*\d+[.,]\d+|[\W_]+", " ", f"{rest} {tail}").strip()
        if not same_line:                    # e.g. "Napoli v Lazio" then "👉 GG" on the next line
            for nxt in lines[i + 1:i + 3]:
                if split_teams(nxt):
                    break
                # only accept a following line that clearly states a pick ("👉 GG", "Tip: Over 2.5")
                if re.search(r"over|under|btts|\bgg\b|\bng\b|both|goal|draw|home|away|win|dnb|\b1x\b|\bx2\b|result|1x2|"
                             r"\btip\b|pick|prono|prediction|palpite|apuesta|tahmin|прогноз|plus|moins|m[aá]s|menos|"
                             r"[uü]st|\balt\b|kg\s*var", nxt, re.I):
                    candidates.append(nxt)
        market = odds = None
        written = {"away": a, "home": b} if swapped else {"home": a, "away": b}
        for c in candidates:
            if _skip(c):
                market = None
                break
            market = market or parse_market(c, fx["home"], fx["away"], written)
            odds = odds or parse_odds(c)
            if market:
                break
        if not market:
            continue
        mk, sel = market
        if swapped:  # tipster wrote the teams in reverse order; "1" still means first-named team
            flip = {"home": "away", "away": "home", "1X": "X2", "X2": "1X"}
            if mk in ("1X2", "DNB", "DC") and sel in flip and not re.search(r"\b(home|away)\b", " ".join(candidates), re.I):
                sel = flip[sel]
        picks.append({"fixture_id": fx["fixture_id"], "market": mk, "selection": sel, "odds": odds})
    return picks
