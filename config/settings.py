"""Application settings loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Central configuration for the investment committee platform."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Monarch Capital"
    app_env: Literal["development", "staging", "production"] = Field(
        default="development",
        validation_alias=AliasChoices("APP_ENV", "ENVIRONMENT", "ENV"),
    )
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = Field(default=8000, validation_alias=AliasChoices("API_PORT", "PORT"))

    database_url: str = "sqlite+aiosqlite:///./data/nexbuy.db"
    redis_enabled: bool = False
    redis_url: str = ""
    cache_ttl_seconds: int = 300

    yfinance_enabled: bool = True
    finviz_enabled: bool = True  # finviz.com quotes (delayed) + news + discovery
    tradingview_enabled: bool = False
    tradingview_api_key: str = ""
    fred_api_key: str = ""
    polygon_api_key: str = ""
    polygon_api_base_url: str = "https://api.massive.com"
    alpha_vantage_api_key: str = ""
    news_api_key: str = ""
    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    dashboard_access_token: str = ""
    public_base_url: str = ""

    # Auth / B2B
    force_auth: bool = False  # require login even without desk token
    expose_api_docs: bool = False  # /docs in production
    company_bootstrap_email: str = ""
    company_bootstrap_password: str = ""
    company_bootstrap_name: str = "Empresa demo"

    # Voice assistant persona ("Viernes" — habla al jefe)
    voice_assistant_name: str = "Viernes"
    voice_boss_title: str = "jefe"
    voice_chat_enabled: bool = True
    voice_chat_max_history: int = 16

    # GitHub — optional: voice can open issues for product/code changes
    github_token: str = Field(
        default="",
        validation_alias=AliasChoices("GITHUB_TOKEN", "GH_TOKEN"),
    )
    github_repo: str = "saorjuela14-lab/ACCIONESBUSQUEDA"

    # Cursor Cloud Agents — Viernes can launch real coding agents (not OpenAI)
    # API key from https://cursor.com/dashboard/api → FastAPI Cloud env CURSOR_API_KEY
    cursor_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("CURSOR_API_KEY", "CURSOR_CLOUD_API_KEY"),
    )
    cursor_agent_enabled: bool = True
    cursor_agent_repo_url: str = "https://github.com/saorjuela14-lab/ACCIONESBUSQUEDA"
    cursor_agent_starting_ref: str = "main"
    cursor_agent_auto_create_pr: bool = True
    cursor_agent_model: str = ""  # empty = Cursor default; e.g. composer-2

    # ElevenLabs TTS — natural secretary / Friday voice (Spanish via multilingual)
    # Accepts ELEVENLABS_API_KEY or Cursor secret alias ELEVEN_LABS
    elevenlabs_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("ELEVENLABS_API_KEY", "ELEVEN_LABS"),
    )
    # Bella — professional, bright, warm (more natural than flash+Sarah)
    elevenlabs_voice_id: str = "hpp4J3VqNfWAUOO0d1Us"
    elevenlabs_model_id: str = "eleven_multilingual_v2"
    elevenlabs_output_format: str = "mp3_44100_128"
    elevenlabs_stability: float = 0.32
    elevenlabs_similarity: float = 0.85
    elevenlabs_style: float = 0.55

    # Provider rate limits (free tiers)
    polygon_daily_limit: int = 1000
    polygon_per_minute_limit: int = 5
    alpha_vantage_daily_limit: int = 25

    market_timezone: str = "America/New_York"
    report_times: str = "08:30,11:30,15:00,17:30"

    agent_weights_auto_calibrate: bool = True
    max_concentration_pct: float = 25.0

    scheduler_enabled: bool = True
    watchlist_scan_interval_minutes: int = 30
    daily_trade_sessions: str = "08:30,11:30"
    # Daily self-eval: same-session theses become ready after N hours (not 90 days).
    memory_evaluation_days: int = 1
    memory_evaluation_min_hours: float = 5.0
    memory_hit_pct: float = 1.5  # daily move that counts as a hit (5% is a 90-day bar)
    memory_avoid_hours: int = 24  # do not repeat false_long tickers until next open+
    memory_stagnation_avoid_hours: int = 168  # serial no-progress: 7d, not two sessions
    memory_stagnation_repeat_avoid_hours: int = 336  # ≥2 stagnations in window → 14d
    memory_stagnation_repeat_min_closes: int = 2
    memory_agent_error_hours: int = 168  # keep per-agent justification errors ~7 days
    alert_cooldown_hours: int = 24

    # Push notifications (optional)
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_alerts_enabled: bool = True
    alert_webhook_url: str = ""
    push_daily_trades: bool = True

    # WhatsApp status / briefing (CallMeBot | Meta Cloud API | Twilio)
    whatsapp_enabled: bool = True
    whatsapp_provider: str = "auto"  # auto | callmebot | meta | twilio
    whatsapp_phone: str = ""  # CallMeBot: digits e.g. 573001234567
    whatsapp_api_key: str = ""  # CallMeBot apikey
    whatsapp_token: str = ""  # Meta permanent access token
    whatsapp_phone_number_id: str = ""  # Meta phone number id
    whatsapp_to: str = ""  # Recipient E.164 for Meta/Twilio e.g. 573001234567
    whatsapp_api_version: str = "v21.0"
    whatsapp_template_name: str = ""  # optional Meta template for proactive msgs
    whatsapp_template_lang: str = "es"
    twilio_account_sid: str = ""
    twilio_auth_token: str = ""
    twilio_whatsapp_from: str = ""  # e.g. whatsapp:+14155238886
    whatsapp_briefing_enabled: bool = True
    # Exactly 3 desk messages per trading day (ET): open, lunch, close
    whatsapp_briefing_times: str = "09:35,12:30,16:05"

    # Alpaca Trading API — paper by default (opt into LIVE via env).
    # Compatible with https://github.com/alpacahq/cli env vars
    alpaca_api_key: str = ""
    alpaca_secret_key: str = ""
    alpaca_paper: bool = True
    # CLI-compatible: ALPACA_LIVE_TRADE=true → live (overrides alpaca_paper when set)
    alpaca_live_trade: bool | None = None
    alpaca_base_url: str = ""  # override; empty → api.alpaca.markets (live) or paper-api
    alpaca_data_base_url: str = "https://data.alpaca.markets"
    alpaca_data_feed: str = "iex"  # iex (free) | sip (paid) | delayed_sip
    # Canonical deposited base (Sergio: 21.76). Single source for brake, dashboard,
    # portfolios.initial_capital and ops/status. Missing → fail-closed for buys.
    deposited_base_usd: float | None = None
    deposited_base_cache_ttl_seconds: int = 600
    # Optional id of the LIVE desk portfolio for ops/status deposited_base comparison.
    # Fallback (in code): name "Alpaca LIVE", then org_id "monarch". Never first-row order.
    live_portfolio_id: str | None = None

    # Beta multi-asset paper (gold / forex ETF proxies / crypto) — isolated from firm LIVE equity
    multiasset_beta_enabled: bool = True
    alpaca_beta_api_key: str = ""  # paper keys; if empty and firm is paper, reuses ALPACA_API_KEY
    alpaca_beta_secret_key: str = ""
    alpaca_beta_paper: bool = True
    alpaca_beta_base_url: str = "https://paper-api.alpaca.markets"
    multiasset_beta_max_notional: float = 500.0
    # Client-side stop/TP ladder watcher (services/protection/stop_watch.py).
    # In-app scheduler job (stop_watch_job) runs ONLY when this is explicitly True.
    # Default False. LIVE also needs CLIENT_STOP_WATCH_LIVE_ACK=true (paper guard in stop_watch).
    client_stop_watch_enabled: bool = False
    client_stop_watch_job_interval_s: int = 20
    client_stop_watch_stale_alert_s: int = 120
    client_stop_watch_interval_s: int = 15
    client_stop_watch_heartbeat_max_s: int = 90
    client_stop_watch_broker_timeout_s: float = 20.0
    client_stop_watch_quote_timeout_s: float = 15.0
    crypto_backup_stop_limit_slippage_pct: float = 0.01
    # Hours before mark-to-market evaluates an open multi-asset trade brief
    multiasset_eval_hours: float = 24.0
    # Overnight / continuous paper autopilot for gold·forex·crypto desks
    multiasset_autopilot_enabled: bool = True
    multiasset_autopilot_interval_minutes: int = 15
    # False + ALPACA_BETA_* = órdenes paper reales
    multiasset_autopilot_dry_run: bool = False
    multiasset_sleeve_pct: float = 30.0  # % of paper equity for multi-asset sleeve
    multiasset_cash_reserve_pct: float = 15.0
    multiasset_max_open_per_desk: int = 0  # 0 = unlimited (strategy simulation)
    multiasset_min_score_buy: float = 12.0
    multiasset_min_confidence: float = 0.45
    # Crypto sim gates — aligned with equity micro softness
    multiasset_crypto_min_score_buy: float = 3.0
    multiasset_crypto_min_confidence: float = 0.30
    multiasset_crypto_max_notional: float = 25_000.0  # per name when capital redirected
    multiasset_fallback_equity: float = 10_000.0  # when paper account unread
    multiasset_sleeve_cap_usd: float = 5_000.0
    # When US market closed: 100% deployable capital → crypto (strategy simulation)
    multiasset_offhours_crypto_full_capital: bool = True
    multiasset_offhours_sleeve_pct: float = 100.0
    multiasset_offhours_cash_reserve_pct: float = 5.0
    # Aggressive paper risk (1x, no margin). Distinct from LIVE equity 2R book.
    multiasset_risk_pct_gold: float = 2.5
    multiasset_risk_pct_forex: float = 2.5
    multiasset_risk_pct_crypto: float = 3.0
    multiasset_max_daily_loss_pct: float = 6.0
    multiasset_max_weekly_loss_pct: float = 12.0
    multiasset_max_drawdown_pct: float = 20.0
    multiasset_trail_arm_r: float = 1.0
    multiasset_allow_leverage: bool = False
    multiasset_crypto_specialist_prescreen: float = 12.0

    # Client bank transfer INTO the shared firm Alpaca / operating account.
    # Do NOT send clients to app.alpaca.markets login — they only need deposit destination details.
    alpaca_funding_url: str = ""  # optional custom page; leave empty (never Alpaca login)
    alpaca_funding_account_name: str = "Monarch Capital"
    alpaca_funding_bank_name: str = ""
    alpaca_funding_routing_number: str = ""
    alpaca_funding_account_number: str = ""
    alpaca_funding_account_type: str = "Checking"
    alpaca_funding_swift: str = ""
    alpaca_funding_beneficiary: str = "Monarch Capital"
    alpaca_funding_instructions: str = ""  # optional; leave empty for a clean client UI
    alpaca_funding_wire_details: str = ""  # free-form extra lines if needed

    http_max_retries: int = 3
    http_retry_backoff: float = 1.5
    alpaca_broker_timeout_s: float = 30.0

    # Risk desk (hard gates on buys + recommendation sizing)
    risk_max_position_pct: float = 35.0
    risk_max_sector_pct: float = 40.0
    risk_max_gross_exposure_pct: float = 90.0
    risk_cash_reserve_pct: float = 10.0
    risk_max_daily_loss_pct: float = 5.0
    risk_max_open_positions: int = 8
    risk_require_stop_loss: bool = True
    risk_min_reward_risk: float = 1.2
    risk_off_size_mult: float = 0.35
    risk_crisis_block_buys: bool = True
    # Firm autonomy / auto-execute — OFF in code. Production must opt in via env.
    # Kill switch + committee unanimity + risk desk remain hard gates.
    firm_autonomy: bool = False
    auto_execute_trades: bool = False
    auto_execute_live: bool = False
    auto_execute_max_notional: float = 25.0
    auto_execute_require_market_open: bool = True
    auto_execute_paper_first: bool = True
    autopilot_interval_minutes: int = 10  # scheduled desk loop (0 = off)
    # LIVE stocks desk: new buys off by default. Stops/TP/trail/exits keep working.
    live_entries_enabled: bool = False
    live_max_entries_per_day: int = 1
    live_submit_fail_pause: int = 3
    # Accumulated brake vs deposited base (today $21.76 → floor $20.67 at 5%).
    deposited_brake_pct: float = 5.0

    # Lifecycle desk
    lifecycle_enabled: bool = True
    lifecycle_scan_interval_minutes: int = 15
    lifecycle_trailing_pct: float = 0.08
    lifecycle_time_stop_days: int = 10
    lifecycle_default_stop_pct: float = 0.08
    lifecycle_default_target_pct: float = 0.16  # ≥2R vs 8% stop (Turtle/Livermore R:R)
    lifecycle_auto_exit: bool = True
    # Ultra-micro: wider stops (noise ≠ thesis fail); trail only after profit
    lifecycle_micro_equity_usd: float = 50.0
    lifecycle_micro_time_stop_days: int = 7
    lifecycle_stagnation_days: float = 2.0  # rotate idle green/flat after N days (not recovery reds)
    lifecycle_stagnation_min_pnl_pct: float = 1.5  # same bar as daily thesis hit
    lifecycle_micro_trailing_pct: float = 0.10  # 10% from peak once armed
    lifecycle_micro_default_stop_pct: float = 0.08  # ~1–2N room vs 5% noise stops
    lifecycle_micro_default_target_pct: float = 0.16  # 2R
    lifecycle_trail_arm_profit_pct: float = 0.05  # no trail until +5% (don't choke winners)
    lifecycle_sync_broker_stops: bool = True

    # PASO 01 — require weekly + monthly uptrend structure before daily buys
    htf_trend_gate_enabled: bool = True
    htf_trend_min_confidence: float = 0.5
    htf_trend_max_screen: int = 12  # evaluate HTF only on top-N scored names

    # Continuous holdings strategy review (reformulate thesis → prefer take-profit)
    holdings_strategy_review_enabled: bool = True
    holdings_review_max_positions: int = 4
    holdings_review_concurrency: int = 2
    holdings_tp_near_pct: float = 0.98  # exit when price ≥ 98% of TP
    holdings_min_tp_pnl_pct: float = 3.0  # require ≥3% gain to harvest near TP / fade

    # Intraday / EOD: 2R hold (CEO 2026-09-18) — do not harvest noise greens; cut stop / ≤−8%
    intraday_only_enabled: bool = True
    intraday_flat_minutes_before_close: int = 20  # decision window from 15:40 ET
    intraday_flat_cron: str = "15:40"  # dedicated ET cron (HH:MM)
    intraday_flat_winners_only: bool = True  # never dump red into a loss at EOD (unless stop)
    intraday_flat_min_pnl_pct: float = 0.0  # legacy harvest floor; ignored when 2R hold is on
    intraday_2r_hold_enabled: bool = True  # carry greens toward TP 16%; only bank at TP
    intraday_carry_max_loss_pct: float = 8.0  # still cut if worse than this overnight risk

    # Investor risk discipline (Turtle-style % risk + post-stop cooldown)
    auto_execute_max_risk_pct: float = 2.5  # max loss at stop as % of deposited base (≤2–3%)
    auto_execute_micro_max_risk_pct: float = 4.0  # tiny books: 1-lot may need slightly more
    auto_execute_post_stop_cooldown_minutes: int = 90  # no revenge rebuy after stop-out
    auto_execute_max_position_pct: float = 0.30  # concentration cap per name
    auto_execute_micro_max_open: int = 1  # ultra-micro: one line so SNAP can recover

    # Continuous reconcile
    reconcile_interval_minutes: int = 20
    reconcile_auto_sync: bool = True

    # Hard portfolio risk gates
    risk_max_var_pct: float = 8.0
    risk_max_portfolio_beta: float = 1.8
    risk_enforce_sector_cap: bool = True
    risk_enforce_var_beta: bool = True

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_db_url(cls, value: str) -> str:
        from database.url import normalize_database_url

        return normalize_database_url(str(value or ""))

    @field_validator("app_env", mode="before")
    @classmethod
    def normalize_app_env(cls, value: object) -> str:
        raw = str(value or "development").strip().lower()
        if raw in ("prod", "production", "prd"):
            return "production"
        if raw in ("stage", "staging"):
            return "staging"
        if raw in ("dev", "development", "local", ""):
            return "development"
        return raw

    @field_validator("deposited_base_usd", mode="before")
    @classmethod
    def empty_deposited_base(cls, value: object) -> float | None:
        if value is None or value == "":
            return None
        return float(value)  # type: ignore[arg-type]

    @field_validator("live_portfolio_id", mode="before")
    @classmethod
    def empty_live_portfolio_id(cls, value: object) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("report_times", mode="before")
    @classmethod
    def parse_report_times(cls, value: str | list[str]) -> str:
        if isinstance(value, list):
            return ",".join(value)
        return value

    @property
    def report_schedule(self) -> list[str]:
        return [t.strip() for t in self.report_times.split(",") if t.strip()]

    @property
    def daily_trade_schedule(self) -> list[str]:
        return [t.strip() for t in self.daily_trade_sessions.split(",") if t.strip()]

    @property
    def whatsapp_briefing_schedule(self) -> list[str]:
        return [t.strip() for t in self.whatsapp_briefing_times.split(",") if t.strip()]

    @property
    def effective_autopilot_interval_minutes(self) -> int:
        """Scheduled autopilot cadence; firm autonomy defaults to 10m when unset."""
        if self.autopilot_interval_minutes and self.autopilot_interval_minutes > 0:
            return int(self.autopilot_interval_minutes)
        if self.firm_autonomy:
            return 10
        return 0

    @property
    def effective_alpaca_paper(self) -> bool:
        """Paper vs LIVE. ALPACA_LIVE_TRADE (CLI) wins when set."""
        if self.alpaca_live_trade is not None:
            return not self.alpaca_live_trade
        return self.alpaca_paper


@lru_cache
def get_settings() -> Settings:
    return Settings()
