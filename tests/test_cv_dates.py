import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "processing"))

from cv_dates import experience_summary, find_periods  # noqa: E402

TODAY = date(2026, 10, 5)


def ym(year: int, month: int) -> int:
    return year * 12 + month - 1


def test_english_and_french_month_names():
    assert find_periods("Aug 2023 – Present", TODAY) == [(ym(2023, 8), ym(2026, 10))]
    assert find_periods("Janvier 2020 – Mars 2021", TODAY) == [(ym(2020, 1), ym(2021, 3))]
    assert find_periods("Sept. 2021 - Févr. 2022", TODAY) == [(ym(2021, 9), ym(2022, 2))]
    assert find_periods("Mars 2022 – Aujourd'hui", TODAY) == [(ym(2022, 3), ym(2026, 10))]
    assert find_periods("2019 – Présent", TODAY) == [(ym(2019, 1), ym(2026, 10))]


def test_numeric_months_and_bare_years():
    assert find_periods("08/2023 - 06/2024", TODAY) == [(ym(2023, 8), ym(2024, 6))]
    assert find_periods("2018 – 2021", TODAY) == [(ym(2018, 1), ym(2021, 12))]


def test_french_range_words():
    assert find_periods("de mars 2020 à mai 2021", TODAY) == [(ym(2020, 3), ym(2021, 5))]


def test_a_planned_end_date_is_not_counted():
    assert find_periods("2023 – 2026", TODAY) == [(ym(2023, 1), ym(2026, 10))]


def test_overlapping_periods_are_merged_not_double_counted():
    summary = experience_summary("Jan 2020 – Dec 2020\nJul 2020 – Dec 2021", TODAY)
    assert summary.periods == [("2020-01", "2021-12")]
    assert summary.months == 24
    assert summary.years == 2.0


def test_two_jobs_with_a_gap():
    text = ("Software Engineer\nAug 2023 – Present\nEnd-of-Study Internship\nFeb 2023 – Jun 2023")
    summary = experience_summary(text, TODAY)
    assert summary.periods == [("2023-02", "2023-06"), ("2023-08", "2026-10")]
    assert summary.months == 44
    assert summary.years == 3.7


def test_invalid_range_and_text_without_dates():
    assert find_periods("Mar 2022 – Jan 2020", TODAY) == []
    summary = experience_summary("Worked on Java 8 and Spring Boot 3.2", TODAY)
    assert summary.periods == [] and summary.months == 0 and summary.years == 0.0