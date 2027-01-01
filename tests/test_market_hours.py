"""Tests for NYSE market hours / holiday rules (verified vs nyse.com)."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from utils.market_hours import (
    NYSE_HOLIDAY_RULES_VERIFIED_THROUGH_YEAR,
    calendar_coverage_status,
    is_market_open,
    is_trading_day,
    market_holiday_name,
    nyse_holidays_for_year,
    should_run_automation,
)

ET = ZoneInfo("America/New_York")

# Official NYSE full-day holidays — https://www.nyse.com/trade/hours-calendars
NYSE_HOLIDAYS_2026 = {
    date(2026, 1, 1),
    date(2026, 1, 19),
    date(2026, 2, 16),
    date(2026, 4, 3),
    date(2026, 5, 25),
    date(2026, 6, 19),
    date(2026, 7, 3),
    date(2026, 9, 7),
    date(2026, 11, 26),
    date(2026, 12, 25),
}
NYSE_HOLIDAYS_2027 = {
    date(2027, 1, 1),
    date(2027, 1, 18),
    date(2027, 2, 15),
    date(2027, 3, 26),
    date(2027, 5, 31),
    date(2027, 6, 18),  # Juneteenth observed (Sat 19 → Fri 18)
    date(2027, 7, 5),  # Independence Day observed (Sun 4 → Mon 5)
    date(2027, 9, 6),
    date(2027, 11, 25),
    date(2027, 12, 24),  # Christmas observed (Sat 25 → Fri 24)
}
NYSE_HOLIDAYS_2028 = {
    # Jan 1 2028 is Saturday → NOT observed
    date(2028, 1, 17),
    date(2028, 2, 21),
    date(2028, 4, 14),
    date(2028, 5, 29),
    date(2028, 6, 19),
    date(2028, 7, 4),
    date(2028, 9, 4),
    date(2028, 11, 23),
    date(2028, 12, 25),
}


def test_weekend_not_trading_day():
    saturday = datetime(2026, 6, 27, 12, 0, tzinfo=ET)
    assert is_trading_day(saturday) is False


def test_weekday_trading_day():
    monday = datetime(2026, 6, 29, 12, 0, tzinfo=ET)
    assert is_trading_day(monday) is True


def test_market_open_during_hours():
    midday = datetime(2026, 6, 29, 12, 0, tzinfo=ET)
    assert is_market_open(midday) is True


def test_market_closed_after_hours():
    post_market = datetime(2026, 6, 29, 17, 0, tzinfo=ET)
    assert is_market_open(post_market) is False
    assert should_run_automation(post_market) is True  # post-market window


def test_labor_day_2026_is_closed():
    labor = datetime(2026, 9, 7, 12, 0, tzinfo=ET)
    assert is_trading_day(labor) is False
    assert should_run_automation(labor) is False
    assert market_holiday_name(labor) == "Labor Day (Día del Trabajo)"
    assert market_holiday_name(datetime(2026, 9, 5, 12, 0, tzinfo=ET)) is None  # Saturday


def test_all_nyse_holidays_2026_match_official():
    assert set(nyse_holidays_for_year(2026)) == NYSE_HOLIDAYS_2026


def test_all_nyse_holidays_2027_match_official():
    assert set(nyse_holidays_for_year(2027)) == NYSE_HOLIDAYS_2027


def test_all_nyse_holidays_2028_match_official():
    assert set(nyse_holidays_for_year(2028)) == NYSE_HOLIDAYS_2028


def test_new_years_2027_and_mlk_not_trading_days():
    nye = datetime(2027, 1, 1, 12, 0, tzinfo=ET)
    mlk = datetime(2027, 1, 18, 12, 0, tzinfo=ET)
    assert is_trading_day(nye) is False
    assert should_run_automation(nye) is False
    assert is_market_open(nye) is False
    assert market_holiday_name(nye) == "Año Nuevo"

    assert is_trading_day(mlk) is False
    assert should_run_automation(mlk) is False
    assert market_holiday_name(mlk) == "Martin Luther King Jr."


def test_2027_observed_shifted_fixed_dates():
    """Juneteenth / Independence / Christmas land on Sat in 2027 → observed Fri/Mon."""
    juneteenth = datetime(2027, 6, 18, 12, 0, tzinfo=ET)
    independence = datetime(2027, 7, 5, 12, 0, tzinfo=ET)
    christmas = datetime(2027, 12, 24, 12, 0, tzinfo=ET)

    assert is_trading_day(juneteenth) is False
    assert market_holiday_name(juneteenth) == "Juneteenth"
    assert is_trading_day(datetime(2027, 6, 19, 12, 0, tzinfo=ET)) is False  # Saturday

    assert is_trading_day(independence) is False
    assert market_holiday_name(independence) == "Día de la Independencia"
    assert is_trading_day(datetime(2027, 7, 4, 12, 0, tzinfo=ET)) is False  # Sunday

    assert is_trading_day(christmas) is False
    assert market_holiday_name(christmas) == "Navidad"
    assert is_trading_day(datetime(2027, 12, 25, 12, 0, tzinfo=ET)) is False  # Saturday


def test_2028_new_years_saturday_not_observed_monday_is_trading():
    """Jan 1 2028 is Saturday — NYSE does not observe; Mon Jan 3 is a session."""
    assert date(2028, 1, 1) not in nyse_holidays_for_year(2028)
    assert date(2028, 1, 3) not in nyse_holidays_for_year(2028)
    monday = datetime(2028, 1, 3, 12, 0, tzinfo=ET)
    assert is_trading_day(monday) is True
    assert should_run_automation(monday) is True
    assert is_market_open(monday) is True
    assert market_holiday_name(monday) is None


def test_spanish_labels_for_briefings():
    assert market_holiday_name(datetime(2027, 2, 15, 12, 0, tzinfo=ET)) == "Presidents Day"
    assert market_holiday_name(datetime(2027, 3, 26, 12, 0, tzinfo=ET)) == "Viernes Santo"
    assert market_holiday_name(datetime(2027, 11, 25, 12, 0, tzinfo=ET)) == "Acción de Gracias"


def test_calendar_coverage_ok_while_verified():
    status = calendar_coverage_status(as_of=datetime(2027, 1, 1, tzinfo=ET))
    assert status["ok"] is True
    assert status["warning"] is None
    assert status["verified_through_year"] == NYSE_HOLIDAY_RULES_VERIFIED_THROUGH_YEAR
    assert status["early_closes_modeled_locally"] is False


def test_calendar_coverage_warns_past_verified_year():
    status = calendar_coverage_status(
        as_of=datetime(2030, 1, 2, tzinfo=ET),
        verified_through=2029,
    )
    assert status["ok"] is False
    assert 2030 in status["missing_years"]
    assert 2031 in status["missing_years"]
    assert status["warning"]
    assert "2030" in status["warning"]
