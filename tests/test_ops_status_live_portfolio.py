"""ops/status deposited_base must anchor to Alpaca LIVE, never first SQL row."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base, PortfolioORM
from database.repositories.portfolio_repository import PortfolioRepository
from domain.enums import PortfolioMode, StrategyType
from domain.entities import Portfolio
from services.deposited_capital_service import CANONICAL_SOURCE, DepositedBase, reset_deposited_cache

LIVE_ID = "13d780aa-7c82-42d4-938b-62584193d33d"
NEXBUY_ID = "b12d4cdc-0404-46e4-8e35-7cafd5e1a8e8"


def _orm(
    *,
    portfolio_id: str,
    name: str,
    org_id: str | None,
    initial_capital: float,
    created_at: datetime,
) -> PortfolioORM:
    return PortfolioORM(
        id=portfolio_id,
        org_id=org_id,
        name=name,
        strategy=StrategyType.GROWTH.value,
        mode=PortfolioMode.REAL.value,
        initial_capital=initial_capital,
        cash=initial_capital,
        positions_json="[]",
        created_at=created_at,
        updated_at=created_at,
    )


@pytest.fixture(autouse=True)
def _clear_deposited_cache():
    reset_deposited_cache()
    yield
    reset_deposited_cache()


@pytest.mark.asyncio
async def test_get_for_ops_prefers_alpaca_live_over_earlier_nexbuy_row():
    """NEXBUY inserted first (would win under rows[0]); status must still pick LIVE 21.74."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    t0 = datetime(2026, 8, 8, tzinfo=timezone.utc)
    t1 = datetime(2026, 9, 1, tzinfo=timezone.utc)
    async with factory() as session:
        # Insert NEXBUY first so unordered SELECT would surface it as rows[0].
        session.add(
            _orm(
                portfolio_id=NEXBUY_ID,
                name="Portafolio NEXBUY",
                org_id="legacy-nexbuy",
                initial_capital=1000.0,
                created_at=t0,
            )
        )
        await session.commit()
        session.add(
            _orm(
                portfolio_id=LIVE_ID,
                name="Alpaca LIVE",
                org_id="monarch",
                initial_capital=21.74,
                created_at=t1,
            )
        )
        await session.commit()

        repo = PortfolioRepository(session)
        unordered = await repo.list_all()
        assert len(unordered) == 2
        # Document the historical failure mode when present.
        if unordered[0].id == NEXBUY_ID:
            assert unordered[0].initial_capital == 1000.0

        chosen = await repo.get_for_ops_deposited_status()
        assert chosen is not None
        assert chosen.id == LIVE_ID
        assert chosen.initial_capital == 21.74
        assert chosen.name == "Alpaca LIVE"
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_for_ops_honors_live_portfolio_id_env(monkeypatch):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    other_id = str(uuid4())
    async with factory() as session:
        session.add(
            _orm(
                portfolio_id=other_id,
                name="Alpaca LIVE",
                org_id="monarch",
                initial_capital=21.74,
                created_at=now,
            )
        )
        session.add(
            _orm(
                portfolio_id=LIVE_ID,
                name="Desk Mirror",
                org_id="monarch",
                initial_capital=21.74,
                created_at=now,
            )
        )
        await session.commit()
        chosen = await PortfolioRepository(session).get_for_ops_deposited_status(
            live_portfolio_id=LIVE_ID,
        )
        assert chosen is not None
        assert chosen.id == LIVE_ID
        assert chosen.name == "Desk Mirror"
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_for_ops_falls_back_to_monarch_org_when_name_missing():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    t0 = datetime(2026, 8, 8, tzinfo=timezone.utc)
    t1 = datetime(2026, 9, 1, tzinfo=timezone.utc)
    async with factory() as session:
        session.add(
            _orm(
                portfolio_id=NEXBUY_ID,
                name="Portafolio NEXBUY",
                org_id="legacy-nexbuy",
                initial_capital=1000.0,
                created_at=t0,
            )
        )
        session.add(
            _orm(
                portfolio_id=LIVE_ID,
                name="Portafolio CEO",
                org_id="monarch",
                initial_capital=21.74,
                created_at=t1,
            )
        )
        await session.commit()
        chosen = await PortfolioRepository(session).get_for_ops_deposited_status()
        assert chosen is not None
        assert chosen.org_id == "monarch"
        assert chosen.initial_capital == 21.74
    await engine.dispose()


@pytest.mark.asyncio
async def test_ops_status_portfolio_initial_ignores_nexbuy_first_row(monkeypatch):
    """End-to-end: NEXBUY first in list_all must not become deposited_base.portfolio_initial."""
    from apis.routes import ops as ops_routes
    from config.settings import get_settings

    monkeypatch.setenv("DEPOSITED_BASE_USD", "21.76")
    get_settings.cache_clear()

    nexbuy = Portfolio(
        id=NEXBUY_ID,
        org_id="legacy-nexbuy",
        name="Portafolio NEXBUY",
        strategy=StrategyType.GROWTH,
        initial_capital=1000.0,
        cash=1000.0,
    )
    live = Portfolio(
        id=LIVE_ID,
        org_id="monarch",
        name="Alpaca LIVE",
        strategy=StrategyType.GROWTH,
        initial_capital=21.74,
        cash=15.0,
    )

    captured: dict[str, float | None] = {}

    async def _capture_get_deposited_base(*, force: bool = False, portfolio_initial=None):
        captured["portfolio_initial"] = portfolio_initial
        return DepositedBase(
            amount=21.76,
            source=CANONICAL_SOURCE,
            floor_5pct=20.67,
            buy_allowed=True,
            warnings=(),
            portfolio_initial=float(portfolio_initial) if portfolio_initial else None,
        )

    session = MagicMock()
    ks = SimpleNamespace(model_dump=lambda mode="json": {"active": False})
    auto = SimpleNamespace(
        can_auto_trade_async=AsyncMock(return_value=(False, "live_entries_disabled")),
        policy=lambda: SimpleNamespace(model_dump=lambda mode="json": {}),
    )
    flags = SimpleNamespace(get_json=AsyncMock(return_value={}))

    async def _list_all(org_id: str | None = None):
        # NEXBUY first — the old ops/status bug path.
        return [nexbuy, live]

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
            side_effect=_capture_get_deposited_base,
        ),
        patch.object(PortfolioRepository, "list_all", _list_all),
    ):
        body = await ops_routes.ops_status(session)

    assert captured["portfolio_initial"] == 21.74
    assert body["deposited_base"]["portfolio_initial"] == 21.74
    assert body["deposited_base"]["amount"] == 21.76
    assert not any("1000" in str(w) for w in body.get("warnings") or [])

    get_settings.cache_clear()
    monkeypatch.delenv("DEPOSITED_BASE_USD", raising=False)
    get_settings.cache_clear()
