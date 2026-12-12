"""Повторювані події (recurrence.py): щодня / щотижня / щомісяця / щороку, «кожні N», кінець місяця, 29 лютого."""
from datetime import date as d

from recurrence import generate_occurrences as gen


def test_daily_every_n_days_with_count():
    r = gen(d(2026, 1, 1), "daily", 3, None, 4, [], d(2026, 1, 1), d(2026, 12, 31))
    assert r == [d(2026, 1, 1), d(2026, 1, 4), d(2026, 1, 7), d(2026, 1, 10)]


def test_daily_end_date_and_range_window():
    r = gen(d(2026, 1, 1), "daily", 1, d(2026, 1, 10), None, [], d(2026, 1, 8), d(2026, 1, 31))
    assert r == [d(2026, 1, 8), d(2026, 1, 9), d(2026, 1, 10)]


def test_weekly_on_selected_weekdays_every_two_weeks():
    # 05.01.2026 — понеділок; пн і пт, через тиждень
    r = gen(d(2026, 1, 5), "weekly", 2, None, None, [0, 4], d(2026, 1, 1), d(2026, 1, 31))
    assert r == [d(2026, 1, 5), d(2026, 1, 9), d(2026, 1, 19), d(2026, 1, 23)]


def test_weekly_default_same_weekday_and_skips_days_before_anchor():
    r = gen(d(2026, 1, 7), "weekly", 1, None, 3, [], d(2026, 1, 1), d(2026, 3, 1))
    assert r == [d(2026, 1, 7), d(2026, 1, 14), d(2026, 1, 21)]
    r = gen(d(2026, 1, 7), "weekly", 1, None, None, [0, 2], d(2026, 1, 1), d(2026, 1, 13))
    assert r == [d(2026, 1, 7), d(2026, 1, 12)]  # понеділок 05.01 — раніше за початок


def test_monthly_on_31st_clamps_to_month_end():
    r = gen(d(2026, 1, 31), "monthly", 1, None, 4, [], d(2026, 1, 1), d(2026, 12, 31))
    assert r == [d(2026, 1, 31), d(2026, 2, 28), d(2026, 3, 31), d(2026, 4, 30)]


def test_monthly_leap_february_and_every_three_months():
    assert gen(d(2028, 1, 30), "monthly", 1, None, 2, [], d(2028, 1, 1), d(2028, 12, 31)) == [d(2028, 1, 30), d(2028, 2, 29)]
    r = gen(d(2026, 2, 15), "monthly", 3, d(2026, 12, 31), None, [], d(2026, 1, 1), d(2027, 12, 31))
    assert r == [d(2026, 2, 15), d(2026, 5, 15), d(2026, 8, 15), d(2026, 11, 15)]


def test_yearly_feb_29_falls_back_to_28_in_common_years():
    r = gen(d(2024, 2, 29), "yearly", 1, None, None, [], d(2024, 1, 1), d(2028, 12, 31))
    assert r == [d(2024, 2, 29), d(2025, 2, 28), d(2026, 2, 28), d(2027, 2, 28), d(2028, 2, 29)]


def test_range_before_anchor_and_unknown_rule():
    assert gen(d(2026, 6, 1), "daily", 1, None, None, [], d(2026, 1, 1), d(2026, 5, 31)) == []
    assert gen(d(2026, 6, 1), "hourly", 1, None, None, [], d(2026, 1, 1), d(2026, 12, 31)) == []


def test_interval_zero_treated_as_one():
    assert gen(d(2026, 1, 1), "daily", 0, None, 2, [], d(2026, 1, 1), d(2026, 1, 31)) == [d(2026, 1, 1), d(2026, 1, 2)]
