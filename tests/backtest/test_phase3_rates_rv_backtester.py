from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from src.backtest.rates_rv_backtester import RatesRVBacktester, calculate_swap_dv01


def test_rates_rv_maps_all_tenors_flies_and_non_usd_currencies():
    for ccy in ("USD", "EUR", "GBP", "JPY", "HKD", "SGD", "THB", "AUD", "KRW", "CNH"):
        bt = RatesRVBacktester(dt.date(2026, 6, 1), dt.date(2026, 6, 30), ccy=ccy)
        m_30 = bt._map_tenor_to_tickers("30Y")
        assert "s30_ticker" in m_30 and m_30["tenor"] == 30.0
        m_fly = bt._map_tenor_to_tickers("2s5s10s")
        assert {"s2_ticker", "s5_ticker", "s10_ticker", "s30_ticker"}.issubset(m_fly.keys())
        m_long_fly = bt._map_tenor_to_tickers("5s10s30s")
        assert m_long_fly["leg_tenors"] == (5.0, 10.0, 30.0)
        assert bt._map_tenor_to_tickers("1s2s5s")["leg_tenors"] == (1.0, 2.0, 5.0)
        assert bt._map_tenor_to_tickers("3s5s7s")["leg_tenors"] == (3.0, 5.0, 7.0)
        assert bt._map_tenor_to_tickers("2s5s")["leg_tenors"] == (2.0, 5.0)
        assert bt._map_tenor_to_tickers("5s30s")["leg_tenors"] == (5.0, 30.0)


def test_rates_rv_uses_entry_par_rate_business_day_rebalance_unwinds_and_flies():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 7, 15)
    bt = RatesRVBacktester(start, end, ccy="USD", sizing_mode="dv01_target", target_dv01=10_000.0)
    bt.engine.generate_trade_ideas = lambda *a, **k: pd.DataFrame(
        [
            {
                "Currency": "USD",
                "Tenor": "2s5s10s",
                "Strategy": "Butterfly",
                "Direction": "RECEIVE_BELLY",
                "Conviction": 5,
                "Rationale": "Rich wings",
            }
        ]
    )
    curve_map = {"USOSFR2 Curncy": 3.60, "USOSFR5 Curncy": 4.25, "USOSFR10 Curncy": 4.55}
    bt.backtester.get_historical_price = lambda tk, d: curve_map.get(tk, 4.10)

    submitted = []
    orig_add = bt.backtester.add_trade

    def _rec(tid, ttype, specs):
        submitted.append((tid, ttype, dict(specs)))
        return orig_add(tid, ttype, specs)

    bt.backtester.add_trade = _rec
    df = bt.run(rebalance_days=14)
    assert not df.empty

    # First rebalance must emit 3 legs (2Y, 5Y, 10Y) at actual historical entry par rates (NOT 4.0%!)
    first_batch = submitted[:3]
    assert len(first_batch) == 3
    by_tenor = {s["tenor"]: s for _, _, s in first_batch}
    assert by_tenor[2.0]["fixed_rate"] == pytest.approx(3.60)
    assert by_tenor[5.0]["fixed_rate"] == pytest.approx(4.25)
    assert by_tenor[10.0]["fixed_rate"] == pytest.approx(4.55)
    assert by_tenor[2.0]["type"] == "payer"
    assert by_tenor[5.0]["type"] == "receiver"
    assert by_tenor[10.0]["type"] == "payer"

    # All rebalance entry & expiry dates must be weekdays (Mon-Fri), and batch 1 must unwind on batch 2 entry!
    for _, _, s in submitted:
        assert s["entry_date"].weekday() < 5
        assert s["expiry"].weekday() < 5
    batch2_entry = submitted[3][2]["entry_date"]
    assert all(s["expiry"] == batch2_entry for _, _, s in first_batch)

    # Butterfly wings must be DV01-neutral against belly: DV01(2Y) + DV01(10Y) ~= DV01(5Y)
    dv_2 = calculate_swap_dv01(2.0, by_tenor[2.0]["notional"], by_tenor[2.0]["fixed_rate"])
    dv_5 = calculate_swap_dv01(5.0, by_tenor[5.0]["notional"], by_tenor[5.0]["fixed_rate"])
    dv_10 = calculate_swap_dv01(10.0, by_tenor[10.0]["notional"], by_tenor[10.0]["fixed_rate"])
    assert dv_2 == pytest.approx(0.5 * dv_5, rel=0.02)
    assert dv_10 == pytest.approx(0.5 * dv_5, rel=0.02)


def test_rates_rv_missing_par_rate_fails_closed():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 15)
    for strategy, tenor, direction, partial_map in (
        ("Outright", "10Y", "PAY", {"USOSFR2 Curncy": 3.60}),
        ("Curve Trade", "2s10s", "STEEPENER", {"USOSFR2 Curncy": 3.60}),
        ("Butterfly", "2s5s10s", "PAY_BELLY", {"USOSFR2 Curncy": 3.60, "USOSFR5 Curncy": 4.25}),
    ):
        bt = RatesRVBacktester(start, end, ccy="USD")
        bt.engine.generate_trade_ideas = lambda *a, s=strategy, t=tenor, d=direction, **k: pd.DataFrame(
            [
                {
                    "Currency": "USD",
                    "Tenor": t,
                    "Strategy": s,
                    "Direction": d,
                    "Conviction": 5,
                    "Rationale": "Missing entry par rate",
                }
            ]
        )
        bt.backtester.get_historical_price = lambda tk, d, pm=partial_map: pm.get(tk)

        submitted = []
        bt.backtester.add_trade = lambda tid, ttype, specs: submitted.append((tid, ttype, dict(specs)))
        df = bt.run(rebalance_days=10)
        assert df.empty
        assert submitted == []


def test_rates_rv_30y_outright_and_eur_5s10s30s_pay_belly():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 15)

    # 30Y outright in GBP
    bt_gbp = RatesRVBacktester(start, end, ccy="GBP", sizing_mode="dv01_target", target_dv01=8_000.0)
    bt_gbp.engine.generate_trade_ideas = lambda *a, **k: pd.DataFrame(
        [
            {
                "Currency": "GBP",
                "Tenor": "30Y",
                "Strategy": "Outright",
                "Direction": "PAY",
                "Conviction": 5,
                "Rationale": "Long end selloff",
            }
        ]
    )
    gbp_map = {"BPSWS2 Curncy": 4.10, "BPSWS10 Curncy": 4.35, "BPSWS30 Curncy": 4.72}
    bt_gbp.backtester.get_historical_price = lambda tk, d: gbp_map.get(tk, 4.20)
    submitted_gbp = []
    orig_add_gbp = bt_gbp.backtester.add_trade
    bt_gbp.backtester.add_trade = lambda tid, ttype, specs: (
        submitted_gbp.append(dict(specs)),
        orig_add_gbp(tid, ttype, specs),
    )[1]
    df_gbp = bt_gbp.run(rebalance_days=20)
    assert not df_gbp.empty
    assert len(submitted_gbp) == 1
    assert submitted_gbp[0]["tenor"] == 30.0
    assert submitted_gbp[0]["fixed_rate"] == pytest.approx(4.72)
    assert submitted_gbp[0]["type"] == "payer"
    assert submitted_gbp[0]["currency"] == "GBP"

    # EUR 5s10s30s PAY_BELLY fly
    bt_eur = RatesRVBacktester(start, end, ccy="EUR", sizing_mode="dv01_target", target_dv01=10_000.0)
    bt_eur.engine.generate_trade_ideas = lambda *a, **k: pd.DataFrame(
        [
            {
                "Currency": "EUR",
                "Tenor": "5s10s30s",
                "Strategy": "Fly",
                "Direction": "PAY_BELLY",
                "Conviction": 5,
                "Rationale": "Cheap belly",
            }
        ]
    )
    eur_map = {"EUSA5 Curncy": 2.45, "EUSA10 Curncy": 2.68, "EUSA30 Curncy": 2.91}
    bt_eur.backtester.get_historical_price = lambda tk, d: eur_map.get(tk, 2.50)
    submitted_eur = []
    orig_add_eur = bt_eur.backtester.add_trade
    bt_eur.backtester.add_trade = lambda tid, ttype, specs: (
        submitted_eur.append(dict(specs)),
        orig_add_eur(tid, ttype, specs),
    )[1]
    df_eur = bt_eur.run(rebalance_days=20)
    assert not df_eur.empty
    assert len(submitted_eur) == 3
    by_tenor = {s["tenor"]: s for s in submitted_eur}
    assert by_tenor[5.0]["fixed_rate"] == pytest.approx(2.45)
    assert by_tenor[10.0]["fixed_rate"] == pytest.approx(2.68)
    assert by_tenor[30.0]["fixed_rate"] == pytest.approx(2.91)
    assert by_tenor[5.0]["type"] == "receiver"
    assert by_tenor[10.0]["type"] == "payer"
    assert by_tenor[30.0]["type"] == "receiver"


def test_rates_rv_business_day_schedule_rolls_weekend_start_and_end():
    # 2026-06-06 is Saturday -> rolls to Mon 2026-06-08; 2026-06-21 is Sunday -> rolls to Fri 2026-06-19
    bt = RatesRVBacktester(dt.date(2026, 6, 6), dt.date(2026, 6, 21), ccy="USD")
    bt.engine.generate_trade_ideas = lambda *a, **k: pd.DataFrame(
        [
            {
                "Currency": "USD",
                "Tenor": "5s30s",
                "Strategy": "Curve Trade",
                "Direction": "FLATTENER",
                "Conviction": 4,
                "Rationale": "Curve flatten",
            }
        ]
    )
    bt.backtester.get_historical_price = lambda tk, d: 4.30 if "5" in tk else 4.65
    submitted = []
    bt.backtester.add_trade = lambda tid, ttype, specs: submitted.append(dict(specs))
    bt.run(rebalance_days=5)

    assert len(submitted) >= 4
    for s in submitted:
        assert s["entry_date"].weekday() < 5
        assert s["expiry"].weekday() < 5
        assert s["expiry"] > s["entry_date"]
    assert submitted[0]["entry_date"] == dt.date(2026, 6, 8)
    assert {s["tenor"]: s["type"] for s in submitted[:2]} == {5.0: "payer", 30.0: "receiver"}


def test_rates_rv_unwinds_batches_at_expiry_and_preserves_cumulative_realized_pnl():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 7, 15)
    bt = RatesRVBacktester(start, end, ccy="USD", sizing_mode="dv01_target", target_dv01=10_000.0)
    bt.engine.generate_trade_ideas = lambda *a, **k: pd.DataFrame(
        [
            {
                "Currency": "USD",
                "Tenor": "10Y",
                "Strategy": "Outright",
                "Direction": "RECEIVE",
                "Conviction": 5,
                "Rationale": "Test unwind",
            }
        ]
    )

    # Batch 1 enters 2026-06-01 at 4.50%; curve rallies to 4.00% during Batch 1, then stays flat at 4.00%
    def _px(tk, d):
        if d <= dt.date(2026, 6, 1):
            return 4.50
        return 4.00

    bt.backtester.get_historical_price = _px
    df = bt.run(rebalance_days=14)
    assert not df.empty

    trades = bt.backtester.trades
    assert len(trades) >= 2
    batch1 = trades[0]
    tid1 = batch1["trade_id"]
    results_1 = bt.backtester.results[tid1]
    assert max(results_1.keys()) <= batch1["expiry"]
    assert batch1["expiry"] < end

    realized_1 = sum(v["daily_pnl"] for v in results_1.values())
    assert realized_1 > 100_000.0
    other_pnl = sum(
        v["daily_pnl"]
        for tid, res_map in bt.backtester.results.items()
        if tid != tid1
        for v in res_map.values()
    )

    # Post-expiry dates must NOT revalue Batch 1 and cumulative PnL must preserve Batch 1's realized gain
    pnl_vec = bt.backtester.get_pnl_vector(initial_capital=1_000_000.0, reporting_currency="USD")
    post_expiry = df[df["date"] > batch1["expiry"]]
    assert not post_expiry.empty
    assert all(tid1 not in row["details"] for _, row in post_expiry.iterrows())
    assert float(pnl_vec["cumulative_total_pnl"].iloc[-1]) == pytest.approx(realized_1 + other_pnl, abs=1e-6)
    assert float(df["portfolio_pnl"].sum()) == pytest.approx(realized_1 + other_pnl, abs=1e-6)
    assert float(pnl_vec["cumulative_total_pnl"].iloc[-1]) > 100_000.0


def test_rates_rv_2s5s10s_proportional_max_notional_preserves_dv01_neutrality():
    start, end = dt.date(2026, 6, 1), dt.date(2026, 6, 10)
    bt = RatesRVBacktester(
        start,
        end,
        ccy="USD",
        sizing_mode="dv01_target",
        target_dv01=100_000.0,
        max_notional=100_000_000.0,
    )
    bt.engine.generate_trade_ideas = lambda *a, **k: pd.DataFrame(
        [
            {
                "Currency": "USD",
                "Tenor": "2s5s10s",
                "Strategy": "Butterfly",
                "Direction": "RECEIVE_BELLY",
                "Conviction": 5,
                "Rationale": "Capped fly neutrality",
            }
        ]
    )
    curve_map = {"USOSFR2 Curncy": 4.00, "USOSFR5 Curncy": 4.20, "USOSFR10 Curncy": 4.50}
    bt.backtester.get_historical_price = lambda tk, d: curve_map.get(tk, 4.20)
    submitted = []
    bt.backtester.add_trade = lambda tid, ttype, specs: submitted.append(dict(specs))
    bt.run(rebalance_days=20)

    assert len(submitted) == 3
    by_tenor = {s["tenor"]: s for s in submitted}
    assert max(s["notional"] for s in submitted) == pytest.approx(100_000_000.0, rel=1e-9)
    assert by_tenor[2.0]["notional"] == pytest.approx(100_000_000.0, rel=1e-9)

    dv_w1 = calculate_swap_dv01(2.0, by_tenor[2.0]["notional"], by_tenor[2.0]["fixed_rate"])
    dv_b = calculate_swap_dv01(5.0, by_tenor[5.0]["notional"], by_tenor[5.0]["fixed_rate"])
    dv_w2 = calculate_swap_dv01(10.0, by_tenor[10.0]["notional"], by_tenor[10.0]["fixed_rate"])
    assert abs((dv_w1 + dv_w2) - dv_b) < 1e-6
