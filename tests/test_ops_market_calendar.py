"""ops/status exposes NYSE calendar coverage warnings."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest

ET = ZoneInfo("America/New_York")


@pytest.mark.asyncio
async def test_ops_status_includes_market_calendar_ok():
    from apis.routes import ops as ops_routes
    from config.settings import get_settings
    from services.deposited_capital_service import DepositedBase

    get_settings.cache_clear()
    snap = DepositedBase(
        amount=21.76,
        source="env:DEPOSITED_BASE_USD",
        floor_5pct=20.67,
        buy_allowed=True,
        warnings=(),
        alpaca_amount=21.74,
        portfolio_initial=20.0,
    )
    session = MagicMock()
    ks = SimpleNamespace(model_dump=lambda mode="json": {"active": False})
    auto = SimpleNamespace(
        can_auto_trade_async=AsyncMock(return_value=(False, "live_entries_disabled")),
        policy=lambda: SimpleNamespace(model_dump=lambda mode="json": {}),
    )
    flags = SimpleNamespace(get_json=AsyncMock(return_value={}))
    with (
        patch("apis.routes.ops.get_settings", return_value=get_settings()),
        patch(
            "apis.routes.ops.KillSwitchService",
            return_value=SimpleNamespace(status=AsyncMock(return_value=ks)),
        ),
        patch("apis.routes.ops.AutoExecuteService", return_value=auto),
        patch("apis.routes.ops.OpsFlagRepository", return_value=flags),
        patch(
            "services.deposited_capital_service.get_deposited_base",
            AsyncMock(return_value=snap),
        ),
        patch(
            "database.repositories.portfolio_repository.PortfolioRepository.get_for_ops_deposited_status",
            AsyncMock(return_value=SimpleNamespace(initial_capital=20.0)),
        ),
        patch(
            "utils.market_hours.log_calendar_coverage_warning",
            return_value={
                "ok": True,
                "source": "nyse_rules",
                "verified_through_year": 2029,
                "current_year": 2027,
                "next_year": 2028,
                "missing_years": [],
                "holidays_current_year": ["2027-01-01"],
                "holidays_next_year": ["2028-01-17"],
                "early_closes_modeled_locally": False,
                "early_closes_note": "use alpaca clock",
                "warning": None,
            },
        ),
        patch("apis.routes.ops._lease_status", AsyncMock(return_value={})),
        patch("apis.routes.ops._client_stop_watch_status", AsyncMock(return_value={})),
    ):
        body = await ops_routes.ops_status(session)

    assert "market_calendar" in body
    assert body["market_calendar"]["ok"] is True
    assert body["market_calendar"]["verified_through_year"] == 2029
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_ops_status_surfaces_unverified_year_warning():
    from apis.routes import ops as ops_routes
    from config.settings import get_settings
    from services.deposited_capital_service import DepositedBase

    get_settings.cache_clear()
    snap = DepositedBase(
        amount=21.76,
        source="env:DEPOSITED_BASE_USD",
        floor_5pct=20.67,
        buy_allowed=True,
        warnings=(),
        alpaca_amount=None,
        portfolio_initial=None,
    )
    warning = (
        "Calendario NYSE local no verificado contra nyse.com para 2030, 2031 "
        "(reglas verificadas hasta 2029)."
    )
    session = MagicMock()
    ks = SimpleNamespace(model_dump=lambda mode="json": {"active": False})
    auto = SimpleNamespace(
        can_auto_trade_async=AsyncMock(return_value=(False, "live_entries_disabled")),
        policy=lambda: SimpleNamespace(model_dump=lambda mode="json": {}),
    )
    flags = SimpleNamespace(get_json=AsyncMock(return_value={}))
    with (
        patch("apis.routes.ops.get_settings", return_value=get_settings()),
        patch(
            "apis.routes.ops.KillSwitchService",
            return_value=SimpleNamespace(status=AsyncMock(return_value=ks)),
        ),
        patch("apis.routes.ops.AutoExecuteService", return_value=auto),
        patch("apis.routes.ops.OpsFlagRepository", return_value=flags),
        patch(
            "services.deposited_capital_service.get_deposited_base",
            AsyncMock(return_value=snap),
        ),
        patch(
            "database.repositories.portfolio_repository.PortfolioRepository.get_for_ops_deposited_status",
            AsyncMock(return_value=None),
        ),
        patch(
            "utils.market_hours.log_calendar_coverage_warning",
            return_value={
                "ok": False,
                "source": "nyse_rules",
                "verified_through_year": 2029,
                "current_year": 2030,
                "next_year": 2031,
                "missing_years": [2030, 2031],
                "holidays_current_year": [],
                "holidays_next_year": [],
                "early_closes_modeled_locally": False,
                "early_closes_note": "use alpaca clock",
                "warning": warning,
            },
        ),
        patch("apis.routes.ops._lease_status", AsyncMock(return_value={})),
        patch("apis.routes.ops._client_stop_watch_status", AsyncMock(return_value={})),
    ):
        body = await ops_routes.ops_status(session)

    assert body["market_calendar"]["ok"] is False
    assert any("2030" in w for w in body["warnings"])
    get_settings.cache_clear()
