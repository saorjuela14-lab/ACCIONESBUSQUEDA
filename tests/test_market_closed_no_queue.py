"""Buys must not be submitted when Alpaca clock says the session is closed.

On a holiday the broker accepts equity orders into a pending queue for the next
open — this gate refuses them instead of warning-and-sending.
"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

from domain.broker import BrokerClock, BrokerOrderRequest, ExecuteLine, ExecuteOrdersRequest
from services.alpaca_order_service import AlpacaOrderService

ET = ZoneInfo("America/New_York")


@pytest.mark.asyncio
async def test_submit_one_buy_refuses_when_broker_clock_closed():
    svc = AlpacaOrderService.__new__(AlpacaOrderService)
    svc._broker = MagicMock()
    svc._broker.paper = True
    svc._submit_payload_idempotent = AsyncMock(
        side_effect=AssertionError("must not submit when market closed")
    )
    svc.get_clock = AsyncMock(
        return_value=BrokerClock(
            is_open=False,
            next_open=datetime(2027, 1, 4, 9, 30, tzinfo=ET),
        )
    )
    with patch("services.live_safety.production_trading_unconfigured", return_value=False), \
         patch("services.live_safety.live_entry_blocked", return_value=(False, "")), \
         patch("utils.market_hours.eod_may_submit_orders", return_value=True), \
         patch("services.alpaca_order_service.get_settings") as gs:
        gs.return_value = SimpleNamespace(live_entries_enabled=True)
        result = await svc.submit_one(
            BrokerOrderRequest(symbol="AAPL", qty=1, side="buy", order_type="market")
        )
    assert result.status == "failed"
    assert result.error == "market_closed_no_queue"
    svc._submit_payload_idempotent.assert_not_called()


@pytest.mark.asyncio
async def test_submit_one_buy_fail_closed_when_clock_errors():
    svc = AlpacaOrderService.__new__(AlpacaOrderService)
    svc._broker = MagicMock()
    svc._broker.paper = True
    svc._submit_payload_idempotent = AsyncMock(
        side_effect=AssertionError("must not submit when clock fails")
    )
    svc.get_clock = AsyncMock(side_effect=RuntimeError("clock down"))
    with patch("services.live_safety.production_trading_unconfigured", return_value=False), \
         patch("services.live_safety.live_entry_blocked", return_value=(False, "")), \
         patch("utils.market_hours.eod_may_submit_orders", return_value=True), \
         patch("services.alpaca_order_service.get_settings") as gs:
        gs.return_value = SimpleNamespace(live_entries_enabled=True)
        result = await svc.submit_one(
            BrokerOrderRequest(symbol="AAPL", qty=1, side="buy", order_type="market")
        )
    assert result.status == "failed"
    assert "clock_failed_no_queue" in (result.error or "")
    svc._submit_payload_idempotent.assert_not_called()


@pytest.mark.asyncio
async def test_execute_buy_refuses_queue_on_holiday_clock():
    inner = MagicMock()
    inner.paper = True
    inner.is_configured.return_value = True
    inner.submit_order = AsyncMock(side_effect=AssertionError("must not queue buy"))
    svc = AlpacaOrderService(broker=inner)
    svc.get_clock = AsyncMock(
        return_value=BrokerClock(
            is_open=False,
            next_open=datetime(2027, 1, 4, 9, 30, tzinfo=ET),
        )
    )
    svc.get_account = AsyncMock(
        return_value=SimpleNamespace(
            cash=100.0,
            buying_power=100.0,
            equity=100.0,
            portfolio_value=100.0,
        )
    )
    svc.get_positions = AsyncMock(return_value=[])

    with patch("services.live_safety.production_trading_unconfigured", return_value=False), \
         patch("utils.market_hours.eod_may_submit_orders", return_value=True), \
         patch("services.alpaca_order_service.get_settings") as gs, \
         patch(
             "database.engine.get_session",
             AsyncMock(return_value=AsyncMock(__aenter__=AsyncMock(), __aexit__=AsyncMock())),
         ):
        # kill switch path uses async for get_session(); make it empty
        async def _empty_sessions():
            if False:
                yield None

        with patch("database.engine.get_session", _empty_sessions):
            gs.return_value = SimpleNamespace(
                live_entries_enabled=True,
                risk_enforce_var_beta=False,
                risk_max_portfolio_beta=2.0,
                risk_max_var_pct=5.0,
                risk_max_sector_pct=40.0,
            )
            resp = await svc.execute(
                ExecuteOrdersRequest(
                    dry_run=False,
                    lines=[
                        ExecuteLine(
                            ticker="AAPL",
                            shares=1,
                            side="buy",
                            order_type="market",
                        )
                    ],
                )
            )

    assert resp.submitted == []
    assert len(resp.failed) == 1
    assert resp.failed[0].error == "market_closed_no_queue"
    assert any("cola" in w.lower() or "cerrado" in w.lower() for w in resp.warnings)
    inner.submit_order.assert_not_called()
