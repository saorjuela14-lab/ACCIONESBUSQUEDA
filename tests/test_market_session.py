"""Broker-first session resolution + holiday Autopilot gate."""

from datetime import datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest

from domain.broker import BrokerClock
from utils.market_session import (
    resolve_should_run_automation,
    trading_day_from_clock,
)

ET = ZoneInfo("America/New_York")


def test_trading_day_from_clock_holiday_like_2027_new_years():
    """Alpaca on 2027-01-01: is_open=false, next_open=2027-01-04 → not a session day."""
    now = datetime(2027, 1, 1, 12, 0, tzinfo=ET)
    assert (
        trading_day_from_clock(
            is_open=False,
            next_open=datetime(2027, 1, 4, 9, 30, tzinfo=ET),
            next_close=datetime(2027, 1, 4, 16, 0, tzinfo=ET),
            now=now,
        )
        is False
    )


def test_trading_day_from_clock_premarket_session_day():
    now = datetime(2027, 1, 5, 8, 30, tzinfo=ET)
    assert (
        trading_day_from_clock(
            is_open=False,
            next_open=datetime(2027, 1, 5, 9, 30, tzinfo=ET),
            next_close=datetime(2027, 1, 5, 16, 0, tzinfo=ET),
            now=now,
        )
        is True
    )


def test_trading_day_from_clock_open_session():
    now = datetime(2027, 1, 5, 12, 0, tzinfo=ET)
    assert (
        trading_day_from_clock(
            is_open=True,
            next_open=datetime(2027, 1, 6, 9, 30, tzinfo=ET),
            next_close=datetime(2027, 1, 5, 16, 0, tzinfo=ET),
            now=now,
        )
        is True
    )


@pytest.mark.asyncio
async def test_resolve_automation_prefers_broker_on_holiday():
    clock = BrokerClock(
        is_open=False,
        next_open=datetime(2027, 1, 4, 9, 30, tzinfo=ET),
        next_close=datetime(2027, 1, 4, 16, 0, tzinfo=ET),
    )
    with patch(
        "utils.market_session.resolve_broker_clock",
        new=AsyncMock(
            return_value={
                "is_open": False,
                "next_open": clock.next_open,
                "next_close": clock.next_close,
                "source": "alpaca_clock",
            }
        ),
    ):
        out = await resolve_should_run_automation(
            now=datetime(2027, 1, 1, 12, 0, tzinfo=ET)
        )
    assert out["should_run"] is False
    assert out["is_trading_day"] is False
    assert out["source"] == "alpaca_clock"


@pytest.mark.asyncio
async def test_resolve_automation_falls_back_to_local_rules():
    with patch(
        "utils.market_session.resolve_broker_clock",
        new=AsyncMock(return_value={"error": "down", "source": "alpaca_clock_error"}),
    ):
        out = await resolve_should_run_automation(
            now=datetime(2027, 1, 1, 12, 0, tzinfo=ET)
        )
    assert out["should_run"] is False
    assert out["is_trading_day"] is False
    assert out["source"] == "local_fallback"


@pytest.mark.asyncio
async def test_scheduler_autopilot_skips_on_holiday_zero_cycles():
    """Autopilot gate: holiday midday → _run_autopilot returns without running."""
    from services.scheduler_service import SchedulerService

    svc = SchedulerService.__new__(SchedulerService)
    with patch.object(
        svc,
        "_automation_window_open",
        new=AsyncMock(return_value=False),
    ) as gate:
        # If the gate is closed we must not touch the DB / Autopilot.
        with patch("database.engine.get_session") as get_session:
            await svc._run_autopilot()
    gate.assert_awaited()
    get_session.assert_not_called()
