"""Punter Radar — daily pipeline.

    python run.py all          # everything (what the GitHub Action runs)
    python run.py fixtures     # refresh real fixtures/results
    python run.py telegram     # read channels, extract picks + codes, discover new channels
    python run.py sites        # read free prediction websites
    python run.py directory    # pull extra channels from directory searches (weekly is plenty)
    python run.py slips        # build today's SportyBet booking codes
    python run.py report       # settle results and rebuild docs/index.html
"""
import sys
from datetime import datetime, timezone
from radar import db, fixtures, collect, sites, rank, report, slips


def load_fixtures(con):
    return [dict(r) for r in con.execute("SELECT * FROM fixtures")]


def main(step: str):
    con = db.connect()
    if step in ("all", "fixtures"):
        print("Fixtures:", fixtures.sync(con))
    fx = load_fixtures(con)
    if step in ("all", "telegram"):
        collect.run(con, fx)
    if step == "directory" or (step == "all" and datetime.now(timezone.utc).weekday() == 0):
        print("Directory candidates added:", collect.discover_from_directory(con))
    if step in ("all", "sites"):
        print("Site picks:", sites.collect_sites(con, fx))
    if step in ("all", "report", "slips"):
        print("Settled:", rank.settle(con))
    if step in ("all", "slips"):
        try:
            slips.build(con)
        except Exception as e:          # never let slip-making break the daily report
            print("Slips failed:", e)
    if step in ("all", "report", "slips"):
        report.build(con)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "all")
