"""Check that experience periods derived on read give the years stored by the parser.

For every parsed test-set CV, the periods shown on the profile review screen
(ml.profile_edit.periods_of) are turned back into years with the same merge
rule as the parser; the result must equal the stored years_of_experience.

Usage (from backend/):
    python -m scripts.check_period_parity
"""
import json
from pathlib import Path

from ml.profile_edit import periods_of, years_from_periods

PARSED_DIR = Path(__file__).resolve().parents[2] / "data" / "cvs" / "parsed"


def main() -> None:
    files = sorted(PARSED_DIR.glob("cv_*.json"))
    diffs = []
    for path in files:
        profile = json.loads(path.read_text(encoding="utf-8"))
        derived = years_from_periods(periods_of(profile))
        if derived != profile["years_of_experience"]:
            diffs.append((path.stem, profile["years_of_experience"], derived))
    print(f"profiles={len(files)} differences={len(diffs)}")
    for cv, stored, derived in diffs:
        print(f"  {cv}: stored={stored} derived={derived}")


if __name__ == "__main__":
    main()