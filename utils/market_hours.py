"""US / NYSE market hours utilities.

Holiday detection uses NYSE *rules* (not a hard-coded single-year list) so
January 1, 2027-style failures cannot recur when the year rolls over.

Session-open decisions that can place or queue broker orders should prefer
Alpaca ``/v2/clock`` via :mod:`utils.market_session` and fall back here when
the broker is unreachable.

Early closes (e.g. day after Thanksgiving at 13:00 ET) are intentionally
*not* modeled in the local clock: regular close stays 16:00 ET. The broker
clock reports ``is_open=false`` after the early close — use that for live
gates. Documented limitation for local-only paths.

Official reference (verified through 2029):
https://www.nyse.com/trade/hours-calendars
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

US_EASTERN = ZoneInfo("America/New_York")
MARKET_OPEN = time(9, 30)
MARKET_CLOSE = time(16, 0)
PRE_MARKET_START = time(8, 0)
POST_MARKET_END = time(18, 0)

# Last calendar year published on nyse.com that we cross-checked against rules.
# When ``now.year`` or ``now.year + 1`` exceeds this, ops/status + logs warn.
NYSE_HOLIDAY_RULES_VERIFIED_THROUGH_YEAR = 2029

# Spanish CEO-briefing labels (stable keys → display name).
HOLIDAY_LABELS_ES: dict[str, str] = {
    "new_years": "Año Nuevo",
    "mlk": "Martin Luther King Jr.",
    "presidents": "Presidents Day",
    "good_friday": "Viernes Santo",
    "memorial": "Memorial Day",
    "juneteenth": "Juneteenth",
    "independence": "Día de la Independencia",
    "labor": "Labor Day (Día del Trabajo)",
    "thanksgiving": "Acción de Gracias",
    "christmas": "Navidad",
}


def now_et() -> datetime:
    return datetime.now(US_EASTERN)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """n-th weekday in month (weekday: Mon=0 … Sun=6)."""
    d = date(year, month, 1)
    add = (weekday - d.weekday()) % 7
    d = d + timedelta(days=add)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        d = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        d = date(year, month + 1, 1) - timedelta(days=1)
    while d.weekday() != weekday:
        d -= timedelta(days=1)
    return d


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    lab = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * lab) // 451
    month = (h + lab - 7 * m + 114) // 31
    day = ((h + lab - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _observed_fixed(year: int, month: int, day: int, *, new_years: bool = False) -> date | None:
    """NYSE observation for a fixed calendar date.

    Normal rule: Sat → Friday, Sun → Monday.
    New Year's exception: when Jan 1 is Saturday, NYSE does *not* observe
    Friday (markets are already closed Sat); return None.
    """
    d = date(year, month, day)
    wd = d.weekday()
    if wd == 5:  # Saturday
        if new_years:
            return None
        return d - timedelta(days=1)
    if wd == 6:  # Sunday
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=32)
def nyse_holidays_for_year(year: int) -> dict[date, str]:
    """Map of full-day NYSE holiday → Spanish label for ``year``."""
    out: dict[date, str] = {}

    def add(d: date | None, key: str) -> None:
        if d is None:
            return
        if d.year != year:
            # Observed date spilled into adjacent year (rare); ignore for this map.
            return
        out[d] = HOLIDAY_LABELS_ES[key]

    add(_observed_fixed(year, 1, 1, new_years=True), "new_years")
    add(_nth_weekday(year, 1, 0, 3), "mlk")
    add(_nth_weekday(year, 2, 0, 3), "presidents")
    add(_easter_sunday(year) - timedelta(days=2), "good_friday")
    add(_last_weekday(year, 5, 0), "memorial")
    add(_observed_fixed(year, 6, 19), "juneteenth")
    add(_observed_fixed(year, 7, 4), "independence")
    add(_nth_weekday(year, 9, 0, 1), "labor")
    add(_nth_weekday(year, 11, 3, 4), "thanksgiving")
    add(_observed_fixed(year, 12, 25), "christmas")
    return out


def holiday_map_for_years(*years: int) -> dict[str, str]:
    """ISO date → Spanish label for the given years."""
    merged: dict[str, str] = {}
    for y in years:
        for d, name in nyse_holidays_for_year(y).items():
            merged[d.isoformat()] = name
    return merged


# Backward-compatible aliases (2026 snapshot derived from rules).
US_HOLIDAY_NAMES_2026: dict[str, str] = holiday_map_for_years(2026)
US_HOLIDAYS_2026 = set(US_HOLIDAY_NAMES_2026)


def is_trading_day(dt: datetime | None = None) -> bool:
    dt = dt or now_et()
    if dt.weekday() >= 5:
        return False
    return dt.date() not in nyse_holidays_for_year(dt.year)


def market_holiday_name(dt: datetime | None = None) -> str | None:
    """Weekday NYSE holiday name, or None on weekends / regular sessions."""
    dt = dt or now_et()
    if dt.weekday() >= 5:
        return None
    return nyse_holidays_for_year(dt.year).get(dt.date())


def is_market_open(dt: datetime | None = None) -> bool:
    """Local RTH check (09:30 ≤ t < 16:00 ET). Does not model early closes."""
    dt = dt or now_et()
    if not is_trading_day(dt):
        return False
    t = dt.time()
    return MARKET_OPEN <= t < MARKET_CLOSE


def is_extended_hours(dt: datetime | None = None) -> bool:
    """Pre-market or post-market extended session."""
    dt = dt or now_et()
    if not is_trading_day(dt):
        return False
    t = dt.time()
    return PRE_MARKET_START <= t < MARKET_OPEN or MARKET_CLOSE <= t < POST_MARKET_END


def should_run_automation(dt: datetime | None = None) -> bool:
    """Run watchlist scans during market + extended hours on trading days."""
    dt = dt or now_et()
    if not is_trading_day(dt):
        return False
    t = dt.time()
    return PRE_MARKET_START <= t < POST_MARKET_END


def eod_may_submit_orders(dt: datetime | None = None) -> bool:
    """True only during the regular session (09:30 ≤ t < 16:00 ET). No orders after the close."""
    return is_market_open(dt)


def minutes_to_regular_close(dt: datetime | None = None) -> float | None:
    """Minutes until 16:00 ET on a trading day; None if not a session day.

    Local helper ignores early closes — prefer broker ``next_close`` when gating
    live submits near the bell.
    """
    dt = dt or now_et()
    if not is_trading_day(dt):
        return None
    close_dt = datetime.combine(dt.date(), MARKET_CLOSE, tzinfo=US_EASTERN)
    return (close_dt - dt).total_seconds() / 60.0


def in_eod_flat_window(minutes_before_close: float = 20.0, dt: datetime | None = None) -> bool:
    """True when we should flatten and stop opening new equity risk before the close."""
    dt = dt or now_et()
    mins = minutes_to_regular_close(dt)
    if mins is None:
        return False
    if not is_trading_day(dt):
        return False
    t = dt.time()
    if t < MARKET_OPEN:
        return False
    return mins <= float(minutes_before_close)


def calendar_coverage_status(
    *,
    as_of: datetime | None = None,
    verified_through: int = NYSE_HOLIDAY_RULES_VERIFIED_THROUGH_YEAR,
) -> dict:
    """Coverage / verification status for ops/status and startup logs.

    Rules compute holidays for any year; ``verified_through`` is the last year
    we checked against the official NYSE published table.
    """
    as_of = as_of or now_et()
    year = as_of.year
    next_year = year + 1
    missing: list[int] = []
    if year > verified_through:
        missing.append(year)
    if next_year > verified_through:
        missing.append(next_year)

    holidays_this = sorted(d.isoformat() for d in nyse_holidays_for_year(year))
    holidays_next = sorted(d.isoformat() for d in nyse_holidays_for_year(next_year))
    ok = not missing
    warning = None
    if missing:
        warning = (
            "Calendario NYSE local no verificado contra nyse.com para "
            f"{', '.join(str(y) for y in missing)} "
            f"(reglas verificadas hasta {verified_through}). "
            "Revisar https://www.nyse.com/trade/hours-calendars y actualizar "
            "NYSE_HOLIDAY_RULES_VERIFIED_THROUGH_YEAR."
        )
    return {
        "ok": ok,
        "source": "nyse_rules",
        "verified_through_year": verified_through,
        "current_year": year,
        "next_year": next_year,
        "missing_years": missing,
        "holidays_current_year": holidays_this,
        "holidays_next_year": holidays_next,
        "early_closes_modeled_locally": False,
        "early_closes_note": (
            "Cierres anticipados (p.ej. día después de Thanksgiving 13:00 ET) "
            "no se modelan en el reloj local; usar Alpaca /v2/clock is_open."
        ),
        "warning": warning,
    }


def log_calendar_coverage_warning(as_of: datetime | None = None) -> dict:
    """Emit a structured warning when current/next year are past verification."""
    status = calendar_coverage_status(as_of=as_of)
    if status.get("warning"):
        try:
            from utils.logging import get_logger

            get_logger(__name__).warning(
                "market_hours.calendar_unverified",
                verified_through=status["verified_through_year"],
                missing_years=status["missing_years"],
                warning=status["warning"],
            )
        except Exception:
            pass
    return status
