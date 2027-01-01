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


def test_trading_day_from_clock_holiday_like_payload_is_ambiguous():
    """After close *or* on a holiday, next_* point at a later session → None."""
    now = datetime(2027, 1, 1, 12, 0, tzinfo=ET)
    assert (
        trading_day_from_clock(
            is_open=False,
            next_open=datetime(2027, 1, 4, 9, 30, tzinfo=ET),
            next_close=datetime(2027, 1, 4, 16, 0, tzinfo=ET),
            now=now,
        )
        is None
    )


def test_trading_day_from_clock_post_close_trading_day_is_ambiguous():
    """Real pattern: 2026-10-09 16:30 ET → next_close already next session."""
    now = datetime(2026, 10, 9, 16, 30, tzinfo=ET)
    assert (
        trading_day_from_clock(
            is_open=False,
            next_open=datetime(2026, 10, 12, 9, 30, tzinfo=ET),
            next_close=datetime(2026, 10, 12, 16, 0, tzinfo=ET),
            now=now,
        )
        is None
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
async def test_resolve_automation_holiday_uses_local_when_clock_ambiguous():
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
    assert out["source"] == "local_after_clock_ambiguous"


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
@pytest.mark.parametrize(
    "now",
    [
        datetime(2027, 1, 5, 16, 30, tzinfo=ET),
        datetime(2027, 1, 5, 17, 30, tzinfo=ET),
    ],
)
async def test_post_close_trading_day_keeps_autopilot_cycles(now):
    """After RTH, Alpaca next_* move to the next session — Autopilot must still run."""
    with patch(
        "utils.market_session.resolve_broker_clock",
        new=AsyncMock(
            return_value={
                "is_open": False,
                "next_open": datetime(2027, 1, 6, 9, 30, tzinfo=ET),
                "next_close": datetime(2027, 1, 6, 16, 0, tzinfo=ET),
                "source": "alpaca_clock",
            }
        ),
    ):
        out = await resolve_should_run_automation(now=now)
    assert out["is_trading_day"] is True
    assert out["should_run"] is True
    assert out["local_should_run"] is True


@pytest.mark.asyncio
async def test_early_close_2027_11_26_keeps_autopilot_after_1300():
    """Fri after Thanksgiving: clock closed after 13:00, but desk window until 18:00."""
    now = datetime(2027, 11, 26, 14, 30, tzinfo=ET)
    with patch(
        "utils.market_session.resolve_broker_clock",
        new=AsyncMock(
            return_value={
                "is_open": False,
                "next_open": datetime(2027, 11, 29, 9, 30, tzinfo=ET),
                "next_close": datetime(2027, 11, 29, 16, 0, tzinfo=ET),
                "source": "alpaca_clock",
            }
        ),
    ):
        out = await resolve_should_run_automation(now=now)
    assert out["is_trading_day"] is True
    assert out["should_run"] is True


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
        with patch("database.engine.get_session") as get_session:
            await svc._run_autopilot()
    gate.assert_awaited()
    get_session.assert_not_called()
