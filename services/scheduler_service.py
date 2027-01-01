"""Cloud scheduler — market reports, watchlist scans, daily reports, memory evaluation."""

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from agents.market_monitor import MarketMonitor
from config.settings import get_settings
from database.engine import get_session, init_db
from database.repositories.alert_repository import AlertRepository
from database.repositories.daily_trade_repository import DailyTradeRepository
from database.repositories.investment_memory_repository import InvestmentMemoryRepository
from database.repositories.report_repository import ReportRepository
from database.repositories.watchlist_repository import WatchlistRepository
from database.repositories.watchlist_snapshot_repository import WatchlistSnapshotRepository
from domain.enums import MarketSession
from providers.macro.factory import get_macro_provider
from providers.market.factory import get_market_provider
from providers.news.factory import get_news_provider
from reports.writer import ReportWriter
from services.alert_service import AlertService
from services.autopilot_schedule import (
    AUTOPILOT_CLOCK_OFFSET_SECONDS,
    AUTOPILOT_MISFIRE_GRACE_SECONDS,
    AUTOPILOT_RECOVERY_DELAY_SECONDS,
    LAST_CYCLE_FLAG,
    make_autopilot_trigger,
    parse_last_cycle_at,
    should_run_startup_recovery,
)
from services.company_discovery_service import CompanyDiscoveryService
from services.daily_report_service import DailyReportService
from services.daily_trade_recommendation_service import DailyTradeRecommendationService
from services.memory_evaluation_service import MemoryEvaluationService
from services.push_notification_service import PushNotificationService
from services.watchlist_monitor_service import WatchlistMonitorService
from utils.logging import get_logger
from utils.market_hours import is_market_open, should_run_automation

logger = get_logger(__name__)

SESSION_MAP = {
    "08:30": MarketSession.PRE_MARKET,
    "11:30": MarketSession.MID_SESSION,
    "15:00": MarketSession.POWER_HOUR,
    "17:30": MarketSession.POST_MARKET,
}


class SchedulerService:
    def __init__(self) -> None:
        self._settings = get_settings()
        self._scheduler = AsyncIOScheduler(timezone=ZoneInfo(self._settings.market_timezone))
        self._writer = ReportWriter()

    async def _build_daily_report_service(self, session) -> DailyReportService:
        market = get_market_provider()
        macro = get_macro_provider()
        news = get_news_provider()
        alert_repo = AlertRepository(session)
        return DailyReportService(
            market_monitor=MarketMonitor(market, macro),
            watchlist_monitor=WatchlistMonitorService(
                WatchlistRepository(session),
                WatchlistSnapshotRepository(session),
                AlertService(alert_repo, self._settings.alert_cooldown_hours),
                market,
                news,
                org_id="monarch",
            ),
            report_repo=ReportRepository(session),
            alert_repo=alert_repo,
            watchlist_repo=WatchlistRepository(session),
            market_provider=market,
        )

    async def _run_market_report(self, session_type: MarketSession) -> None:
        if not should_run_automation():
            logger.info("scheduler.skipped", job="market_report", reason="outside_automation_hours")
            return

        market = get_market_provider()
        macro = get_macro_provider()
        monitor = MarketMonitor(market, macro)
        report = await monitor.generate_market_report(session_type)

        async for session in get_session():
            repo = ReportRepository(session)
            await repo.save_market_report(report)
            break

        self._writer.write_market_report(report)
        logger.info(
            "scheduler.market_report",
            session=session_type.value,
            strong=report.strong_sectors,
            weak=report.weak_sectors,
        )

    async def _run_watchlist_scan(self) -> None:
        if not should_run_automation():
            return

        async for session in get_session():
            market = get_market_provider()
            news = get_news_provider()
            alert_repo = AlertRepository(session)
            monitor = WatchlistMonitorService(
                WatchlistRepository(session),
                WatchlistSnapshotRepository(session),
                AlertService(alert_repo, self._settings.alert_cooldown_hours),
                market,
                news,
                org_id="monarch",
            )
            result = await monitor.scan_all()
            logger.info("scheduler.watchlist_scan", **{k: v for k, v in result.items() if k != "changes"})
            break

    async def _run_daily_trade_recommendations(self, session_label: str) -> None:
        if not should_run_automation():
            logger.info("scheduler.skipped", job="daily_trade", reason="outside_automation_hours")
            return

        async for session in get_session():
            market = get_market_provider()
            discovery = CompanyDiscoveryService(market_provider=market)
            from services.analysis_factory import build_analysis_service

            service = DailyTradeRecommendationService(
                market_provider=market,
                discovery_service=discovery,
                trade_repo=DailyTradeRepository(session),
                analysis_service=build_analysis_service(session),
            )
            report = await service.generate(
                session=session_label,
                persist=True,
                exclude_tickers=await self._lesson_excludes(session),
            )
            logger.info(
                "scheduler.daily_trade",
                session=session_label,
                picks=len(report.picks),
                regime=report.market_regime,
                macro_mode=report.macro_mode,
            )
            if self._settings.push_daily_trades and (report.picks or report.macro_mode == "crisis"):
                push = PushNotificationService()
                if push.any_channel_configured:
                    lines = [
                        f"• {p.ticker} ({p.action}) — {p.rationale[:80]}"
                        for p in report.picks[:6]
                    ]
                    body = (
                        f"Sesión: {session_label}\n"
                        f"Régimen: {report.market_regime} | Macro: {report.macro_mode}\n"
                        f"{(report.macro_thesis or '')[:200]}\n\n"
                        + ("\n".join(lines) if lines else "Sin compras (filtro riesgo/macro).")
                    )
                    await push.notify_message("Recomendaciones corto plazo", body)

            if self._settings.auto_execute_trades and report.picks:
                await self._maybe_auto_execute(report, session)
            break

    async def _lesson_excludes(self, session) -> list[str]:
        try:
            from services.desk_learning_service import DeskLearningService

            return await DeskLearningService(session).avoid_tickers()
        except Exception:
            return []

    async def _maybe_auto_execute(self, report, session) -> None:
        from services.auto_execute_service import AutoExecuteService

        result = await AutoExecuteService(session).run_from_picks(report.picks, actor="scheduler")
        logger.info("scheduler.auto_execute", **{k: v for k, v in result.items() if k != "warnings"})
        if self._settings.push_daily_trades and not result.get("skipped"):
            push = PushNotificationService()
            if push.any_channel_configured:
                await push.notify_message(
                    "Auto-execute",
                    f"paper={result.get('paper')} OK={result.get('submitted')} "
                    f"FAIL={result.get('failed')} · {result.get('mode_reason')}",
                )

    async def _run_lifecycle_scan(self) -> None:
        if not self._settings.lifecycle_enabled:
            return
        if not should_run_automation():
            return
        async for session in get_session():
            from services.db_lease import (
                LEASE_LIFECYCLE,
                LeaseHeartbeat,
                acquire_lease,
                release_lease,
                run_owner,
            )
            from services.position_lifecycle_service import PositionLifecycleService

            owner = run_owner()
            try:
                snap = await acquire_lease(session, name=LEASE_LIFECYCLE, owner=owner)
            except Exception as exc:
                logger.warning("scheduler.lifecycle_lease_failed", error=str(exc))
                break
            if not snap.acquired:
                logger.info(
                    "scheduler.lifecycle_lease_held",
                    owner=snap.owner,
                    misses=snap.misses_consecutive,
                )
                break
            hb = LeaseHeartbeat(name=LEASE_LIFECYCLE, owner=owner)
            await hb.start()
            try:
                if hb.lost or not await hb.still_mine():
                    logger.warning("scheduler.lifecycle_lease_lost_before_scan")
                    break
                report = await PositionLifecycleService(session).scan(
                    execute_exits=self._settings.lifecycle_auto_exit
                )
                logger.info(
                    "scheduler.lifecycle",
                    positions=report.positions,
                    exits=report.exits,
                    warnings=len(report.warnings),
                )
                if report.exits and self._settings.push_daily_trades:
                    push = PushNotificationService()
                    if push.any_channel_configured:
                        await push.notify_message(
                            "Lifecycle exits",
                            "Cerradas: " + ", ".join(report.exits),
                        )
            finally:
                try:
                    await hb.stop()
                except Exception:
                    pass
                await release_lease(session, name=LEASE_LIFECYCLE, owner=owner)
            break

    async def _run_reconcile(self) -> None:
        if not should_run_automation():
            return
        async for session in get_session():
            from services.reconcile_service import ReconcileService

            report = await ReconcileService(session).reconcile(
                sync=self._settings.reconcile_auto_sync
            )
            logger.info(
                "scheduler.reconcile",
                diffs=len(report.diffs),
                synced=report.synced,
                portfolio_id=report.portfolio_id,
            )
            # Wake-path catch-up: cloud may sleep through exact cron minute
            if self._settings.whatsapp_briefing_enabled:
                from services.status_briefing_catchup_service import StatusBriefingCatchupService

                await StatusBriefingCatchupService(session).catch_up(via="reconcile_catchup")
            break

    async def _run_intraday_flat(self) -> None:
        if not self._settings.intraday_only_enabled:
            return
        if not should_run_automation():
            return
        async for session in get_session():
            from services.intraday_flat_service import IntradayFlatService

            result = await IntradayFlatService(session).run(
                force=True,
                reason="scheduled_eod_flat",
                actor="scheduler_eod",
            )
            logger.info(
                "scheduler.intraday_flat",
                skipped=result.get("skipped"),
                closed=len(result.get("closed") or []),
                carried=len(result.get("carried") or []),
                reason=result.get("reason"),
                message=result.get("message"),
            )
            if ((result.get("closed") or []) or (result.get("carried") or [])) and self._settings.push_daily_trades:
                push = PushNotificationService()
                if push.any_channel_configured:
                    closed_syms = ", ".join(c.get("symbol", "?") for c in (result.get("closed") or [])) or "—"
                    carry_syms = ", ".join(c.get("symbol", "?") for c in (result.get("carried") or [])) or "—"
                    await push.notify_message(
                        "EOD smart flat",
                        f"Aseguradas: {closed_syms} · Carry rojo overnight: {carry_syms}",
                    )
            break

    async def _automation_window_open(self) -> bool:
        """Broker-first trading-day gate; local hours 08:00–18:00 ET as window.

        Falls back to local NYSE rules when Alpaca clock is unavailable.
        """
        try:
            from utils.market_session import resolve_should_run_automation

            resolved = await resolve_should_run_automation()
            if not resolved.get("should_run"):
                logger.info(
                    "scheduler.automation_window_closed",
                    source=resolved.get("source"),
                    is_trading_day=resolved.get("is_trading_day"),
                    local_should_run=resolved.get("local_should_run"),
                )
            return bool(resolved.get("should_run"))
        except Exception as exc:
            logger.warning(
                "scheduler.automation_window_resolve_failed",
                error=str(exc)[:200],
            )
            return should_run_automation()

    async def _run_autopilot(self) -> None:
        if not await self._automation_window_open():
            return
        async for session in get_session():
            from services.autopilot_service import AutopilotService

            result = await AutopilotService(session).run(actor="scheduler_autopilot")
            logger.info(
                "scheduler.autopilot",
                aborted=result.get("aborted"),
                picks=(result.get("recommendations") or {}).get("picks"),
                exits=(result.get("lifecycle") or {}).get("exits"),
            )
            break

    async def _maybe_run_autopilot_recovery(self) -> None:
        """One-shot after boot: fill a missed cycle without racing cold start.

        Goes through ``_run_autopilot`` → ``AutopilotService.run`` so the same
        replica lease applies as the clock-aligned ticks.
        """
        try:
            from utils.market_session import resolve_market_open

            market_open = bool((await resolve_market_open()).get("is_open"))
        except Exception:
            market_open = is_market_open()
        last_at = None
        try:
            from database.repositories.ops_repository import OpsFlagRepository

            async for session in get_session():
                payload = await OpsFlagRepository(session).get_json(LAST_CYCLE_FLAG)
                last_at = parse_last_cycle_at(payload)
                break
        except Exception as exc:
            logger.warning(
                "scheduler.autopilot_recovery.last_cycle_failed",
                error=str(exc)[:200],
            )
            last_at = None

        now = datetime.now(timezone.utc)
        interval = self._settings.effective_autopilot_interval_minutes or 10
        if not should_run_startup_recovery(
            market_open=market_open,
            last_at=last_at,
            now=now,
            max_age_minutes=interval,
        ):
            logger.info(
                "scheduler.autopilot_recovery.skipped",
                market_open=market_open,
                last_at=last_at.isoformat() if last_at else None,
            )
            return

        age_s = None if last_at is None else int((now - last_at).total_seconds())
        logger.info(
            "scheduler.autopilot_recovery.run",
            last_at=last_at.isoformat() if last_at else None,
            age_s=age_s,
        )
        await self._run_autopilot()

    async def _run_daily_report(self) -> None:
        async for session in get_session():
            service = await self._build_daily_report_service(session)
            await service.generate_daily_report()
            break

        async for session in get_session():
            memory_svc = MemoryEvaluationService(
                InvestmentMemoryRepository(session),
                get_market_provider(),
            )
            await memory_svc.evaluate_pending()
            break

        if get_settings().multiasset_beta_enabled:
            async for session in get_session():
                from services.multiasset.trade_tracker import MultiAssetTradeTracker

                hours = float(get_settings().multiasset_eval_hours or 24)
                result = await MultiAssetTradeTracker(session).evaluate_open_mtm(
                    min_age_hours=hours
                )
                logger.info("scheduler.multiasset_mtm", **result)
                break

    async def _run_daily_learning(self, via: str = "close") -> None:
        """Evaluate ready theses and persist 24h lessons before the next open."""
        async for session in get_session():
            memory_svc = MemoryEvaluationService(
                InvestmentMemoryRepository(session),
                get_market_provider(),
            )
            result = await memory_svc.evaluate_pending()
            from services.trade_close_review_service import TradeCloseReviewService

            closes = await TradeCloseReviewService(session).review_unreviewed_closes()
            logger.info(
                "scheduler.daily_learning",
                via=via,
                evaluated=result.get("evaluated"),
                incorrect=result.get("incorrect"),
                avoid=result.get("avoid_tickers"),
                close_reviews=len(closes),
            )
            break

    async def _run_multiasset_autopilot(self) -> None:
        if not self._settings.multiasset_beta_enabled:
            return
        if not getattr(self._settings, "multiasset_autopilot_enabled", True):
            return
        async for session in get_session():
            from services.multiasset.autopilot import MultiAssetAutopilotService

            result = await MultiAssetAutopilotService(session).run(actor="scheduler")
            logger.info(
                "scheduler.multiasset_autopilot",
                skipped=result.get("skipped"),
                deployable=result.get("deployable_usd"),
                desks=list((result.get("desks") or {}).keys()),
            )
            break

    async def _run_status_briefing(self, session_kind: str) -> None:
        """WhatsApp/Telegram portfolio status at market open or close."""
        if not self._settings.whatsapp_briefing_enabled:
            return
        kind = session_kind if session_kind in ("open", "lunch", "close") else "manual"
        if kind == "manual":
            from services.daily_status_briefing_service import DailyStatusBriefingService

            result = await DailyStatusBriefingService().send("manual")
            logger.info("scheduler.status_briefing", session=kind, **{
                k: v for k, v in result.items() if k != "title"
            })
            return

        async for session in get_session():
            from services.status_briefing_catchup_service import StatusBriefingCatchupService

            result = await StatusBriefingCatchupService(session).send_if_needed(
                kind,  # type: ignore[arg-type]
                via="cron",
                force=False,
            )
            logger.info("scheduler.status_briefing", session=kind, result=result)
            break

    async def _run_status_briefing_catchup(self) -> None:
        """Silent recovery only: sends a slot if cron was missed — never re-sends."""
        if not self._settings.whatsapp_briefing_enabled:
            return
        async for session in get_session():
            from services.status_briefing_catchup_service import StatusBriefingCatchupService

            result = await StatusBriefingCatchupService(session).catch_up(via="interval_catchup")
            delivered = False
            for v in result.values():
                if isinstance(v, dict) and (v.get("whatsapp") or v.get("telegram")):
                    delivered = True
                    break
            if delivered:
                logger.info("scheduler.status_briefing_catchup", **result)
            break

    def start(self) -> None:
        tz = ZoneInfo(self._settings.market_timezone)
        for time_str in self._settings.report_schedule:
            session = SESSION_MAP.get(time_str, MarketSession.MID_SESSION)
            hour, minute = time_str.split(":")
            self._scheduler.add_job(
                self._run_market_report,
                CronTrigger(hour=int(hour), minute=int(minute), timezone=tz),
                args=[session],
                id=f"market_report_{time_str}",
                replace_existing=True,
            )

        # Daily short-term trade recommendations at pre-market and mid-session
        trade_session_map = {
            "08:30": "pre_market",
            "11:30": "mid_session",
        }
        for time_str in self._settings.daily_trade_schedule:
            session_label = trade_session_map.get(time_str, "pre_market")
            hour, minute = time_str.split(":")
            self._scheduler.add_job(
                self._run_daily_trade_recommendations,
                CronTrigger(hour=int(hour), minute=int(minute), timezone=tz),
                args=[session_label],
                id=f"daily_trade_{time_str}",
                replace_existing=True,
            )

        # Daily investment report + memory evaluation at post-market (17:30)
        self._scheduler.add_job(
            self._run_daily_report,
            CronTrigger(hour=17, minute=30, timezone=tz),
            id="daily_investment_report",
            replace_existing=True,
        )

        # Same-day learning after cash close (before next open picks at 08:30)
        self._scheduler.add_job(
            self._run_daily_learning,
            CronTrigger(hour=16, minute=10, timezone=tz),
            args=["close"],
            id="daily_learning_close",
            replace_existing=True,
            misfire_grace_time=90 * 60,
            coalesce=True,
        )
        self._scheduler.add_job(
            self._run_daily_learning,
            CronTrigger(hour=8, minute=15, timezone=tz),
            args=["pre_open"],
            id="daily_learning_pre_open",
            replace_existing=True,
            misfire_grace_time=45 * 60,
            coalesce=True,
        )

        # Exactly 3 WhatsApp/Telegram status messages: open, lunch, close (ET)
        briefing_kind = {
            "09:35": "open",
            "09:30": "open",
            "12:30": "lunch",
            "12:00": "lunch",
            "13:00": "lunch",
            "16:05": "close",
            "16:00": "close",
        }
        for time_str in self._settings.whatsapp_briefing_schedule:
            hour, minute = time_str.split(":")
            h = int(hour)
            if time_str in briefing_kind:
                kind = briefing_kind[time_str]
            elif h < 11:
                kind = "open"
            elif h < 15:
                kind = "lunch"
            else:
                kind = "close"
            self._scheduler.add_job(
                self._run_status_briefing,
                CronTrigger(hour=h, minute=int(minute), timezone=tz),
                args=[kind],
                id=f"status_briefing_{time_str}",
                replace_existing=True,
                # Survive short sleeps / deploys around the exact minute
                misfire_grace_time=90 * 60,
                coalesce=True,
            )

        # Silent catch-up (does NOT spam — only fills a missed slot once)
        self._scheduler.add_job(
            self._run_status_briefing_catchup,
            IntervalTrigger(minutes=10),
            id="status_briefing_catchup",
            replace_existing=True,
            misfire_grace_time=9 * 60,
            coalesce=True,
        )

        # Watchlist scan every N minutes during market hours
        self._scheduler.add_job(
            self._run_watchlist_scan,
            IntervalTrigger(minutes=self._settings.watchlist_scan_interval_minutes),
            id="watchlist_scan",
            replace_existing=True,
        )

        # Position lifecycle (trailing / time-stop / thesis exit)
        if self._settings.lifecycle_enabled:
            self._scheduler.add_job(
                self._run_lifecycle_scan,
                IntervalTrigger(minutes=self._settings.lifecycle_scan_interval_minutes),
                id="lifecycle_scan",
                replace_existing=True,
            )

        # Intraday-only EOD flatten (default 15:40 ET) + misfire grace for host sleep
        if self._settings.intraday_only_enabled:
            flat_hhmm = (self._settings.intraday_flat_cron or "15:40").strip()
            try:
                fh, fm = flat_hhmm.split(":")
                self._scheduler.add_job(
                    self._run_intraday_flat,
                    CronTrigger(hour=int(fh), minute=int(fm), timezone=tz),
                    id="intraday_eod_flat",
                    replace_existing=True,
                    misfire_grace_time=45 * 60,
                    coalesce=True,
                )
            except Exception as exc:
                logger.warning("scheduler.intraday_flat_cron_invalid", value=flat_hhmm, error=str(exc))

        # Continuous Alpaca ↔ DB reconcile
        self._scheduler.add_job(
            self._run_reconcile,
            IntervalTrigger(minutes=self._settings.reconcile_interval_minutes),
            id="reconcile_books",
            replace_existing=True,
        )

        # Full firm autopilot — clock-aligned (:00/:10/:20 + offset), not from boot.
        autopilot_every = self._settings.effective_autopilot_interval_minutes
        if autopilot_every > 0:
            self._scheduler.add_job(
                self._run_autopilot,
                make_autopilot_trigger(
                    interval_minutes=autopilot_every,
                    offset_seconds=AUTOPILOT_CLOCK_OFFSET_SECONDS,
                    tz=tz,
                ),
                id="firm_autopilot",
                replace_existing=True,
                misfire_grace_time=AUTOPILOT_MISFIRE_GRACE_SECONDS,
                coalesce=True,
                max_instances=1,
            )
            # Catch-up ~45s after boot so a FastAPI Cloud restart does not wait
            # a full interval. The job itself no-ops if the last cycle is fresh.
            self._scheduler.add_job(
                self._maybe_run_autopilot_recovery,
                DateTrigger(
                    run_date=datetime.now(tz)
                    + timedelta(seconds=AUTOPILOT_RECOVERY_DELAY_SECONDS)
                ),
                id="firm_autopilot_recovery",
                replace_existing=True,
                misfire_grace_time=AUTOPILOT_MISFIRE_GRACE_SECONDS,
                coalesce=True,
                max_instances=1,
            )

        # Multi-asset beta desks (gold / forex / crypto) — capital-aware paper/sim loop
        if (
            self._settings.multiasset_beta_enabled
            and getattr(self._settings, "multiasset_autopilot_enabled", True)
        ):
            ma_every = int(
                getattr(self._settings, "multiasset_autopilot_interval_minutes", 30) or 30
            )
            if ma_every > 0:
                self._scheduler.add_job(
                    self._run_multiasset_autopilot,
                    IntervalTrigger(minutes=ma_every),
                    id="multiasset_autopilot",
                    replace_existing=True,
                    misfire_grace_time=20 * 60,
                    coalesce=True,
                )

        self._register_client_stop_watch()

        self._scheduler.start()
        logger.info(
            "scheduler.started",
            report_times=self._settings.report_schedule,
            trade_times=self._settings.daily_trade_schedule,
            watchlist_interval=self._settings.watchlist_scan_interval_minutes,
            lifecycle_interval=self._settings.lifecycle_scan_interval_minutes,
            reconcile_interval=self._settings.reconcile_interval_minutes,
            autopilot_interval=autopilot_every,
            autopilot_clock_offset_s=AUTOPILOT_CLOCK_OFFSET_SECONDS if autopilot_every > 0 else None,
            autopilot_recovery_delay_s=AUTOPILOT_RECOVERY_DELAY_SECONDS if autopilot_every > 0 else None,
            firm_autonomy=self._settings.firm_autonomy,
            whatsapp_briefing=self._settings.whatsapp_briefing_schedule,
            multiasset_autopilot_interval=getattr(
                self._settings, "multiasset_autopilot_interval_minutes", None
            ),
        )

    async def _run_client_stop_watch(self) -> None:
        from services.protection.stop_watch_job import run_stop_watch_tick

        rep = await run_stop_watch_tick(settings=self._settings)
        logger.info("scheduler.client_stop_watch", **{k: v for k, v in rep.items() if k != "actions"})

    async def _run_client_stop_watch_staleness(self) -> None:
        from services.protection.stop_watch_job import stop_watch_staleness_check

        await stop_watch_staleness_check(settings=self._settings)

    def _register_client_stop_watch(self) -> None:
        """Client stop/TP watcher inside the app. Only when CLIENT_STOP_WATCH_ENABLED=true."""
        from services.protection.stop_watch_job import job_enabled

        if not job_enabled(self._settings):
            return
        every = max(5, int(getattr(self._settings, "client_stop_watch_job_interval_s", 20) or 20))
        self._scheduler.add_job(
            self._run_client_stop_watch,
            IntervalTrigger(seconds=every),
            id="client_stop_watch",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=every,
        )
        self._scheduler.add_job(
            self._run_client_stop_watch_staleness,
            IntervalTrigger(seconds=60),
            id="client_stop_watch_staleness",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )

    def stop(self) -> None:
        self._scheduler.shutdown(wait=False)


async def start_scheduler() -> SchedulerService:
    await init_db(attempt_delays=(0,))
    scheduler = SchedulerService()
    scheduler.start()
    return scheduler
