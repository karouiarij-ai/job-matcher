"""Date formats found in real CVs."""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from cv_dates import experience_summary  # noqa: E402

TODAY = date(2026, 10, 5)


def periods(text):
    return experience_summary(text, TODAY).periods


def test_year_written_once_after_two_months():
    assert periods("Février – Juillet 2026") == [("2026-02", "2026-07")]
    assert periods("Août – Septembre 2023") == [("2023-08", "2023-09")]


def test_year_written_once_across_new_year():
    assert periods("Novembre – Février 2024") == [("2023-11", "2024-02")]


def test_end_date_with_a_day():
    assert periods("Avril 2022 - 12 Jan 2023") == [("2022-04", "2023-01")]


def test_full_numeric_dates():
    assert periods("01 / 03 / 2022 - 31 / 05 / 2022") == [("2022-03", "2022-05")]
    assert periods("26/12/2022 - Présent") == [("2022-12", "2026-10")]


def test_single_dates_are_not_counted():
    assert periods("AOÛT 2021") == []
    assert periods("Certificat ( Sep - 2025 )") == []


def test_existing_formats_still_work():
    assert periods("Aug 2023 – Present\nFeb 2023 – Jun 2023") == [
        ("2023-02", "2023-06"), ("2023-08", "2026-10")]
    assert periods("Sept. 2021 - Févr. 2022") == [("2021-09", "2022-02")]
    assert periods("08/2023 - 06/2024") == [("2023-08", "2024-06")]
    assert periods("2018 - 2021") == [("2018-01", "2021-12")]
    assert periods("Mars 2015 - Juillet 2015") == [("2015-03", "2015-07")]


def test_shared_year_and_full_range_on_one_line_are_not_double_counted():
    assert periods("Mars 2022 - Juin 2022") == [("2022-03", "2022-06")]
