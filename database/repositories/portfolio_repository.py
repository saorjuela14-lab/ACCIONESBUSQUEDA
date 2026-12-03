"""Portfolio repository (org-scoped)."""

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import PortfolioORM
from domain.entities import Portfolio, PortfolioPosition
from domain.enums import PortfolioMode, StrategyType


class PortfolioRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    def _to_entity(self, row: PortfolioORM) -> Portfolio:
        positions = [PortfolioPosition(**p) for p in json.loads(row.positions_json)]
        mode_raw = getattr(row, "mode", None) or "real"
        try:
            mode = PortfolioMode(mode_raw)
        except ValueError:
            mode = PortfolioMode.REAL
        return Portfolio(
            id=row.id,
            org_id=getattr(row, "org_id", None),
            name=row.name,
            strategy=StrategyType(row.strategy),
            mode=mode,
            initial_capital=row.initial_capital,
            cash=row.cash,
            positions=positions,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def _org_clause(self, org_id: str | None):
        if org_id is None:
            return None
        return PortfolioORM.org_id == org_id

    async def create(self, portfolio: Portfolio) -> Portfolio:
        orm = PortfolioORM(
            id=portfolio.id,
            org_id=portfolio.org_id,
            name=portfolio.name,
            strategy=portfolio.strategy.value,
            mode=portfolio.mode.value,
            initial_capital=portfolio.initial_capital,
            cash=portfolio.cash,
            positions_json=json.dumps([p.model_dump() for p in portfolio.positions]),
            created_at=portfolio.created_at,
            updated_at=portfolio.updated_at,
        )
        self._session.add(orm)
        await self._session.commit()
        return portfolio

    async def list_all(self, org_id: str | None = None) -> list[Portfolio]:
        q = select(PortfolioORM)
        clause = self._org_clause(org_id)
        if clause is not None:
            q = q.where(clause)
        result = await self._session.execute(q)
        return [self._to_entity(row) for row in result.scalars().all()]

    async def get_for_ops_deposited_status(
        self,
        *,
        live_portfolio_id: str | None = None,
        live_name: str = "Alpaca LIVE",
        live_org_id: str = "monarch",
    ) -> Portfolio | None:
        """Deterministic LIVE desk row for ops/status deposited_base comparison.

        Order of preference (never depends on SQL row order):
        1. Explicit LIVE_PORTFOLIO_ID / live_portfolio_id
        2. Exact name match (prefer live_org_id, then stable id)
        3. Any portfolio under live_org_id (stable by name, then id)
        """
        pid = (live_portfolio_id or "").strip()
        if pid:
            found = await self.get_by_id(pid)
            if found is not None:
                return found

        rows = await self.list_all()
        if not rows:
            return None

        named = [r for r in rows if (r.name or "").strip() == live_name]
        if named:
            named.sort(key=lambda p: (0 if p.org_id == live_org_id else 1, p.id or ""))
            return named[0]

        by_org = [r for r in rows if (r.org_id or "") == live_org_id]
        if by_org:
            by_org.sort(key=lambda p: ((p.name or ""), p.id or ""))
            return by_org[0]
        return None

    async def get_by_id(self, portfolio_id: str, org_id: str | None = None) -> Portfolio | None:
        q = select(PortfolioORM).where(PortfolioORM.id == portfolio_id)
        clause = self._org_clause(org_id)
        if clause is not None:
            q = q.where(clause)
        result = await self._session.execute(q)
        row = result.scalar_one_or_none()
        return self._to_entity(row) if row else None

    async def update(self, portfolio: Portfolio) -> Portfolio:
        result = await self._session.execute(
            select(PortfolioORM).where(PortfolioORM.id == portfolio.id)
        )
        row = result.scalar_one_or_none()
        if not row:
            raise ValueError(f"Portfolio {portfolio.id} not found")
        if portfolio.org_id and getattr(row, "org_id", None) and row.org_id != portfolio.org_id:
            raise ValueError("Portfolio pertenece a otra empresa")
        row.cash = portfolio.cash
        row.positions_json = json.dumps([p.model_dump() for p in portfolio.positions])
        row.updated_at = portfolio.updated_at
        if portfolio.org_id and not getattr(row, "org_id", None):
            row.org_id = portfolio.org_id
        await self._session.commit()
        return portfolio
