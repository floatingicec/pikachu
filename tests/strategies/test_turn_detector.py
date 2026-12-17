"""Tests for the calendar-based turn detector."""

import datetime as dt

from src.strategies.turn_detector import (
    _ALL_HOLIDAYS_FLAT,
    HOLIDAY_WINDOW_POST,
    HOLIDAY_WINDOW_PRE,
    TURN_PRIORITY,
    WINDOW_DAYS,
    _add_business_days,
    _is_weekend,
    _last_business_day_of_month,
    detect_turn,
    get_holidays_for_pair,
    get_holidays_for_regions,
    is_holiday_window,
    is_imm,
    is_month_end,
    is_quarter_end,
    is_year_end,
    next_turn,
)


class TestBusinessDayHelpers:
    """Unit tests for low-level business-day helpers."""

    def test_is_weekend_saturday(self):
        assert _is_weekend(dt.date(2024, 1, 6)) is True

    def test_is_weekend_sunday(self):
        assert _is_weekend(dt.date(2024, 1, 7)) is True

    def test_is_weekend_weekday(self):
        assert _is_weekend(dt.date(2024, 1, 8)) is False

    def test_add_business_days_positive(self):
        # 2024-01-08 (Mon) + 2 bdays = 2024-01-10 (Wed)
        assert _add_business_days(dt.date(2024, 1, 8), 2) == dt.date(2024, 1, 10)

    def test_add_business_days_negative(self):
        # 2024-01-10 (Wed) - 2 bdays = 2024-01-08 (Mon)
        assert _add_business_days(dt.date(2024, 1, 10), -2) == dt.date(2024, 1, 8)

    def test_add_business_days_zero_returns_same_date(self):
        assert _add_business_days(dt.date(2024, 1, 10), 0) == dt.date(2024, 1, 10)

    def test_add_business_days_skips_weekend_forward(self):
        # 2024-01-12 (Fri) + 1 bday = 2024-01-15 (Mon)
        assert _add_business_days(dt.date(2024, 1, 12), 1) == dt.date(2024, 1, 15)

    def test_add_business_days_skips_weekend_backward(self):
        # 2024-01-15 (Mon) - 1 bday = 2024-01-12 (Fri)
        assert _add_business_days(dt.date(2024, 1, 15), -1) == dt.date(2024, 1, 12)

    def test_last_business_day_of_month_january(self):
        # 2024-01-31 is a Wednesday
        assert _last_business_day_of_month(2024, 1) == dt.date(2024, 1, 31)

    def test_last_business_day_of_month_march_weekend(self):
        # 2024-03-31 is Sunday -> last bday is Friday 2024-03-29
        assert _last_business_day_of_month(2024, 3) == dt.date(2024, 3, 29)

    def test_last_business_day_of_month_december(self):
        # 2024-12-31 is a Tuesday
        assert _last_business_day_of_month(2024, 12) == dt.date(2024, 12, 31)


class TestMonthEnd:
    def test_last_business_day_of_month(self):
        # 2024-01-31 is a Wednesday — last bday of January
        assert is_month_end(dt.date(2024, 1, 31)) is True

    def test_two_business_days_before_eom(self):
        # 2024-01-29 (Mon) — within 3-bday window of Jan 31
        assert is_month_end(dt.date(2024, 1, 29)) is True

    def test_mid_month(self):
        assert is_month_end(dt.date(2024, 1, 15)) is False

    def test_custom_window_days(self):
        # 2024-01-26 (Fri) — within 5-bday window of Jan 31 but outside default 3
        assert is_month_end(dt.date(2024, 1, 26), window_days=5) is True
        assert is_month_end(dt.date(2024, 1, 26), window_days=3) is False


class TestQuarterEnd:
    def test_march_end(self):
        # 2024-03-29 (Fri) — last bday of March
        assert is_quarter_end(dt.date(2024, 3, 29)) is True

    def test_june_end(self):
        # 2024-06-28 (Fri) — last bday of June
        assert is_quarter_end(dt.date(2024, 6, 28)) is True

    def test_september_end(self):
        # 2024-09-30 (Mon) — last bday of September
        assert is_quarter_end(dt.date(2024, 9, 30)) is True

    def test_december_end(self):
        # 2024-12-31 (Tue) — last bday of December
        assert is_quarter_end(dt.date(2024, 12, 31)) is True

    def test_mid_quarter(self):
        # 2024-02-15 — February is not a quarter-end month
        assert is_quarter_end(dt.date(2024, 2, 15)) is False


class TestYearEnd:
    def test_december_31(self):
        assert is_year_end(dt.date(2024, 12, 31)) is True

    def test_december_27(self):
        # Within 5-bday window of Dec 31 (assuming Dec 25 is holiday)
        assert is_year_end(dt.date(2024, 12, 27)) is True

    def test_january(self):
        assert is_year_end(dt.date(2024, 1, 15)) is False


class TestIMM:
    def test_third_wednesday_of_march_2024(self):
        # 2024-03-20 is the 3rd Wednesday of March 2024
        assert is_imm(dt.date(2024, 3, 20)) is True

    def test_third_wednesday_of_june_2024(self):
        # 2024-06-19 is the 3rd Wednesday of June 2024
        assert is_imm(dt.date(2024, 6, 19)) is True

    def test_third_wednesday_of_september_2024(self):
        # 2024-09-18 is the 3rd Wednesday of September 2024
        assert is_imm(dt.date(2024, 9, 18)) is True

    def test_third_wednesday_of_december_2024(self):
        # 2024-12-18 is the 3rd Wednesday of December 2024
        assert is_imm(dt.date(2024, 12, 18)) is True

    def test_first_wednesday_of_march(self):
        # 2024-03-06 is the 1st Wednesday — NOT IMM
        assert is_imm(dt.date(2024, 3, 6)) is False

    def test_non_quarter_month(self):
        # 2024-01-17 is a Wednesday in January — NOT IMM
        assert is_imm(dt.date(2024, 1, 17)) is False


class TestHolidayWindow:
    def test_default_pre_post_constants(self):
        assert HOLIDAY_WINDOW_PRE == 3
        assert HOLIDAY_WINDOW_POST == 1

    def test_three_business_days_before_us_christmas(self):
        # 2024-12-23 (Mon) — 2 bdays before Christmas (Dec 25 = Wed)
        # Within HOLIDAY_WINDOW_PRE = 3
        assert is_holiday_window(dt.date(2024, 12, 23)) is True

    def test_four_business_days_before_us_christmas(self):
        # 2024-12-19 (Thu) — 4 bdays before Christmas
        # Outside HOLIDAY_WINDOW_PRE = 3
        assert is_holiday_window(dt.date(2024, 12, 19)) is False

    def test_one_business_day_after_us_christmas(self):
        # 2024-12-26 (Thu) — 1 bday after Christmas
        # Within HOLIDAY_WINDOW_POST = 1
        assert is_holiday_window(dt.date(2024, 12, 26)) is True

    def test_two_business_days_after_independence_day(self):
        # 2024-07-09 (Tue) — 2 bdays after Independence Day (July 4 = Thu)
        # Outside HOLIDAY_WINDOW_POST = 1 (window ends July 5 Fri)
        assert is_holiday_window(dt.date(2024, 7, 9)) is False

    def test_non_holiday_period(self):
        # 2024-03-15 is a Friday with no nearby holidays
        assert is_holiday_window(dt.date(2024, 3, 15)) is False

    def test_pair_aware_includes_both_calendars(self):
        # 2024-10-01 is Chinese National Day (CN) but not US/EU
        assert dt.date(2024, 10, 1) in get_holidays_for_pair("USDCNH")
        assert is_holiday_window(dt.date(2024, 10, 1), pair="USDCNH") is True

    def test_pair_aware_excludes_unrelated_calendar(self):
        # 2024-10-01 is not a US or EU holiday
        assert is_holiday_window(dt.date(2024, 10, 1), pair="GBPUSD") is False

    def test_default_pair_uses_us_only(self):
        # Without a pair we fall back to the US calendar
        assert is_holiday_window(dt.date(2024, 10, 1)) is False
        assert is_holiday_window(dt.date(2024, 12, 25)) is True

    def test_pair_aware_pre_window(self):
        # 2024-09-30 is one bday before Chinese National Day
        assert is_holiday_window(dt.date(2024, 9, 30), pair="USDCNH") is True

    def test_custom_pre_post_days(self):
        # 2024-12-19 is 4 bdays before Christmas — outside default pre=3
        # but inside pre=4
        assert is_holiday_window(dt.date(2024, 12, 19), pre_days=4) is True
        assert is_holiday_window(dt.date(2024, 12, 27), post_days=2) is True


class TestDetectTurn:
    def test_month_end_simple(self):
        # 2024-01-31 is a month-end (last bday of January)
        assert detect_turn(dt.date(2024, 1, 31)) == "Month-End"

    def test_imm_overrides_quarter_end(self):
        # 2024-12-18 is 3rd Wed of Dec — both IMM and Year-End/Quarter-End
        # IMM has highest priority
        assert detect_turn(dt.date(2024, 12, 18)) == "IMM"

    def test_year_end_overrides_quarter_end(self):
        # 2024-12-31 is Year-End and Quarter-End
        # Year-End has higher priority than Quarter-End
        assert detect_turn(dt.date(2024, 12, 31)) == "Year-End"

    def test_holiday_pre_window(self):
        # 2024-12-23 is within 3 bdays of US Christmas
        assert detect_turn(dt.date(2024, 12, 23)) == "Holiday"

    def test_no_turn(self):
        # 2024-03-15 — no nearby turn
        assert detect_turn(dt.date(2024, 3, 15)) == ""

    def test_filter_imm_only(self):
        # With filter ["IMM"], month-end dates return ""
        assert detect_turn(dt.date(2024, 1, 31), types=["IMM"]) == ""
        # But IMM dates still return "IMM"
        assert detect_turn(dt.date(2024, 3, 20), types=["IMM"]) == "IMM"

    def test_filter_holiday_only(self):
        # 2024-12-23 — Holiday only
        assert detect_turn(dt.date(2024, 12, 23), types=["Holiday"]) == "Holiday"
        # 2024-12-18 — IMM, but not in filter
        assert detect_turn(dt.date(2024, 12, 18), types=["Holiday"]) == ""

    def test_empty_filter_returns_empty(self):
        # types=[] means no types considered
        assert detect_turn(dt.date(2024, 12, 18), types=[]) == ""

    def test_pair_aware_holiday_turn(self):
        # 2024-10-01 is Chinese National Day — detected for USDCNH
        assert detect_turn(dt.date(2024, 10, 1), pair="USDCNH") == "Holiday"

    def test_pair_aware_excludes_unrelated_holiday(self):
        # 2024-10-01 is not a US/EU holiday
        assert detect_turn(dt.date(2024, 10, 1), pair="GBPUSD") == ""

    def test_priority_unchanged_when_pair_provided(self):
        # 2024-12-18 is IMM regardless of pair
        assert detect_turn(dt.date(2024, 12, 18), pair="EURUSD") == "IMM"


class TestNextTurn:
    def test_finds_month_end_within_window(self):
        # From 2024-01-17, next turn is 2024-01-29 (month-end window starts).
        # Jan 15 is MLK Day and Jan 16 is still inside the post-holiday window,
        # so we start after both the holiday and its post window.
        nd, ttype = next_turn(dt.date(2024, 1, 17), lookahead_days=20)
        assert ttype == "Month-End"
        assert nd == dt.date(2024, 1, 29)

    def test_finds_imm(self):
        # From 2024-03-01, next IMM is 2024-03-20
        nd, ttype = next_turn(dt.date(2024, 3, 1), lookahead_days=30)
        assert ttype == "IMM"
        assert nd == dt.date(2024, 3, 20)

    def test_no_match_within_lookahead(self):
        # From 2024-03-15, with 1-day lookahead, no turn found
        # (next month-end is 2024-03-28 — more than 1 day away)
        nd, ttype = next_turn(dt.date(2024, 3, 15), lookahead_days=1)
        assert nd is None
        assert ttype == ""

    def test_default_lookahead_60(self):
        # Default 60 days should find at least one turn for any start date
        nd, ttype = next_turn(dt.date(2024, 1, 1))
        assert nd is not None
        assert ttype != ""

    def test_filter_types(self):
        # From 2024-03-01, with only "IMM" filter, should find 2024-03-20
        nd, ttype = next_turn(dt.date(2024, 3, 1), types=["IMM"], lookahead_days=30)
        assert ttype == "IMM"
        assert nd == dt.date(2024, 3, 20)

    def test_pair_aware_finds_related_holiday(self):
        # From 2024-09-30, the Chinese National Day (Oct 1) should be found
        # for USDCNH.
        nd, ttype = next_turn(dt.date(2024, 9, 30), pair="USDCNH", lookahead_days=10)
        assert nd == dt.date(2024, 10, 1)
        assert ttype == "Holiday"

    def test_pair_aware_excludes_unrelated_holiday(self):
        # From 2024-09-27, Chinese National Day should not appear for EURUSD
        nd, ttype = next_turn(dt.date(2024, 9, 27), pair="EURUSD", lookahead_days=10)
        # The next US/EU holiday in the window is not Oct 1
        assert nd != dt.date(2024, 10, 1)


class TestHolidayCalendarHelpers:
    """Tests for pair-aware holiday calendar helpers."""

    def test_get_holidays_for_regions_us_only(self):
        us_holidays = get_holidays_for_regions(["US"])
        assert dt.date(2024, 12, 25) in us_holidays
        assert dt.date(2024, 10, 1) not in us_holidays

    def test_get_holidays_for_regions_union(self):
        combined = get_holidays_for_regions(["US", "CN"])
        assert dt.date(2024, 12, 25) in combined
        assert dt.date(2024, 10, 1) in combined

    def test_get_holidays_for_pair_maps_currencies(self):
        pair_holidays = get_holidays_for_pair("EURUSD")
        assert dt.date(2024, 12, 25) in pair_holidays  # US
        assert dt.date(2024, 3, 29) in pair_holidays  # EU Good Friday

    def test_get_holidays_for_pair_unknown_defaults_to_us(self):
        pair_holidays = get_holidays_for_pair("XYZABC")
        assert dt.date(2024, 12, 25) in pair_holidays

    def test_get_holidays_for_pair_normalizes_separators(self):
        assert get_holidays_for_pair("eur-usd") == get_holidays_for_pair("EURUSD")
        assert get_holidays_for_pair("eur/usd") == get_holidays_for_pair("EURUSD")


class TestConstants:
    """Sanity checks on module-level constants."""

    def test_turn_priority_order(self):
        assert TURN_PRIORITY == [
            "IMM",
            "Year-End",
            "Quarter-End",
            "Month-End",
            "Holiday",
        ]

    def test_window_days_match_literature(self):
        assert WINDOW_DAYS["Month-End"] == 3
        assert WINDOW_DAYS["Quarter-End"] == 3
        assert WINDOW_DAYS["Year-End"] == 5
        assert WINDOW_DAYS["IMM"] == 1

    def test_holiday_calendars_have_data(self):
        assert len(_ALL_HOLIDAYS_FLAT) > 50  # sanity: at least 50 distinct holiday dates across all regions & years

class TestCentralBankAndIntervalTurns:
    """Tests for central bank meeting turn detection and interval discrete turns."""

    def test_is_central_bank_fomc_default(self):
        from src.strategies.turn_detector import is_central_bank_meeting
        import datetime as dt
        # 2024-01-31 is a confirmed FOMC meeting date
        assert is_central_bank_meeting(dt.date(2024, 1, 31)) is True
        # 2024-02-15 is not an FOMC meeting date
        assert is_central_bank_meeting(dt.date(2024, 2, 15)) is False

    def test_is_central_bank_pair_aware(self):
        from src.strategies.turn_detector import is_central_bank_meeting
        import datetime as dt
        # 2024-01-25 is an ECB meeting date
        assert is_central_bank_meeting(dt.date(2024, 1, 25), pair="EURUSD") is True
        assert is_central_bank_meeting(dt.date(2024, 1, 25), pair="USDJPY") is False

    def test_detect_turn_with_central_bank_filter(self):
        from src.strategies.turn_detector import detect_turn
        import datetime as dt
        # 2024-01-31 with Central-Bank filter returns Central-Bank
        assert detect_turn(dt.date(2024, 1, 31), types=["Central-Bank"]) == "Central-Bank"

    def test_get_turns_in_interval_year_end_and_imm(self):
        from src.strategies.turn_detector import get_turns_in_interval
        import datetime as dt
        turns = get_turns_in_interval(dt.date(2024, 12, 1), dt.date(2025, 1, 15), pair="EURUSD")
        turn_types = [t["turn_type"] for t in turns]
        turn_dates = [t["turn_date"] for t in turns]
        assert "Year-End" in turn_types
        assert "IMM" in turn_types
        assert dt.date(2024, 12, 31) in turn_dates
        assert dt.date(2024, 12, 18) in turn_dates

    def test_get_turns_in_interval_filter_type(self):
        from src.strategies.turn_detector import get_turns_in_interval
        import datetime as dt
        turns = get_turns_in_interval(
            dt.date(2024, 12, 1), dt.date(2025, 1, 15), pair="EURUSD", types=["Year-End"]
        )
        assert len(turns) == 1
        assert turns[0]["turn_type"] == "Year-End"
        assert turns[0]["turn_date"] == dt.date(2024, 12, 31)
        assert turns[0]["turn_days"] == 5

    def test_get_turns_in_interval_central_bank(self):
        from src.strategies.turn_detector import get_turns_in_interval
        import datetime as dt
        # FOMC is on 2024-05-01
        turns = get_turns_in_interval(
            dt.date(2024, 4, 25), dt.date(2024, 5, 5), pair="EURUSD", types=["Central-Bank"]
        )
        assert len(turns) == 1
        assert turns[0]["turn_type"] == "Central-Bank"
        assert turns[0]["turn_date"] == dt.date(2024, 5, 1)

    def test_get_turns_in_interval_empty_when_start_gte_end(self):
        from src.strategies.turn_detector import get_turns_in_interval
        import datetime as dt
        assert get_turns_in_interval(dt.date(2024, 5, 5), dt.date(2024, 5, 5)) == []
        assert get_turns_in_interval(dt.date(2024, 5, 6), dt.date(2024, 5, 5)) == []


class TestMarketSpecificJointCalendarAndTurns:
    """Tests for LSEG FxDatesAndRates joint calendars, market-specific turn windows, and basis alignment."""

    def test_sg_and_hk_2030_holidays_clean(self):
        from src.strategies.turn_detector import HOLIDAYS_BY_REGION
        sg_2030 = [d for d in HOLIDAYS_BY_REGION["SG"] if d.year == 2030]
        hk_2030 = [d for d in HOLIDAYS_BY_REGION["HK"] if d.year == 2030]
        assert 8 <= len(sg_2030) <= 16
        assert 10 <= len(hk_2030) <= 18
        assert dt.date(2030, 2, 14) not in sg_2030

    def test_usdjpy_vs_eurusd_year_end_turn_windows_differ(self):
        from src.strategies.turn_detector import get_turns_in_interval
        jpy_ye = get_turns_in_interval(
            dt.date(2026, 12, 20), dt.date(2027, 1, 10), pair="USDJPY", types=["Year-End"]
        )
        eur_ye = get_turns_in_interval(
            dt.date(2026, 12, 20), dt.date(2027, 1, 10), pair="EURUSD", types=["Year-End"]
        )
        assert len(jpy_ye) == 1
        assert len(eur_ye) == 1
        # Japan bank holiday on Dec 31 pushes pre-turn value date to Dec 30
        assert jpy_ye[0]["turn_start"] == dt.date(2026, 12, 30)
        assert jpy_ye[0]["turn_end"] == dt.date(2027, 1, 4)
        assert jpy_ye[0]["accrual_days"] == 5
        # EURUSD trades on Dec 31
        assert eur_ye[0]["turn_start"] == dt.date(2026, 12, 31)
        assert eur_ye[0]["turn_end"] == dt.date(2027, 1, 4)
        assert eur_ye[0]["accrual_days"] == 4

    def test_usdcnh_golden_week_turn_window(self):
        from src.strategies.turn_detector import get_turns_in_interval
        turns = get_turns_in_interval(
            dt.date(2026, 9, 25), dt.date(2026, 10, 12), pair="USDCNH"
        )
        gw = [t for t in turns if t.get("signature") == "CN-Golden-Week" or t["turn_start"] == dt.date(2026, 9, 30)]
        assert len(gw) >= 1
        t0 = gw[0]
        assert t0["turn_start"] == dt.date(2026, 9, 30)
        assert t0["turn_end"] == dt.date(2026, 10, 8)
        assert t0["accrual_days"] == 8
        assert t0["turn_days"] == 8
        assert t0["signature"] == "CN-Golden-Week"

    def test_jpy_fiscal_signatures(self):
        from src.strategies.turn_detector import get_turns_in_interval
        q1 = get_turns_in_interval(
            dt.date(2026, 3, 25), dt.date(2026, 4, 5), pair="USDJPY", types=["Quarter-End"]
        )
        q3 = get_turns_in_interval(
            dt.date(2026, 9, 25), dt.date(2026, 10, 5), pair="USDJPY", types=["Quarter-End"]
        )
        assert q1[0]["signature"] == "JP-Fiscal-Year-End"
        assert q3[0]["signature"] == "JP-Fiscal-Half-Year"

    def test_extended_currency_holidays_krw_and_aud(self):
        from src.strategies.turn_detector import get_holidays_for_pair, is_joint_business_day
        krw_hols = get_holidays_for_pair("USDKRW")
        aud_hols = get_holidays_for_pair("AUDUSD")
        # 2026-09-25 is Chuseok in South Korea
        assert dt.date(2026, 9, 25) in krw_hols
        assert is_joint_business_day(dt.date(2026, 9, 25), "USDKRW") is False
        # 2026-01-26 is Australia Day
        assert dt.date(2026, 1, 26) in aud_hols
        assert is_joint_business_day(dt.date(2026, 1, 26), "AUDUSD") is False

    def test_spot_and_standard_pillar_dates_eom(self):
        from src.strategies.turn_detector import get_spot_lag, get_spot_date, get_standard_pillar_dates
        assert get_spot_lag("USDCAD") == 1
        assert get_spot_lag("EURUSD") == 2
        # Trade date 2026-02-25 (Wed) -> Spot 2026-02-27 (Fri, last bday of Feb)
        spot = get_spot_date(dt.date(2026, 2, 25), "EURUSD")
        assert spot == dt.date(2026, 2, 27)
        pillars = get_standard_pillar_dates(dt.date(2026, 2, 25), "EURUSD", tenors=["ON", "TN", "Spot", "SN", "1W", "1M", "2M"])
        assert pillars["Spot"] == dt.date(2026, 2, 27)
        # End-End rule: Feb 27 is EOM -> 1M is Mar 31, 2M is Apr 30
        assert pillars["1M"] == dt.date(2026, 3, 31)
        assert pillars["2M"] == dt.date(2026, 4, 30)

    def test_compute_turn_jump_premium_matches_pricer_basis(self):
        from src.strategies.turn_detector import compute_turn_jump_premium
        from src.pricing.fx_forward_pricer import FXForwardPricer
        res_jpy = compute_turn_jump_premium(155.0, -15.0, 0.0, "USDJPY", "Year-End", turn_days=2)
        bps_pricer = FXForwardPricer.points_to_turn_jump(155.0, -15.0, "USDJPY", turn_days=2)
        assert abs(res_jpy["turn_jump_rate_bps"] - bps_pricer) < 1e-6
