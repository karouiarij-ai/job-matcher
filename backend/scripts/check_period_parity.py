"""Check the dates shown on the profile review screen against the parser.

For every parsed test-set CV:
- parity: the dates attached to the positions (ml.profile_edit.positions_of),
  turned back into years with the parser's merge rule, must give the stored
  years_of_experience. Any difference is listed.
- linking: how the date ranges found in the experience section were attached
  to the positions. "dated" positions got a range; "untitled" are ranges that
  matched no position and appear as positions without a title; "undated" are
  positions left without dates.

Usage (from backend/):
    python -m scripts.check_period_parity            # summary and differences
    python -m scripts.check_period_parity --show     # every CV's positions with their dates
"""
import argparse
import json
import sys
from pathlib import Path

from ml.profile_edit import dated_periods, positions_of, years_from_periods

PARSED_DIR = Path(__file__).resolve().parents[2] / "data" / "cvs" / "parsed"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--show", action="store_true", help="print each CV's positions and dates")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    files = sorted(PARSED_DIR.glob("cv_*.json"))
    diffs = []
    totals = {"positions": 0, "dated": 0, "undated": 0, "untitled": 0}
    for path in files:
        profile = json.loads(path.read_text(encoding="utf-8"))
        positions = positions_of(profile)
        derived = years_from_periods(dated_periods(positions))
        if derived != profile["years_of_experience"]:
            diffs.append((path.stem, profile["years_of_experience"], derived))
        titled = [p for p in positions if p["title"]]
        totals["positions"] += len(titled)
        totals["dated"] += sum(1 for p in titled if p["start"])
        totals["undated"] += sum(1 for p in titled if not p["start"])
        totals["untitled"] += len(positions) - len(titled)
        if args.show:
            print(f"\n{path.stem}  years={profile['years_of_experience']}")
            for p in positions:
                dates = f"{p['start']} - {p['end'] or 'present'}" if p["start"] else "no dates"
                print(f"  {p['title'] or '(untitled)':<40} {p['company'] or '':<28} {dates}")

    print(f"profiles={len(files)} differences={len(diffs)}")
    share = totals["dated"] / totals["positions"] if totals["positions"] else 0
    print(f"positions={totals['positions']} dated={totals['dated']} ({share:.0%}) "
          f"undated={totals['undated']} untitled_ranges={totals['untitled']}")
    for cv, stored, derived in diffs:
        print(f"  {cv}: stored={stored} derived={derived}")


if __name__ == "__main__":
    main()
