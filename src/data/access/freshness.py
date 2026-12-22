"""Calendar and Feed SLA Policy Engine for unified data access."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from typing import Collection, Dict, Optional
from zoneinfo import ZoneInfo


_TZ_TO_CALENDAR: Dict[str, str] = {
    "America/New_York": "US",
    "Asia/Seoul": "KR",
    "Asia/Tokyo": "JP",
    "Europe/London": "UK",
    "Europe/Berlin": "EU",
    "Europe/Frankfurt": "EU",
    "Asia/Hong_Kong": "HK",
    "Asia/Singapore": "SG",
    "Asia/Shanghai": "CN",
}


@lru_cache(maxsize=16)
def _load_ql_calendar(calendar_name: str):
    """Lazily resolve a QuantLib market holiday calendar when available."""
    try:
        import QuantLib as ql
    except Exception:
        return None
    key = calendar_name.strip().upper()
    try:
        if key == "US":
            return ql.UnitedStates(ql.UnitedStates.NYSE)
        if key == "KR":
            return ql.SouthKorea(ql.SouthKorea.KRX)
        if key == "JP":
            return ql.Japan()
        if key == "UK":
            return ql.UnitedKingdom(ql.UnitedKingdom.Exchange)
        if key == "EU":
            return ql.TARGET()
        if key == "HK":
            return ql.HongKong()
        if key == "SG":
            return ql.Singapore()
        if key == "CN":
            return ql.China()
    except Exception:
        return None
    return None


def _is_business_day(
    cur: date,
    *,
    holidays: Optional[Collection[date]] = None,
    calendar_name: Optional[str] = None,
) -> bool:
    if cur.weekday() >= 5:
        return False
    if holidays and cur in holidays:
        return False
    if calendar_name:
        cal = _load_ql_calendar(calendar_name)
        if cal is not None:
            try:
                import QuantLib as ql
                return bool(cal.isBusinessDay(ql.Date(cur.day, cur.month, cur.year)))
            except Exception:
                pass
    return True


@dataclass(frozen=True)
class FeedSLAPolicy:
    """SLA policy contract defining expected release cadence and cutoffs for a feed."""

    dataset_id: str
    frequency: str = "BUSINESS_DAILY"  # 'BUSINESS_DAILY', 'DAILY', 'WEEKLY', 'MONTHLY'
    tz_name: str = "UTC"
    cutoff_time: time = time(17, 0)
    grace_period_minutes: int = 30
    upstream_provider: str = "primary"
    timezone: Optional[str] = None
    release_lag_days: Optional[int] = None
    calendar: Optional[str] = None
    holidays: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        if self.timezone is not None and (self.tz_name == "UTC" or not self.tz_name):
            object.__setattr__(self, "tz_name", self.timezone)
        elif self.tz_name and self.timezone is None:
            object.__setattr__(self, "timezone", self.tz_name)

        if self.calendar is None and self.tz_name in _TZ_TO_CALENDAR:
            object.__setattr__(self, "calendar", _TZ_TO_CALENDAR[self.tz_name])

        if isinstance(self.cutoff_time, str):
            parts = self.cutoff_time.split(":")
            object.__setattr__(self, "cutoff_time", time(int(parts[0]), int(parts[1])))


@dataclass(frozen=True)
class FreshnessEvaluation:
    """Outcome of evaluating dataset records against calendar & SLA policy."""

    is_stale: bool
    expected_as_of: date
    actual_as_of: Optional[date]
    sla_status: str  # 'ON_TIME', 'SLA_BREACH', 'PENDING_MARKET_CLOSE', 'UNKNOWN'
    message: str


_POLICIES: Dict[str, FeedSLAPolicy] = {
    "equity.korea.flows": FeedSLAPolicy(
        dataset_id="equity.korea.flows",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Seoul",
        cutoff_time=time(16, 0),
        grace_period_minutes=30,
    ),
    "equity.korea.retail": FeedSLAPolicy(
        dataset_id="equity.korea.retail",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Seoul",
        cutoff_time=time(17, 0),
        grace_period_minutes=30,
    ),
    "equity.korea.seibro": FeedSLAPolicy(
        dataset_id="equity.korea.seibro",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Seoul",
        cutoff_time=time(17, 0),
        grace_period_minutes=30,
    ),
    "bop.korea.current_account": FeedSLAPolicy(
        dataset_id="bop.korea.current_account",
        frequency="MONTHLY",
        tz_name="Asia/Seoul",
        cutoff_time=time(12, 0),
        grace_period_minutes=60,
        release_lag_days=45,
    ),
    "bop.korea.nps_flows": FeedSLAPolicy(
        dataset_id="bop.korea.nps_flows",
        frequency="MONTHLY",
        tz_name="Asia/Seoul",
        cutoff_time=time(12, 0),
        grace_period_minutes=60,
        release_lag_days=65,
    ),
    "trade.korea.customs_flash": FeedSLAPolicy(
        dataset_id="trade.korea.customs_flash",
        frequency="MONTHLY",
        tz_name="Asia/Seoul",
        cutoff_time=time(10, 0),
        grace_period_minutes=60,
        release_lag_days=15,
    ),
    "market.daily_prices": FeedSLAPolicy(
        dataset_id="market.daily_prices",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(16, 30),
        grace_period_minutes=45,
    ),
    "analytics.fx_carry.history": FeedSLAPolicy(
        dataset_id="analytics.fx_carry.history",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "analytics.fx_carry.latest": FeedSLAPolicy(
        dataset_id="analytics.fx_carry.latest",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "macro.taylor.inputs.latest_all": FeedSLAPolicy(
        dataset_id="macro.taylor.inputs.latest_all",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
        release_lag_days=2,
        upstream_provider="bloomberg",
    ),
    "macro.taylor.inputs.history": FeedSLAPolicy(
        dataset_id="macro.taylor.inputs.history",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
        release_lag_days=2,
        upstream_provider="bloomberg",
    ),
    "macro.central_bank_policy.latest": FeedSLAPolicy(
        dataset_id="macro.central_bank_policy.latest",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
        release_lag_days=2,
        upstream_provider="bloomberg",
    ),
    "bonds.issuance.calendar": FeedSLAPolicy(
        dataset_id="bonds.issuance.calendar",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "commodity.futures_curves": FeedSLAPolicy(
        dataset_id="commodity.futures_curves",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "curves.ir_curves": FeedSLAPolicy(
        dataset_id="curves.ir_curves",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "curves.snapshots": FeedSLAPolicy(
        dataset_id="curves.snapshots",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "equity.seibro.outbound_flows": FeedSLAPolicy(
        dataset_id="equity.seibro.outbound_flows",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Seoul",
        cutoff_time=time(17, 0),
        grace_period_minutes=30,
    ),
    "macro.cb_meeting_dates": FeedSLAPolicy(
        dataset_id="macro.cb_meeting_dates",
        frequency="BUSINESS_DAILY",
        tz_name="UTC",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "macro.indicators": FeedSLAPolicy(
        dataset_id="macro.indicators",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(12, 0),
        grace_period_minutes=60,
        release_lag_days=45,
    ),
    "macro.nps.flows": FeedSLAPolicy(
        dataset_id="macro.nps.flows",
        frequency="MONTHLY",
        tz_name="Asia/Seoul",
        cutoff_time=time(12, 0),
        grace_period_minutes=60,
        release_lag_days=65,
    ),
    "positioning.cot": FeedSLAPolicy(
        dataset_id="positioning.cot",
        frequency="WEEKLY",
        tz_name="America/New_York",
        cutoff_time=time(15, 30),
        grace_period_minutes=90,
        release_lag_days=10,
    ),
    "positioning.canonical": FeedSLAPolicy(
        dataset_id="positioning.canonical",
        frequency="BUSINESS_DAILY",
        tz_name="UTC",
        cutoff_time=time(22, 0),
        grace_period_minutes=120,
        release_lag_days=3,
    ),
    "positioning.canonical.latest": FeedSLAPolicy(
        dataset_id="positioning.canonical.latest",
        frequency="BUSINESS_DAILY",
        tz_name="UTC",
        cutoff_time=time(22, 0),
        grace_period_minutes=120,
        release_lag_days=3,
    ),
    "positioning.vanda.latest": FeedSLAPolicy(
        dataset_id="positioning.vanda.latest",
        frequency="BUSINESS_DAILY",
        tz_name="UTC",
        cutoff_time=time(22, 0),
        grace_period_minutes=120,
        release_lag_days=3,
        upstream_provider="vanda",
    ),
    "research.chart_catalog": FeedSLAPolicy(
        dataset_id="research.chart_catalog",
        frequency="DAILY",
        tz_name="UTC",
        cutoff_time=time(22, 0),
        grace_period_minutes=180,
        release_lag_days=5,
        upstream_provider="vanda",
    ),
    "research.documents.latest": FeedSLAPolicy(
        dataset_id="research.documents.latest",
        frequency="DAILY",
        tz_name="UTC",
        cutoff_time=time(23, 0),
        grace_period_minutes=180,
        release_lag_days=7,
        upstream_provider="research_rag",
    ),
    "research.macro_themes.latest": FeedSLAPolicy(
        dataset_id="research.macro_themes.latest",
        frequency="DAILY",
        tz_name="UTC",
        cutoff_time=time(23, 0),
        grace_period_minutes=180,
        release_lag_days=7,
        upstream_provider="research_rag",
    ),
    "pricing.swaption_vol_cube": FeedSLAPolicy(
        dataset_id="pricing.swaption_vol_cube",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(17, 0),
        grace_period_minutes=60,
    ),
    "macro.china.property": FeedSLAPolicy(
        dataset_id="macro.china.property",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(20, 0),
        grace_period_minutes=120,
        release_lag_days=2,
        upstream_provider="wind",
    ),
    "macro.china.property.history": FeedSLAPolicy(
        dataset_id="macro.china.property.history",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(20, 0),
        grace_period_minutes=120,
        release_lag_days=2,
        upstream_provider="wind",
    ),
    "macro.china.property.latest": FeedSLAPolicy(
        dataset_id="macro.china.property.latest",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(20, 0),
        grace_period_minutes=120,
        release_lag_days=2,
        upstream_provider="wind",
    ),
    "macro.china.fiscal": FeedSLAPolicy(
        dataset_id="macro.china.fiscal",
        frequency="MONTHLY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=55,
        upstream_provider="wind+bloomberg",
    ),
    "macro.china.fiscal.history": FeedSLAPolicy(
        dataset_id="macro.china.fiscal.history",
        frequency="MONTHLY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=55,
        upstream_provider="wind+bloomberg",
    ),
    "macro.china.fiscal.latest": FeedSLAPolicy(
        dataset_id="macro.china.fiscal.latest",
        frequency="MONTHLY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=55,
        upstream_provider="wind+bloomberg",
    ),
    "macro.china.provincial_fiscal": FeedSLAPolicy(
        dataset_id="macro.china.provincial_fiscal",
        frequency="MONTHLY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=75,
        upstream_provider="bloomberg",
    ),
    "macro.china.provincial_fiscal.history": FeedSLAPolicy(
        dataset_id="macro.china.provincial_fiscal.history",
        frequency="MONTHLY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=75,
        upstream_provider="bloomberg",
    ),
    "macro.china.provincial_fiscal.latest": FeedSLAPolicy(
        dataset_id="macro.china.provincial_fiscal.latest",
        frequency="MONTHLY",
        tz_name="Asia/Shanghai",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=75,
        upstream_provider="bloomberg",
    ),
    # ------------------------------------------------------------------
    # Governed Free External Data Sources (9 sources + named query IDs)
    # ------------------------------------------------------------------
    "free.fred": FeedSLAPolicy(
        dataset_id="free.fred",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=120,
        release_lag_days=3,
        upstream_provider="fred",
    ),
    "free.fred.history": FeedSLAPolicy(
        dataset_id="free.fred.history",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=120,
        release_lag_days=3,
        upstream_provider="fred",
    ),
    "free.fred.latest": FeedSLAPolicy(
        dataset_id="free.fred.latest",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=120,
        release_lag_days=3,
        upstream_provider="fred",
    ),
    "free.ken_french": FeedSLAPolicy(
        dataset_id="free.ken_french",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=45,
        upstream_provider="ken_french",
    ),
    "free.ken_french.history": FeedSLAPolicy(
        dataset_id="free.ken_french.history",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=45,
        upstream_provider="ken_french",
    ),
    "free.ken_french.latest": FeedSLAPolicy(
        dataset_id="free.ken_french.latest",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=45,
        upstream_provider="ken_french",
    ),
    "free.sec_edgar": FeedSLAPolicy(
        dataset_id="free.sec_edgar",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(22, 0),
        grace_period_minutes=60,
        release_lag_days=95,
        upstream_provider="sec_edgar",
    ),
    "free.sec_edgar.filings": FeedSLAPolicy(
        dataset_id="free.sec_edgar.filings",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(22, 0),
        grace_period_minutes=60,
        release_lag_days=95,
        upstream_provider="sec_edgar",
    ),
    "free.sec_edgar.facts": FeedSLAPolicy(
        dataset_id="free.sec_edgar.facts",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(22, 0),
        grace_period_minutes=60,
        release_lag_days=95,
        upstream_provider="sec_edgar",
    ),
    "free.shiller": FeedSLAPolicy(
        dataset_id="free.shiller",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=60,
        upstream_provider="shiller",
    ),
    "free.shiller.history": FeedSLAPolicy(
        dataset_id="free.shiller.history",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=60,
        upstream_provider="shiller",
    ),
    "free.shiller.latest": FeedSLAPolicy(
        dataset_id="free.shiller.latest",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=60,
        release_lag_days=60,
        upstream_provider="shiller",
    ),
    "free.us_treasury": FeedSLAPolicy(
        dataset_id="free.us_treasury",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=90,
        release_lag_days=2,
        upstream_provider="us_treasury",
    ),
    "free.us_treasury.history": FeedSLAPolicy(
        dataset_id="free.us_treasury.history",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=90,
        release_lag_days=2,
        upstream_provider="us_treasury",
    ),
    "free.us_treasury.latest": FeedSLAPolicy(
        dataset_id="free.us_treasury.latest",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(18, 0),
        grace_period_minutes=90,
        release_lag_days=2,
        upstream_provider="us_treasury",
    ),
    "free.kaggle": FeedSLAPolicy(
        dataset_id="free.kaggle",
        frequency="MONTHLY",
        tz_name="UTC",
        cutoff_time=time(0, 0),
        grace_period_minutes=60,
        release_lag_days=365,
        upstream_provider="kaggle",
    ),
    "free.kaggle.registry": FeedSLAPolicy(
        dataset_id="free.kaggle.registry",
        frequency="MONTHLY",
        tz_name="UTC",
        cutoff_time=time(0, 0),
        grace_period_minutes=60,
        release_lag_days=365,
        upstream_provider="kaggle",
    ),
    "free.crypto": FeedSLAPolicy(
        dataset_id="free.crypto",
        frequency="DAILY",
        tz_name="UTC",
        cutoff_time=time(1, 0),
        grace_period_minutes=60,
        release_lag_days=1,
        upstream_provider="binance+coinbase",
    ),
    "free.crypto.history": FeedSLAPolicy(
        dataset_id="free.crypto.history",
        frequency="DAILY",
        tz_name="UTC",
        cutoff_time=time(1, 0),
        grace_period_minutes=60,
        release_lag_days=1,
        upstream_provider="binance+coinbase",
    ),
    "free.crypto.latest": FeedSLAPolicy(
        dataset_id="free.crypto.latest",
        frequency="DAILY",
        tz_name="UTC",
        cutoff_time=time(1, 0),
        grace_period_minutes=60,
        release_lag_days=1,
        upstream_provider="binance+coinbase",
    ),
    "free.finra": FeedSLAPolicy(
        dataset_id="free.finra",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(21, 0),
        grace_period_minutes=120,
        release_lag_days=3,
        upstream_provider="finra",
    ),
    "free.finra.short_interest": FeedSLAPolicy(
        dataset_id="free.finra.short_interest",
        frequency="MONTHLY",
        tz_name="America/New_York",
        cutoff_time=time(21, 0),
        grace_period_minutes=120,
        release_lag_days=30,
        upstream_provider="finra",
    ),
    "free.finra.regsho": FeedSLAPolicy(
        dataset_id="free.finra.regsho",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(21, 0),
        grace_period_minutes=120,
        release_lag_days=3,
        upstream_provider="finra_regsho",
    ),
    "free.cftc_cot": FeedSLAPolicy(
        dataset_id="free.cftc_cot",
        frequency="WEEKLY",
        tz_name="America/New_York",
        cutoff_time=time(15, 30),
        grace_period_minutes=90,
        release_lag_days=10,
        upstream_provider="cftc",
    ),
    "free.cftc_cot.history": FeedSLAPolicy(
        dataset_id="free.cftc_cot.history",
        frequency="WEEKLY",
        tz_name="America/New_York",
        cutoff_time=time(15, 30),
        grace_period_minutes=90,
        release_lag_days=10,
        upstream_provider="cftc",
    ),
    "free.cftc_cot.latest": FeedSLAPolicy(
        dataset_id="free.cftc_cot.latest",
        frequency="WEEKLY",
        tz_name="America/New_York",
        cutoff_time=time(15, 30),
        grace_period_minutes=90,
        release_lag_days=10,
        upstream_provider="cftc",
    ),
    "free.lse_options_chain": FeedSLAPolicy(
        dataset_id="free.lse_options_chain",
        frequency="DAILY",
        tz_name="America/New_York",
        cutoff_time=time(20, 0),
        grace_period_minutes=120,
        release_lag_days=2,
        upstream_provider="lse_data_backup",
    ),
    "free.lse_options_chain.latest": FeedSLAPolicy(
        dataset_id="free.lse_options_chain.latest",
        frequency="DAILY",
        tz_name="America/New_York",
        cutoff_time=time(20, 0),
        grace_period_minutes=120,
        release_lag_days=2,
        upstream_provider="lse_data_backup",
    ),
    "free.lse_options_chain.history": FeedSLAPolicy(
        dataset_id="free.lse_options_chain.history",
        frequency="DAILY",
        tz_name="America/New_York",
        cutoff_time=time(20, 0),
        grace_period_minutes=120,
        release_lag_days=2,
        upstream_provider="lse_data_backup",
    ),
}


def register_sla_policy(policy: FeedSLAPolicy) -> None:
    """Register or overwrite an SLA policy for a dataset."""
    _POLICIES[policy.dataset_id] = policy


def get_last_business_day(
    ref_date: date,
    *,
    holidays: Optional[Collection[date]] = None,
    calendar_name: Optional[str] = None,
) -> date:
    """Return the most recent non-weekend, non-holiday business day on or before ref_date."""
    cur = ref_date
    for _ in range(30):
        if _is_business_day(cur, holidays=holidays, calendar_name=calendar_name):
            return cur
        cur -= timedelta(days=1)
    while cur.weekday() >= 5:
        cur -= timedelta(days=1)
    return cur


def evaluate_freshness(
    dataset_id: str,
    latest_record_time: Optional[datetime | date | str],
    now: Optional[datetime] = None,
) -> FreshnessEvaluation:
    """Evaluate dataset records against calendar schedule and cutoff SLA."""
    policy = _POLICIES.get(
        dataset_id,
        FeedSLAPolicy(
            dataset_id=dataset_id,
            frequency="BUSINESS_DAILY",
            tz_name="UTC",
            cutoff_time=time(17, 0),
            grace_period_minutes=60,
        ),
    )

    tz = ZoneInfo(policy.tz_name)
    if now is None:
        current_dt = datetime.now(tz)
    elif now.tzinfo is None:
        current_dt = now.replace(tzinfo=tz)
    else:
        current_dt = now.astimezone(tz)
    current_date = current_dt.date()

    # Parse actual record date
    actual_date: Optional[date] = None
    if isinstance(latest_record_time, datetime):
        actual_date = (
            latest_record_time.astimezone(tz).date()
            if latest_record_time.tzinfo
            else latest_record_time.date()
        )
    elif isinstance(latest_record_time, date):
        actual_date = latest_record_time
    elif isinstance(latest_record_time, str):
        clean_str = latest_record_time.strip()
        if clean_str:
            try:
                actual_date = datetime.fromisoformat(clean_str[:10]).date()
            except Exception:
                actual_date = None

    if policy.frequency == "BUSINESS_DAILY":
        cutoff_dt = datetime.combine(
            current_date, policy.cutoff_time, tzinfo=tz
        ) + timedelta(minutes=policy.grace_period_minutes)
        cal_name = policy.calendar
        hols = set(policy.holidays) if policy.holidays else None
        is_today_bday = _is_business_day(current_date, holidays=hols, calendar_name=cal_name)

        if not is_today_bday:  # Weekend or exchange holiday
            expected_date = get_last_business_day(
                current_date - timedelta(days=1), holidays=hols, calendar_name=cal_name
            )
        elif current_dt < cutoff_dt:
            # Prior to market cutoff + grace, expect previous business day's close
            expected_date = get_last_business_day(
                current_date - timedelta(days=1), holidays=hols, calendar_name=cal_name
            )
        else:
            # Post cutoff + grace on a trading day, expect today's close
            expected_date = current_date

        if policy.release_lag_days and policy.release_lag_days > 0:
            expected_date = get_last_business_day(
                expected_date - timedelta(days=int(policy.release_lag_days)),
                holidays=hols,
                calendar_name=cal_name,
            )

        if actual_date is None:
            return FreshnessEvaluation(
                is_stale=True,
                expected_as_of=expected_date,
                actual_as_of=None,
                sla_status="SLA_BREACH",
                message="No records found.",
            )

        if actual_date >= expected_date:
            return FreshnessEvaluation(
                is_stale=False,
                expected_as_of=expected_date,
                actual_as_of=actual_date,
                sla_status="ON_TIME",
                message=f"Data current as-of {actual_date}.",
            )
        else:
            return FreshnessEvaluation(
                is_stale=True,
                expected_as_of=expected_date,
                actual_as_of=actual_date,
                sla_status="SLA_BREACH",
                message=f"Data stale: as-of {actual_date}, expected {expected_date}.",
            )

    elif policy.frequency == "WEEKLY":
        # Weekly feeds (e.g. CFTC COT published Fridays for Tuesday positions) tolerate up to release_lag_days (default 10)
        lag = int(policy.release_lag_days) if policy.release_lag_days is not None else 10
        expected_date = current_date - timedelta(days=max(lag, 7))
        if actual_date is None:
            return FreshnessEvaluation(
                is_stale=True,
                expected_as_of=expected_date,
                actual_as_of=None,
                sla_status="SLA_BREACH",
                message="No records found.",
            )
        if actual_date >= expected_date:
            return FreshnessEvaluation(
                is_stale=False,
                expected_as_of=expected_date,
                actual_as_of=actual_date,
                sla_status="ON_TIME",
                message=f"Weekly data current as-of {actual_date}.",
            )
        return FreshnessEvaluation(
            is_stale=True,
            expected_as_of=expected_date,
            actual_as_of=actual_date,
            sla_status="SLA_BREACH",
            message=f"Weekly data stale: as-of {actual_date}, expected >= {expected_date}.",
        )

    elif policy.frequency == "MONTHLY":
        # Monthly macro releases have structural publication lags (default 45 calendar days)
        # and may stamp records on either month-start (YYYY-MM-01) or month-end (YYYY-MM-DD).
        lag_days = int(policy.release_lag_days) if policy.release_lag_days is not None else 45
        effective_ref = current_date - timedelta(days=max(0, lag_days))
        first_of_ref_month = effective_ref.replace(day=1)
        expected_date = (
            first_of_ref_month - timedelta(days=1)
            if lag_days == 0
            else first_of_ref_month
        )
        if actual_date is None:
            return FreshnessEvaluation(
                is_stale=True,
                expected_as_of=expected_date,
                actual_as_of=None,
                sla_status="SLA_BREACH",
                message="No records found.",
            )
        actual_ym = (actual_date.year, actual_date.month)
        expected_ym = (expected_date.year, expected_date.month)
        if actual_ym >= expected_ym:
            return FreshnessEvaluation(
                is_stale=False,
                expected_as_of=expected_date,
                actual_as_of=actual_date,
                sla_status="ON_TIME",
                message=f"Data current as-of {actual_date} (release lag {lag_days}d).",
            )
        else:
            return FreshnessEvaluation(
                is_stale=True,
                expected_as_of=expected_date,
                actual_as_of=actual_date,
                sla_status="SLA_BREACH",
                message=f"Data stale: as-of {actual_date}, expected month >= {expected_date.strftime('%Y-%m')} (release lag {lag_days}d).",
            )

    # Fallback generic daily
    expected_date = current_date - timedelta(days=1)
    is_stale = actual_date is None or actual_date < expected_date
    return FreshnessEvaluation(
        is_stale=is_stale,
        expected_as_of=expected_date,
        actual_as_of=actual_date,
        sla_status="SLA_BREACH" if is_stale else "ON_TIME",
        message="Evaluated via default policy.",
    )


__all__ = [
    "FeedSLAPolicy",
    "FreshnessEvaluation",
    "evaluate_freshness",
    "get_last_business_day",
    "register_sla_policy",
]
