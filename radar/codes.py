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
