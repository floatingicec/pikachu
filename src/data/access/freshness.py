"""Calendar and Feed SLA Policy Engine for unified data access."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Optional
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class FeedSLAPolicy:
    """SLA policy contract defining expected release cadence and cutoffs for a feed."""

    dataset_id: str
    frequency: str = "BUSINESS_DAILY"  # 'BUSINESS_DAILY', 'DAILY', 'MONTHLY'
    tz_name: str = "UTC"
    cutoff_time: time = time(17, 0)
    grace_period_minutes: int = 30
    upstream_provider: str = "primary"
    timezone: Optional[str] = None

    def __post_init__(self) -> None:
        if self.timezone is not None and (self.tz_name == "UTC" or not self.tz_name):
            object.__setattr__(self, "tz_name", self.timezone)
        elif self.tz_name and self.timezone is None:
            object.__setattr__(self, "timezone", self.tz_name)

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
    ),
    "bop.korea.nps_flows": FeedSLAPolicy(
        dataset_id="bop.korea.nps_flows",
        frequency="MONTHLY",
        tz_name="Asia/Seoul",
        cutoff_time=time(12, 0),
        grace_period_minutes=60,
    ),
    "trade.korea.customs_flash": FeedSLAPolicy(
        dataset_id="trade.korea.customs_flash",
        frequency="BUSINESS_DAILY",
        tz_name="Asia/Seoul",
        cutoff_time=time(10, 0),
        grace_period_minutes=60,
    ),
    "market.daily_prices": FeedSLAPolicy(
        dataset_id="market.daily_prices",
        frequency="BUSINESS_DAILY",
        tz_name="America/New_York",
        cutoff_time=time(16, 30),
        grace_period_minutes=45,
    ),
}


def register_sla_policy(policy: FeedSLAPolicy) -> None:
    """Register or overwrite an SLA policy for a dataset."""
    _POLICIES[policy.dataset_id] = policy


def get_last_business_day(ref_date: date) -> date:
    """Return the most recent business day (Mon-Fri) on or before ref_date."""
    cur = ref_date
    while cur.weekday() >= 5:  # 5=Saturday, 6=Sunday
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

        if current_date.weekday() >= 5:  # Weekend
            expected_date = get_last_business_day(current_date)
        elif current_dt < cutoff_dt:
            # Prior to market cutoff + grace, expect previous business day's close
            expected_date = get_last_business_day(current_date - timedelta(days=1))
        else:
            # Post cutoff + grace, expect today's close
            expected_date = current_date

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

    elif policy.frequency == "MONTHLY":
        # Monthly feeds expect data through the previous calendar month
        first_of_this_month = current_date.replace(day=1)
        expected_date = first_of_this_month - timedelta(days=1)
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
