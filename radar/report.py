"""Write docs/index.html (served free by GitHub Pages) plus CSV exports."""
import csv
import html
import os
from .config import DOCS_DIR
from .rank import consensus, leaderboard, shared_codes, recent_results
from .slips import latest as latest_slips, leg_result, slip_result, history, record
from .timeutil import iso

MARKET_LABEL = {"1X2": {"home": "Home win", "away": "Away win", "draw": "Draw"},
                "DC": {"1X": "Home or draw (1X)", "X2": "Away or draw (X2)", "12": "Either team wins (12)"},
                "DNB": {"home": "Home DNB", "away": "Away DNB"},
                "BTTS": {"yes": "Both teams score", "no": "Not both score"}}


ICON = {"win": "✅", "loss": "❌", "void": "↩️", "pending": "⏳"}
STATUS = {"won": "✅ WON", "lost": "❌ LOST", "void": "↩️ VOID", "pending": "⏳ IN PLAY / UPCOMING"}


def _why(leg) -> str:
    """Collapsible 'why this pick' list: each source and the exact line it posted."""
    ev = leg.get("evidence") or []
    if not ev:
        return ""
    items = "".join(
        f"<li><a href='{_t(e['link'])}'>{_t(e['source'])}</a>"
        f"{' (website)' if e['type'] == 'site' else ''}{': <i>' + _t(e['line']) + '</i>' if e['line'] else ''}</li>"
        for e in ev)
    return f"<details><summary class='meta'>Why this pick?</summary><ul class='why'>{items}</ul></details>"


def label(market, sel):
    if market == "OU":
        return sel.replace("over", "Over").replace("under", "Under")
    return MARKET_LABEL.get(market, {}).get(sel) or sel.title()


def _t(s):
    return html.escape(str(s if s is not None else "–"))


def _table(headers, rows):
    head = "".join(f"<th>{_t(h)}</th>" for h in headers)
    def cell(c):
        if isinstance(c, str) and c.startswith("https://"):
            return f"<td><a href='{_t(c)}'>open</a></td>"
        return f"<td>{_t(c)}</td>"
    body = "".join("<tr>" + "".join(cell(c) for c in r) + "</tr>" for r in rows)
    return f"<div class='scroll'><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _csv(name, headers, rows):
    with open(os.path.join(DOCS_DIR, name), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)


def build(con):
    os.makedirs(DOCS_DIR, exist_ok=True)
    by_sel, by_game = consensus(con)
    board = leaderboard(con)
    codes = shared_codes(con)
    ch = {r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM channels GROUP BY status")}

    sel_h = ["Kickoff (UTC)", "Match", "Pick", "Channels", "Proven", "Sites", "Weighted", "Avg odds"]
    sel_rows = [[s["kickoff"][5:16].replace("T", " "), s["match"], label(s["market"], s["selection"]),
                 s["n_channels"], s["n_proven"], s["n_sites"], s["weighted"], s["avg_odds"]] for s in by_sel[:100]]
    proven_rows = [r for r in sel_rows if r[4] > 0][:40]
    game_h = ["Kickoff (UTC)", "Match", "League", "Sources picking it", "Most common pick"]
    game_rows = [[g["kickoff"][5:16].replace("T", " "), g["match"], g["league"], g["n_sources"],
                  label(*g["top_pick"]) if g["top_pick"] else "–"]
                 for g in by_game[:60]]
    board_h = ["Source", "Type", "Settled picks", "Hit rate", "Hit rate floor*", "ROI", "Proven", "Weight"]
    board_rows = [[b["source"], b["source_type"], b["settled"], f"{b['hit_rate']:.0%}", f"{b['hit_rate_floor']:.0%}",
                   f"{b['roi']:+.1%}" if b["roi"] is not None else "–", "yes" if b["proven"] else "not yet", b["weight"]]
                  for b in board[:150]]
    code_h = ["Bookie", "Code", "Channels sharing it", "Games added to counts?", "Post"]
    code_rows = [[c["bookie"], c["code"], c["channels"], "yes" if c["decoded"] == 1 else "no – open the post",
                  f"https://t.me/{c['first_post']}"] for c in codes]

    slip_html, small_html = "", ""
    from .slips import SMALL
    slips_now = latest_slips(con)
    made = slips_now[0]["made_at"] if slips_now else ""
    stale = bool(made) and made[:10] != iso()[:10]
    made_note = (f"<p class='note'><b>⚠️ No new slips yet today.</b> These are from the last run that had enough "
                 f"tipster picks ({made[:16].replace('T', ' ')} UTC). Tipsters mostly post in the morning, so the "
                 f"6:17am and 12:47pm runs usually make the day's slips.</p>") if stale else (
                 f"<p class='note'>Made {made[:16].replace('T', ' ')} UTC.</p>" if made else "")
    for sl in slips_now:
        sl["legs"] = [leg_result(con, l) for l in sl["legs"]]
        status = slip_result(sl["legs"])
        legs = "".join(f"<li>{ICON[l['result']]} {_t(l['match'])} – <b>{_t(label(l['market'], l['selection']))}</b> "
                       f"@ {_t(l['odds'])} <span class='meta'>({_t(l['score']) if l['score'] else l['kickoff'][11:16] + ' UTC'}"
                       f" · {str(l['tipsters']) + ' tipsters' if 'tipsters' in l else str(l['sources']) + ' sources'}"
                       f"{', ' + str(l['sites']) + ' sites' if l.get('sites') else ''}"
                       f"{', ' + str(l['proven']) + ' proven' if l['proven'] else ''})</span>{_why(l)}</li>"
                       for l in sl["legs"])
        if sl["code"]:
            head = (f"<div class='code'>{_t(sl['code'])}</div><a href='https://www.sportybet.com/?shareCode="
                    f"{_t(sl['code'])}&c=ng'>Open in SportyBet</a>")
        else:
            head = f"<div class='meta'>No code: {_t(sl['note'])}. Add these games by hand.</div>"
        card = (f"<div class='card slip {status}{' small' if sl['slip'] in SMALL else ''}'><div class='meta'>{STATUS[status]} · {_t(sl['title'])} · total odds {_t(sl['total_odds'])}"
                      f" · {len(sl['legs'])} game{'s' if len(sl['legs']) != 1 else ''}</div>{head}<ul>{legs}</ul></div>")
        if sl["slip"] in SMALL:
            small_html += card
        else:
            slip_html += card

    hist = history(con)
    rec_h = ["Slip type", "Days settled", "Won", "Lost", "Win rate", "Games won", "₦1,000 on each →"]
    rec_rows = [[r["title"].split(" (")[0], r["played"], r["won"], r["lost"],
                 f"{r['won'] / r['played']:.0%}" if r["played"] else "–",
                 f"{r['legs_won']}/{r['legs']}" if r["legs"] else "–",
                 f"{'+' if r['profit'] >= 0 else '−'}₦{abs(r['profit']):,.0f}" if r["played"] else "–"]
                for r in record(hist)]
    hist_h = ["Day", "Slip", "Code", "Total odds", "Games won", "Result"]
    hist_rows = [[h["day"], h["title"].split(" (")[0], h["code"] or "–", h["total_odds"],
                  f"{h['legs_won']}/{len(h['legs'])}", STATUS[h["result"]]] for h in hist]
    res_h = ["Kickoff (UTC)", "Match", "Score", "Pick", "Sources", "Result"]
    res_rows = [[r["kickoff"][5:16].replace("T", " "), f"{r['home']} vs {r['away']}", f"{r['hg']}-{r['ag']}",
                 label(r["market"], r["selection"]), r["n"], ICON.get(r["result"], "") + " " + r["result"]]
                for r in recent_results(con)]
    from .slips import evidence
    audit_h = ["Kickoff (UTC)", "Match", "Pick", "Source", "Type", "What they posted", "Link"]
    audit_rows = []
    for s in by_sel[:150]:
        for e in evidence(con, s["fixture_id"], s["market"], s["selection"], limit=20):
            audit_rows.append([s["kickoff"][5:16].replace("T", " "), s["match"], label(s["market"], s["selection"]),
                               e["source"], e["type"], e["line"], e["link"]])
    _csv("pick_audit.csv", audit_h, audit_rows)
    _csv("slip_history.csv", hist_h, hist_rows)
    _csv("recent_results.csv", res_h, res_rows)

    _csv("most_picked_selections.csv", sel_h, sel_rows)
    _csv("most_picked_games.csv", game_h, game_rows)
    _csv("tipster_leaderboard.csv", board_h, board_rows)
    _csv("shared_codes.csv", code_h, code_rows)

    page = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Punter Radar</title>
<style>
body{{font:15px/1.45 system-ui,sans-serif;margin:0;background:#f6f7f9;color:#16181d}}
main{{max-width:1100px;margin:auto;padding:16px}} h1{{margin:.2em 0}} h2{{margin-top:1.6em}}
.meta{{color:#5b6270;font-size:13px}} .cards{{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}}
.card{{background:#fff;border:1px solid #e3e6ea;border-radius:10px;padding:10px 14px}}
.card b{{display:block;font-size:22px}} .slip{{min-width:260px;flex:1}} .slip ul{{padding-left:18px;margin:6px 0 0}}
.why{{font-size:12px;color:#3d4350;margin:4px 0}} details summary{{cursor:pointer}}
.small{{border:2px solid #2f6fdf;background:#f3f7ff}} .won{{border-color:#2e9e5b}} .lost{{border-color:#d64545}}
.code{{font:700 26px ui-monospace,monospace;letter-spacing:2px;margin:4px 0}} .meta{{color:#5b6270;font-size:13px}} .scroll{{overflow-x:auto}}
table{{border-collapse:collapse;width:100%;background:#fff;font-size:14px}}
th,td{{padding:7px 9px;border-bottom:1px solid #eceef1;text-align:left;white-space:nowrap}}
th{{background:#fafbfc;position:sticky;top:0}} .note{{font-size:13px;color:#5b6270;max-width:70ch}}
</style></head><body><main>
<h1>Punter Radar</h1><div class="meta">Updated {iso()} · times in UTC (Lagos = UTC+1)</div>
<div class="cards">
<div class="card"><b>{ch.get('active', 0)}</b>active tipster channels</div>
<div class="card"><b>{ch.get('candidate', 0)}</b>channels queued to check</div>
<div class="card"><b>{ch.get('scam_risk', 0)}</b>flagged "fixed match" sellers (excluded)</div>
<div class="card"><b>{sum(1 for b in board if b['proven'])}</b>proven sources</div>
</div>
<h2>⭐ Small slips: singles, double, treble</h2>
<p class="note">Fewer games, so one upset doesn't sink everything. Singles are the 3 strongest picks, each on its own code;
the double and treble combine the strongest 2 and 3.</p>
{made_note}
<div class="cards">{small_html or '<p class="note">No small slips yet: not enough tipster picks for the next 24 hours.</p>'}</div>
<h2>Today's SportyBet codes (bigger slips)</h2>
<p class="note">Built automatically from the picks below. Every game needs 2+ tipster channels behind it (or 1 tipster
plus 2+ prediction websites); websites alone never put a game in a slip. Slips marked <b>unverified</b> have no tipster with a proven record behind
them yet, so treat them as "what tipsters are saying", not as tips to trust. A code is only a betslip: check the games
and odds in SportyBet and decide yourself.</p>
<div class="cards">{slip_html or '<p class="note">No slips this run.</p>'}</div>
<h2>Slip track record (last 14 days)</h2>
<p class="note">How each slip type has done. "₦1,000 on each" is what you'd be up or down if you had staked ₦1,000 on every settled slip of that type.</p>
{_table(rec_h, rec_rows) if rec_rows else '<p class="note">No settled slips yet: check back tomorrow.</p>'}
{_table(hist_h, hist_rows) if hist_rows else ''}
<h2>Results: most-picked games (last 2 days)</h2>
<p class="note">Finished games, the pick, how many sources made it, and whether it won.</p>
{_table(res_h, res_rows) if res_rows else '<p class="note">No finished games yet.</p>'}
<h2>Picked by proven tipsters</h2>
<p class="note">Only picks backed by at least one source with {''}30+ settled picks and a good record. Empty for the first few weeks while records build up.</p>
{_table(sel_h, proven_rows) if proven_rows else '<p class="note">Not enough settled history yet.</p>'}
<h2>Most picked selections (next 48h)</h2>
<p class="note">"Weighted" counts each source once, scaled by its record: proven winners count more, proven losers less, new sources count 1.</p>
{_table(sel_h, sel_rows)}
<h2>Most picked games</h2>{_table(game_h, game_rows)}
<h2>Booking codes (last 2 days)</h2>
<p class="note">SportyBet codes are opened automatically and their games are added to the counts above.
Other bookies' codes can't be opened from outside, so tap the post to see it, or load the code in the bookie's app.
Games the tipster also typed out in the same post are always counted.</p>
{_table(code_h, code_rows) if code_rows else '<p class="note">None in the last 2 days.</p>'}
<h2>Tipster leaderboard</h2>
<p class="note">Built only from picks this tool captured <i>before kickoff</i>, so deleted losers and edited posts can't flatter anyone.
*Hit rate floor is a cautious estimate that punishes small samples. ROI shown only where odds were posted on 10+ picks.</p>
{_table(board_h, board_rows)}
<p class="note">Downloads: <a href="most_picked_selections.csv">selections</a> · <a href="most_picked_games.csv">games</a> ·
<a href="tipster_leaderboard.csv">leaderboard</a> · <a href="shared_codes.csv">codes</a> ·
<a href="slip_history.csv">slip history</a> · <a href="recent_results.csv">results</a> ·
<a href="pick_audit.csv">pick audit (every pick + the line it came from)</a></p>
<p class="note">Consensus often means short odds, not value. Bet only what you can afford to lose.</p>
</main></body></html>"""
    with open(os.path.join(DOCS_DIR, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Report: {len(by_sel)} selections, {len(by_game)} games, {len(board)} scored sources")
