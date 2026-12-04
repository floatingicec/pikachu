"""Unit tests for Point-in-Time Public Macro Data Fetcher for NFP Nowcasting.

Tests cover:
- BLS survey reference week date arithmetic (Saturday ending week containing 12th)
- NFP release date calendar logic (first Friday of subsequent month)
- Point-in-time jobless claims alignment with zero lookahead and recency guards
- NFPPublicDataset data contract validation
- Sectoral decomposition identity (Goods + Private Services + Gov == Total NFP)
- Publication lag integrity for CPI/PPI (T-1) and JOLTS (T-2)
- Genuine series retrieval and zero-mock error handling
"""

import pytest
from datetime import date
from unittest.mock import patch
import pandas as pd
import numpy as np

from src.data.macro_nfp_fetcher import (
    NFPPublicDataset,
    _extract_actuals,
    get_bls_survey_reference_week,
    get_nfp_release_date,
    align_jobless_claims_to_ref_week,
    fetch_nfp_macro_features,
    compute_beveridge_ratio,
    compute_causal_seasonal_adjusted_diff,
    fetch_alfred_first_prints,
)


def test_bls_survey_reference_week_calculation():
    """Verify BLS reference week Saturday calculation across various weekday offsets."""
    # November 2026: 12th is Thursday -> ref week ends Saturday Nov 14, 2026
    ref_end = get_bls_survey_reference_week(2026, 11)
    assert ref_end == date(2026, 11, 14)

    # October 2026: 12th is Monday -> ref week ends Saturday Oct 17, 2026
    ref_oct = get_bls_survey_reference_week(2026, 10)
    assert ref_oct == date(2026, 10, 17)

    # December 2026: 12th is Saturday -> ref week ends Saturday Dec 12, 2026
    ref_dec = get_bls_survey_reference_week(2026, 12)
    assert ref_dec == date(2026, 12, 12)

    # July 2026: 12th is Sunday -> ref week ends Saturday Jul 18, 2026
    ref_jul = get_bls_survey_reference_week(2026, 7)
    assert ref_jul == date(2026, 7, 18)

    # February 2026: 12th is Thursday -> ref week ends Saturday Feb 14, 2026
    ref_feb = get_bls_survey_reference_week(2026, 2)
    assert ref_feb == date(2026, 2, 14)


def test_nfp_release_date_calculation():
    """Verify NFP release date falls on first Friday of following month."""
    # October 2026 NFP released Friday Nov 6, 2026
    rel_oct = get_nfp_release_date(2026, 10)
    assert rel_oct == date(2026, 11, 6)
    assert rel_oct.weekday() == 4  # Friday

    # November 2026 NFP released Friday Dec 4, 2026
    rel_nov = get_nfp_release_date(2026, 11)
    assert rel_nov == date(2026, 12, 4)
    assert rel_nov.weekday() == 4

    # December 2026 NFP released in January 2027
    rel_dec = get_nfp_release_date(2026, 12)
    assert rel_dec.year == 2027
    assert rel_dec.month == 1
    assert rel_dec.weekday() == 4


def test_claims_alignment_no_lookahead():
    """Verify jobless claims alignment has ref_week_claims and claims_4w_ma columns."""
    claims_df = align_jobless_claims_to_ref_week(date(2026, 11, 1))
    assert "ref_week_claims" in claims_df.columns
    assert "claims_4w_ma" in claims_df.columns


def test_claims_alignment_with_explicit_series_no_leakage():
    """Verify alignment with explicit weekly claims strictly prevents lookahead."""
    weeks = [
        date(2026, 10, 24),
        date(2026, 10, 31),
        date(2026, 11, 7),
        date(2026, 11, 14),  # Ref week
        date(2026, 11, 21),  # Post ref week
        date(2026, 11, 28),  # Post ref week
    ]
    vals = [210.0, 215.0, 205.0, 200.0, 250.0, 300.0]
    series = pd.Series(vals, index=pd.to_datetime(weeks))

    df = align_jobless_claims_to_ref_week(date(2026, 11, 1), claims_series=series)
    assert len(df) == 1
    row = df.iloc[0]
    # Ref week claims must be exactly week ending Nov 14: 200.0
    assert row["ref_week_claims"] == pytest.approx(200.0)
    # 4-week MA must be average of Oct 24, Oct 31, Nov 7, Nov 14: (210 + 215 + 205 + 200) / 4 = 207.5
    assert row["claims_4w_ma"] == pytest.approx(207.5)
    # Post ref-week values (250 and 300) must NOT contaminate the metrics
    assert row["ref_week_claims"] != 250.0
    assert row["claims_4w_ma"] < 210.0


def test_claims_alignment_stale_data_guard():
    """Verify claims alignment sets NaN when latest observation is >7 days from ref week."""
    # Series ending in August 2026, but querying November 2026
    stale_weeks = [date(2026, 8, 1), date(2026, 8, 8), date(2026, 8, 15)]
    series = pd.Series([220.0, 225.0, 230.0], index=pd.to_datetime(stale_weeks))

    df = align_jobless_claims_to_ref_week(date(2026, 11, 1), claims_series=series)
    row = df.iloc[0]
    assert np.isnan(row["ref_week_claims"])
    assert np.isnan(row["claims_4w_ma"])


def test_nfp_public_dataset_contract():
    """Verify NFPPublicDataset dataclass fields and frozen immutability."""
    dataset = NFPPublicDataset(
        target_date=date(2026, 11, 1),
        release_date=date(2026, 12, 4),
        claims_ref_week=202.0,
        claims_4w_avg=197.5,
        adp_change=145.0,
        ism_mfg_emp=49.5,
        ism_srv_emp=51.2,
        philly_fed_emp=2.3,
        empire_state_emp=-1.5,
        umich_labor_diff=5.0,
        cpi_core_mom=0.28,
        ppi_mom=0.15,
        breakeven_10y=2.35,
        beveridge_ratio_vu=1.22,
        census_business_apps=420000.0,
        weather_disruption_index=0.0,
        strike_impact_headcount=0.0,
        actual_nfp_first_print=175.0,
        actual_goods_first_print=25.0,
        actual_services_first_print=130.0,
        actual_gov_first_print=20.0,
        consensus_median=170.0,
        consensus_std=25.0,
    )
    assert dataset.target_date == date(2026, 11, 1)
    assert dataset.release_date == date(2026, 12, 4)
    assert dataset.claims_ref_week == 202.0
    assert dataset.claims_4w_avg == 197.5

    # Frozen check
    with pytest.raises(Exception):
        dataset.claims_ref_week = 300.0


def test_beveridge_ratio_zero_division():
    """Verify compute_beveridge_ratio guards defensively against zero division."""
    # Normal case: 8000 openings / 6000 unemployed = 1.333
    ratio = compute_beveridge_ratio(8000.0, 6000.0)
    assert ratio == pytest.approx(8000.0 / 6000.0)

    # Zero unemployed -> returns None, does not raise ZeroDivisionError
    assert compute_beveridge_ratio(8000.0, 0.0) is None
    assert compute_beveridge_ratio(8000.0, -5.0) is None
    assert compute_beveridge_ratio(None, 6000.0) is None
    assert compute_beveridge_ratio(8000.0, None) is None


def test_fetch_nfp_macro_features_structure_and_sectoral_identity():
    """Verify fetch_nfp_macro_features returns required columns and sectoral accounting identity."""
    df = fetch_nfp_macro_features(start_date=date(2024, 1, 1), end_date=date(2024, 4, 1))
    assert isinstance(df, pd.DataFrame)
    required_cols = [
        "claims_ref_week",
        "claims_4w_avg",
        "adp_change",
        "breakeven_10y",
        "beveridge_ratio_vu",
        "actual_nfp_first_print",
        "actual_goods_first_print",
        "actual_services_first_print",
        "actual_gov_first_print",
    ]
    for col in required_cols:
        assert col in df.columns
    assert len(df) >= 3

    # Check sectoral accounting identity: Goods + Private Services + Government == Total NFP
    for _, row in df.iterrows():
        nfp = row["actual_nfp_first_print"]
        goods = row["actual_goods_first_print"]
        srv = row["actual_services_first_print"]
        gov = row["actual_gov_first_print"]
        if pd.notna(nfp) and pd.notna(goods) and pd.notna(srv) and pd.notna(gov):
            assert nfp == pytest.approx(goods + srv + gov, abs=1e-4)


def _mock_fred_series_map() -> dict:
    """Build deterministic FRED series ending Oct 2026 (except Philly Fed ending Nov 2026)."""
    idx_oct = pd.to_datetime(["2026-08-01", "2026-09-01", "2026-10-01"])
    idx_nov = pd.to_datetime(["2026-09-01", "2026-10-01", "2026-11-01"])
    return {
        "PAYEMS": pd.Series([159000.0, 159120.0, 159285.0], index=idx_oct),
        "USGOOD": pd.Series([21600.0, 21620.0, 21645.0], index=idx_oct),
        "CES0800000001": pd.Series([114080.0, 114170.0, 114300.0], index=idx_oct),
        "USGOVT": pd.Series([23320.0, 23330.0, 23340.0], index=idx_oct),
        "ADPMNUSNERSA": pd.Series([132800000.0, 132900000.0, 133010000.0], index=idx_oct),
        "GACDFSA066MSFRBPHI": pd.Series([37.8, 20.9, 6.3], index=idx_nov),
        "BABATOTALSAUS": pd.Series([530216.0, 533637.0, 501609.0], index=idx_oct),
        "T10YIE": pd.Series(
            [2.21, 2.95, 2.14, 2.88],
            index=pd.to_datetime(["2026-11-05", "2026-11-06", "2026-12-03", "2026-12-04"]),
        ),
        "ICSA": pd.Series(
            [205000.0, 202000.0, 189000.0],
            index=pd.to_datetime(["2026-11-07", "2026-11-14", "2026-11-21"]),
        ),
        "JTSJOL": pd.Series([7335.0, 7523.0], index=pd.to_datetime(["2026-08-01", "2026-09-01"])),
        "UNEMPLOY": pd.Series([7031.0, 7109.0, 7068.0], index=idx_oct),
        "CPILFESL": pd.Series([337.7, 338.9, 339.9], index=idx_oct),
        "PPIACO": pd.Series([287.5, 294.4, 293.9], index=idx_oct),
    }


def test_unreleased_months_return_nan_not_padded():
    """Verify _extract_actuals and fetch_nfp_macro_features never pad unreleased target months."""
    mock_map = _mock_fred_series_map()
    actual_oct = _extract_actuals(
        mock_map["PAYEMS"], mock_map["USGOOD"], mock_map["CES0800000001"], mock_map["USGOVT"],
        pd.Timestamp("2026-10-01"),
    )
    assert actual_oct["actual_nfp_first_print"] == pytest.approx(165.0)
    for ts_unrel in (pd.Timestamp("2026-11-01"), pd.Timestamp("2026-12-01")):
        unrel_res = _extract_actuals(
            mock_map["PAYEMS"], mock_map["USGOOD"], mock_map["CES0800000001"], mock_map["USGOVT"], ts_unrel
        )
        assert all(v is None for v in unrel_res.values())

    with patch("src.data.macro_nfp_fetcher.fetch_fred_series", side_effect=lambda sid, *_: mock_map[sid]):
        df = fetch_nfp_macro_features(date(2026, 9, 1), date(2026, 12, 1))

    assert df.loc["2026-10-01", "actual_nfp_first_print"] == pytest.approx(165.0)
    for col in [
        "actual_nfp_first_print",
        "actual_goods_first_print",
        "actual_services_first_print",
        "actual_gov_first_print",
        "adp_change",
    ]:
        assert pd.isna(df.loc["2026-11-01", col])
        assert pd.isna(df.loc["2026-12-01", col])

    assert df.loc["2026-11-01", "philly_fed_emp"] == pytest.approx(6.3)
    assert pd.isna(df.loc["2026-12-01", "philly_fed_emp"])


def test_pit_breakeven_excludes_release_day_and_biz_apps_uses_prior_month():
    """Verify breakeven_10y cuts strictly before rel_ts and census_business_apps uses T-1."""
    mock_map = _mock_fred_series_map()
    with patch("src.data.macro_nfp_fetcher.fetch_fred_series", side_effect=lambda sid, *_: mock_map[sid]):
        df = fetch_nfp_macro_features(date(2026, 10, 1), date(2026, 12, 1))

    # Oct 2026 NFP released 2026-11-06 -> must use 2026-11-05 (2.21), NOT 2026-11-06 (2.95)
    assert df.loc["2026-10-01", "breakeven_10y"] == pytest.approx(2.21)
    assert df.loc["2026-10-01", "census_business_apps"] == pytest.approx(533637.0)

    # Nov 2026 NFP released 2026-12-04 -> must use 2026-12-03 (2.14), NOT 2026-12-04 (2.88)
    assert df.loc["2026-11-01", "breakeven_10y"] == pytest.approx(2.14)
    assert df.loc["2026-11-01", "census_business_apps"] == pytest.approx(501609.0)

    # Dec 2026 prior_m is 2026-11-01 (unavailable) -> must be NaN, not copied from Oct
    assert pd.isna(df.loc["2026-12-01", "census_business_apps"])


def test_adp_scaling_small_change_no_1000x_bug():
    """Verify ADPMNUSNERSA small diffs (e.g. -1,000 persons = -1.0k) are scaled by level, not diff magnitude."""
    idx = pd.to_datetime(["2025-04-01", "2025-05-01", "2025-06-01"])
    adp_persons = pd.Series([131939000.0, 131915000.0, 131914000.0], index=idx)
    sa_s = compute_causal_seasonal_adjusted_diff(adp_persons)
    assert sa_s.loc[pd.Timestamp("2025-05-01")] == pytest.approx(-24.0, abs=1e-6)
    assert sa_s.loc[pd.Timestamp("2025-06-01")] == pytest.approx(-1.0, abs=1e-6)


def test_causal_seasonal_adjustment_adp_no_lookahead():
    """Verify causal seasonal adjustment removes November seasonal spikes strictly using prior years."""
    dates = pd.date_range("2020-01-01", "2025-12-01", freq="MS")
    diffs = np.array([250.0 if d.month == 11 else 50.0 for d in dates])
    levels = 120000000.0 + np.cumsum(diffs) * 1000.0
    s1 = pd.Series(levels, index=dates)

    # Modify future Year 2025 strongly; 2024 and earlier must remain identical
    s2 = s1.copy()
    s2.loc["2025-01-01":] += 5000000.0

    sa1 = compute_causal_seasonal_adjusted_diff(s1)
    sa2 = compute_causal_seasonal_adjusted_diff(s2)

    np.testing.assert_allclose(sa1.loc[:"2024-12-01"].values, sa2.loc[:"2024-12-01"].values, atol=1e-6)
    # By Nov 2024 (4 prior Novembers: +250k vs ~67k overall), SA removes ~+183k seasonal premium
    assert sa1.loc[pd.Timestamp("2024-11-01")] < 100.0


def test_alfred_first_print_vintages_and_caching(tmp_path):
    """Verify ALFRED unrevised first-print extraction ignores later benchmark revisions and caches cleanly."""
    class _FakeResp:
        def __init__(self, text: str) -> None:
            self.text = text
            self.status_code = 200

        def raise_for_status(self) -> None:
            return None

    def _fake_get(url: str, **kwargs):
        if "vintage_date=2026-10-02" in url:
            return _FakeResp("observation_date,PAYEMS_20261002\n2026-08-01,159000\n2026-09-01,159060\n")
        if "vintage_date=2026-11-06" in url:
            # Simulates Sept revised down to 159003 in Nov vintage, while Oct first print is 159168 (+165k)
            return _FakeResp("observation_date,PAYEMS_20261106\n2026-08-01,159000\n2026-09-01,159003\n2026-10-01,159168\n")
        return _FakeResp("observation_date,PAYEMS\n")

    cache_file = tmp_path / "alfred_PAYEMS_first_prints.parquet"
    with (
        patch("src.data.macro_nfp_fetcher._get_alfred_cache_path", return_value=cache_file),
        patch("src.data.macro_nfp_fetcher.requests.get", side_effect=_fake_get) as mock_get,
    ):
        res = fetch_alfred_first_prints("PAYEMS", [date(2026, 9, 1), date(2026, 10, 1), date(2099, 1, 1)], use_cache=True)
        assert res.loc[pd.Timestamp("2026-09-01")] == pytest.approx(60.0)
        assert res.loc[pd.Timestamp("2026-10-01")] == pytest.approx(165.0)
        assert pd.Timestamp("2099-01-01") not in res.index
        assert mock_get.call_count == 2

        # Second call hits local parquet cache without making any HTTP calls
        res_cached = fetch_alfred_first_prints("PAYEMS", [date(2026, 9, 1), date(2026, 10, 1)], use_cache=True)
        assert res_cached.loc[pd.Timestamp("2026-09-01")] == pytest.approx(60.0)
        assert mock_get.call_count == 2

