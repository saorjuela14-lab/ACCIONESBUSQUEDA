"""Broker-first market session resolution with local NYSE rules as fallback.

Why broker-first for *is the session open now*:
- On 2027-01-01 Alpaca ``/v2/clock`` correctly reported ``is_open=false`` and
  ``next_open=2027-01-04`` while the old local 2026-only holiday list treated
  the day as a weekday session. The external paper runner that keys off
  ``is_open`` stayed idle; this app did not.
- Alpaca also flips ``is_open`` after early closes (13:00 ET), which the local
  helper does not model.

Important clock ambiguity: after the regular (or early) close, Alpaca advances
``next_open`` / ``next_close`` to the *next* session. That looks identical to a
holiday/weekend payload, so we must not treat "next_* on another day" as
"today is not a session". In that case we return ``None`` and fall back to
local ``is_trading_day`` (or a calendar API) so Autopilot keeps 16:00–18:00 ET
cycles on session days.

Local rules remain the source for holiday *names* (CEO briefings) and the
offline / broker-down fallback for ``is_trading_day`` / automation windows.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from utils.market_hours import (
    US_EASTERN,
    is_market_open,
    is_trading_day,
    log_calendar_coverage_warning,
    should_run_automation,
)

ET = ZoneInfo("America/New_York")
BROKER_CLOCK_TIMEOUT_S = 5.0


def _as_et(value: datetime | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        value = value.replace(tzinfo=ET)
    return value.astimezone(ET)


def trading_day_from_clock(
    *,
    is_open: bool,
    next_open: datetime | str | None,
    next_close: datetime | str | None,
    now: datetime | None = None,
) -> bool | None:
    """Infer whether *today* (ET) is a session day from Alpaca clock fields.

    Returns:
      - True when the clock clearly shows a session today (open, or next_open /
        next_close dated today — e.g. pre-market).
      - None when the payload is incomplete *or* ambiguous after the close
        (``is_open=false`` and next_* already point at a later session). Callers
        must then use local ``is_trading_day`` / calendar.
      - Never returns False from next_* alone: that pattern matches both
        holidays and post-close trading days.
    """
    now_et = (now or datetime.now(ET)).astimezone(ET)
    today = now_et.date()
    if is_open:
        return True
    n_open = _as_et(next_open)
    n_close = _as_et(next_close)
    if n_open is None and n_close is None:
        return None
    if n_open is not None and n_open.date() == today:
        return True
    if n_close is not None and n_close.date() == today:
        return True
    # Closed + next session on another day → holiday *or* post-close. Ambiguous.
    return None


async def resolve_broker_clock() -> dict[str, Any] | None:
    """Fetch Alpaca clock when configured; None if unavailable.

    Uses a short timeout so a hung broker does not stall Autopilot gates.
    """
    try:
        from services.alpaca_order_service import AlpacaOrderService

        svc = AlpacaOrderService()
        if not svc.is_configured():
            return None
        clock = await asyncio.wait_for(svc.get_clock(), timeout=BROKER_CLOCK_TIMEOUT_S)
        return {
            "is_open": bool(getattr(clock, "is_open", False)),
            "next_open": getattr(clock, "next_open", None),
            "next_close": getattr(clock, "next_close", None),
            "timestamp": getattr(clock, "timestamp", None),
            "source": "alpaca_clock",
        }
    except Exception as exc:
        return {"error": str(exc)[:200], "source": "alpaca_clock_error"}


async def resolve_market_open(*, now: datetime | None = None) -> dict[str, Any]:
    """Prefer broker ``is_open``; fall back to local RTH rules."""
    log_calendar_coverage_warning(as_of=now)
    clock = await resolve_broker_clock()
    if clock and "error" not in clock:
        return {
            "is_open": bool(clock["is_open"]),
            "source": "alpaca_clock",
            "clock": clock,
            "local_is_open": is_market_open(now),
        }
    return {
        "is_open": is_market_open(now),
        "source": "local_fallback",
        "clock": clock,
        "local_is_open": is_market_open(now),
    }


async def resolve_trading_day(*, now: datetime | None = None) -> dict[str, Any]:
    """Broker clock when decisive; otherwise local NYSE holiday rules.

    After the close Alpaca moves next_open/next_close to the next session, so
    the clock alone cannot tell a holiday from a finished trading day. In that
    ambiguous case we keep the local ``is_trading_day`` answer.
    """
    log_calendar_coverage_warning(as_of=now)
    local = is_trading_day(now)
    clock = await resolve_broker_clock()
    if clock and "error" not in clock:
        inferred = trading_day_from_clock(
            is_open=bool(clock["is_open"]),
            next_open=clock.get("next_open"),
            next_close=clock.get("next_close"),
            now=now,
        )
        if inferred is True:
            return {
                "is_trading_day": True,
                "source": "alpaca_clock",
                "clock": clock,
                "local_is_trading_day": local,
            }
        # inferred is None (ambiguous post-close / holiday) → local decides.
        return {
            "is_trading_day": local,
            "source": "local_after_clock_ambiguous",
            "clock": clock,
            "local_is_trading_day": local,
        }
    return {
        "is_trading_day": local,
        "source": "local_fallback",
        "clock": clock,
        "local_is_trading_day": local,
    }


async def resolve_should_run_automation(*, now: datetime | None = None) -> dict[str, Any]:
    """Automation window: trading day (broker when decisive) ∩ 08:00–18:00 ET.

    Hours stay local (broker has no extended-hours flag). Holidays come from
    local rules when the clock is ambiguous after the close, so Autopilot still
    runs 16:00–18:00 ET on session days (including early-close afternoons).
    """
    day = await resolve_trading_day(now=now)
    if not day["is_trading_day"]:
        hours_ok = False
    elif day.get("source") == "alpaca_clock" and not day.get("local_is_trading_day"):
        # Broker definitive session day but local rules disagree — honor the
        # extended desk window with wall-clock hours only.
        dt = now or datetime.now(US_EASTERN)
        t = dt.astimezone(US_EASTERN).time()
        from utils.market_hours import POST_MARKET_END, PRE_MARKET_START

        hours_ok = PRE_MARKET_START <= t < POST_MARKET_END
    else:
        hours_ok = should_run_automation(now)
    return {
        "should_run": bool(hours_ok),
        "source": day["source"],
        "is_trading_day": day["is_trading_day"],
        "clock": day.get("clock"),
        "local_should_run": should_run_automation(now),
    }
