"""Spot booking codes in posts and decode the ones a bookie exposes publicly.

Even codes that can't be decoded are useful: the same code shared by many channels
is itself a "most picked" signal, and the report lists them.
"""
import re
from . import http
from .extract import parse_market

BOOKIES = {
    "sportybet": r"sporty\s*bet|sporty",
    "bet9ja": r"bet\s*9ja|b9ja",
    "1xbet": r"1\s*x\s*bet|1xbet",
    "betking": r"bet\s*king",
    "msport": r"m\s*sport",
    "betway": r"bet\s*way",
    "22bet": r"22\s*bet",
    "melbet": r"mel\s*bet",
    "paripesa": r"pari\s*pesa",
    "betwinner": r"bet\s*winner",
}
NOT_CODES = {"ODDS", "CODE", "CODES", "VIP", "FREE", "BTTS", "BOOKING", "BOOKED", "TOTAL", "SPORTYBET",
             "BET9JA", "1XBET", "MELBET", "BETKING", "MSPORT", "BETWAY", "22BET", "PARIPESA", "BETWINNER",
             "DIGITAIN", "SURE", "WIN", "WINS", "TODAY", "GAMES", "TICKET", "SLIP", "LIVE", "OVER", "UNDER"}
CODE_TOKEN = re.compile(r"(?<![A-Za-z0-9])([A-Z0-9]{5,12})(?![A-Za-z0-9])")
CODE_WORD = re.compile(r"\b(?:code|codes|booking|bc|c[oó]digo|cupom|coupon|kod|код)\b", re.I)


def find_codes(text: str) -> list[tuple[str, str]]:
    """Return [(bookie, code)] found in a post. Needs a bookie name or 'code' nearby."""
    out = []
    lines = text.splitlines()
    for i, line in enumerate(lines):
        ctx = " ".join(lines[max(0, i - 1):i + 1])
        bookie = (next((b for b, rx in BOOKIES.items() if re.search(rx, line, re.I)), None)
                  or next((b for b, rx in BOOKIES.items() if re.search(rx, ctx, re.I)), None))
        if not bookie and not CODE_WORD.search(ctx):
            continue
        for tok in CODE_TOKEN.findall(line):
            if tok.isdigit() and bookie != "1xbet":     # 1xBet codes are often numeric
                continue
            if re.fullmatch(r"\d{1,2}[.,]?\d*", tok) or tok in NOT_CODES:
                continue
            if re.fullmatch(r"\d+X\d*X?|X\d+X?", tok):        # odds/score shorthand like 3X18X
                continue
            if bookie is None and not (len(tok) >= 6 and re.search(r"[A-Z]", tok) and re.search(r"\d", tok)):
                continue
            if re.search(r"(promo|bonus|use\s+code|register|sign\s*up|kod\s*promo|c[oó]digo\s*promo)", ctx, re.I) \
                    and not re.search(r"book", ctx, re.I):
                continue
            if not re.search(r"\d", tok) and len(tok) < 6:
                continue
            out.append((bookie or "unknown", tok))
    return list(dict.fromkeys(out))


SPORTY_MARKETS = {"1x2": "1X2", "double chance": "DC", "gg/ng": "BTTS", "both teams to score": "BTTS",
                  "over/under": "OU", "draw no bet": "DNB"}


def decode_sportybet(code: str, countries=("ng", "gh", "ke")) -> list[dict]:
    """Public share-code lookup (same one the site uses to load a shared slip, no login).

    Returns [{home, away, kickoff, market, selection, odds}]. If SportyBet changes the
    response shape this returns [] and the code is still counted as a shared code.
    """
    for cc in countries:
        data = http.get(f"https://www.sportybet.com/api/{cc}/orders/share/{code}", json=True)
        outcomes = ((data or {}).get("data") or {}).get("outcomes") or []
        if not outcomes:
            continue
        legs = []
        for ev in outcomes:
            for mkt in ev.get("markets") or []:
                desc = (mkt.get("desc") or "").lower()
                for oc in mkt.get("outcomes") or []:
                    sel_text = f"{desc} {oc.get('desc', '')} {mkt.get('specifier', '')}"
                    market = None
                    for k, v in SPORTY_MARKETS.items():
                        if k in desc:
                            market = parse_market(sel_text, ev.get("homeTeamName", ""), ev.get("awayTeamName", ""))
                            if v == "1X2" and (oc.get("desc") or "").lower() in ("home", "draw", "away"):
                                market = ("1X2", oc["desc"].lower())
                            break
                    if not market:
                        continue
                    try:
                        odds = float(oc.get("odds"))
                    except (TypeError, ValueError):
                        odds = None
                    legs.append({"home": ev.get("homeTeamName", ""), "away": ev.get("awayTeamName", ""),
                                 "kickoff": ev.get("estimateStartTime"), "market": market[0],
                                 "selection": market[1], "odds": odds})
        return legs
    return []


DECODERS = {"sportybet": decode_sportybet}


def _bet9ja_market(key: str, m_name: str, sign: str, home: str, away: str):
    """Bet9ja keys look like 'S_1X22_12' (market S_1X2…, sign 1). Map to our markets."""
    k, mn, sg = key.upper(), (m_name or "").upper(), (sign or "").upper().strip()
    if k.startswith("S_1X2") or mn.startswith("1X2"):
        return {"1": ("1X2", "home"), "X": ("1X2", "draw"), "2": ("1X2", "away")}.get(sg)
    if "DOUBLE" in mn or k.startswith("S_DC"):
        return ("DC", sg) if sg in ("1X", "X2", "12") else None
    if "GG" in mn or "BOTH" in mn or k.startswith("S_GGNG"):
        return {"GG": ("BTTS", "yes"), "YES": ("BTTS", "yes"), "NG": ("BTTS", "no"), "NO": ("BTTS", "no")}.get(sg)
    if "DNB" in mn or "DRAW NO BET" in mn:
        return {"1": ("DNB", "home"), "2": ("DNB", "away")}.get(sg)
    if "O/U" in mn or "OVER" in mn or k.startswith("S_OU"):
        line = re.search(r"@?(\d+(?:\.5))", key) or re.search(r"(\d+(?:\.5))", mn)
        if line and sg[:1] in ("O", "U"):
            return ("OU", f"{'over' if sg[0] == 'O' else 'under'} {line.group(1)}")
    return parse_market(f"{m_name} {sign}", home, away)


def decode_bet9ja(code: str) -> list[dict]:
    """Bet9ja's own 'Book a Bet' lookup (no login): the call its betslip makes when you load a code."""
    data = http.get(f"https://sports.bet9ja.com/desktop/feapi/CouponAjax/GetBookABetCoupon?couponCode={code}",
                    json=True, headers={"Referer": "https://sports.bet9ja.com/"})
    if not data or data.get("R") != "OK":
        return []
    legs = []
    for key, o in ((data.get("D") or {}).get("O") or {}).items():
        if o.get("SPORT_ID") not in (1, "1", None):          # football only
            continue
        name = o.get("E_NAME", "")
        if " - " not in name:
            continue
        home, away = name.split(" - ", 1)
        mk = _bet9ja_market(key.split("$")[-1], o.get("M_NAME", ""), o.get("SGN", ""), home, away)
        if not mk:
            continue
        try:
            odds = float(o.get("V"))
        except (TypeError, ValueError):
            odds = None
        legs.append({"home": home.strip(), "away": away.strip(), "kickoff": o.get("STARTDATEUTC"),
                     "market": mk[0], "selection": mk[1], "odds": odds})
    return legs


DECODERS["bet9ja"] = decode_bet9ja
