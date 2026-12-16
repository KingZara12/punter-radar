# Punter Radar

Reads hundreds (then thousands) of public tipster channels and free prediction sites every day,
matches each pick to a real fixture, and shows:

- **Most picked games and selections** for the next 48 hours
- **Picks backed by proven tipsters**, ranked by records this tool captured *before kickoff*
- **Booking codes shared by several channels**
- **A tipster leaderboard** (hit rate, cautious hit-rate floor, ROI where odds were posted)

You don't need a Telegram account, any API key, or any sign-up apart from GitHub.

## How it finds channels

1. `data/seeds.csv`: 328 starting channels in 10 languages (EN, FR, ES, PT, IT, DE, TR, RU, AR, FA).
   55 "fixed match" sellers are pre-flagged `scam_risk`. They're tracked but never counted.
2. **Snowball:** every channel linked, @mentioned or forwarded in a betting channel is queued and
   checked on the next run (up to 300 new ones per run, set by `RADAR_MAX_NEW`).
3. **Directory sweep (Mondays):** keyword searches in about 30 languages and regions on telegramchannels.me.
4. Each candidate is classified automatically as active tips, scam risk (fixed matches or "100% sure"),
   or off-topic (casino, slots, crypto).

## Setup (about 10 minutes, once)

1. Create a free GitHub account if you don't have one, then make a **new repository** (it can be private).
2. Upload every file in this folder, including the hidden `.github` folder.
   Easiest way: on the repo page, choose **Add file → Upload files** and drag in the unzipped folder.
3. **Settings → Actions → General → Workflow permissions →** pick *Read and write*, then save.
4. **Actions tab →** *Punter Radar daily* **→ Run workflow** to start the first run now.
   After that it runs by itself at 06:17 and 12:47 Lagos time.
5. **See the results:** **Settings → Pages →** Source: *Deploy from a branch*, Branch: `main`, folder `/docs`.
   Your page will be at `https://<your-username>.github.io/<repo-name>/`.
   GitHub Pages on a private repo needs a paid plan. On a free plan, either make the repo public
   or open `docs/index.html` and the CSVs straight from the repo.

## What to expect

- **Day 1:** the most-picked lists work right away.
- **Weeks 1–4:** the channel list grows through discovery, and results start settling.
- **After about 30 settled picks per channel:** a channel counts as "proven", and the
  *Picked by proven tipsters* table fills in. That table is the one worth checking.

## Tuning

Change these in `radar/config.py` or as environment variables in the workflow:

| Setting | Default | What it does |
|---|---|---|
| `RADAR_MAX_NEW` | 300 | New candidate channels checked per run |
| `RADAR_PAGES` | 1 | Pages of history per known channel (about 20 posts each) |
| `RADAR_DELAY` | 1.0 | Seconds between requests to the same site |
| `BETTING_KEYWORDS` / `SCAM_KEYWORDS` / `OFFTOPIC_KEYWORDS` | – | Classification words in all languages |

## Limits

- **X/Twitter** isn't included because X has no free, signup-free access anymore. To add your own
  finds by hand, put their booking codes or slips into a Telegram channel of your own that's listed in `seeds.csv`.
- **Booking codes:** SportyBet codes are decoded through its public share-code lookup. Codes from other
  bookies are recorded and counted as "shared codes" but not decoded. Add a decoder in `radar/codes.py`
  if you find a public lookup for one.
- **Websites:** a generic table reader handles most tip sites. Sites built with heavy JavaScript show
  `no_picks_found` in the `sites` table, and those need a small custom adapter in `radar/sites.py`.
- Fixtures and results come from ESPN's public scoreboard feed. A pick on a match ESPN doesn't cover
  can't be matched, so it's skipped.
- Respect each site's terms. The crawler is slow on purpose (one request per second per site).

## Run locally (optional)

```
pip install -r requirements.txt
python run.py all
python -m pytest -q tests
```
