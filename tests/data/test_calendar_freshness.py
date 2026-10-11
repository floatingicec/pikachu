from datetime import date, datetime, timezone
import pytest
from src.data.access.freshness import evaluate_freshness, FeedSLAPolicy, register_sla_policy


def test_evaluate_freshness_business_daily_up_to_date():
    # Tuesday 2026-10-06 record evaluated on Tuesday afternoon before close (15:00 KST)
    now = datetime(2026, 10, 6, 6, 0, 0, tzinfo=timezone.utc)
    eval_res = evaluate_freshness("equity.korea.flows", date(2026, 10, 6), now=now)
    assert not eval_res.is_stale
    assert eval_res.sla_status == "ON_TIME"


def test_evaluate_freshness_business_daily_stale():
    # Evaluating Oct 2 record when today is Oct 6 post-close (19:00 KST)
    now = datetime(2026, 10, 6, 10, 0, 0, tzinfo=timezone.utc)
    eval_res = evaluate_freshness("equity.korea.flows", date(2026, 10, 2), now=now)
    assert eval_res.is_stale
    assert eval_res.sla_status == "SLA_BREACH"
    assert eval_res.expected_as_of == date(2026, 10, 6)


def test_evaluate_freshness_weekend_handling():
    # Evaluating Friday Oct 2 record on Sunday Oct 4 -> Not stale
    now = datetime(2026, 10, 4, 12, 0, 0, tzinfo=timezone.utc)
    eval_res = evaluate_freshness("equity.korea.flows", date(2026, 10, 2), now=now)
    assert not eval_res.is_stale
    assert eval_res.expected_as_of == date(2026, 10, 2)
