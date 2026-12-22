"""Typed access to stored analytical and derived datasets."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Callable, Mapping, Protocol

from sqlalchemy import text

from .canonical_sources import CANONICAL_DATASET_IDS, load_canonical_dataset
from .context import get_current_context
from .dataset_pit_gate import (
    apply_backtest_gate,
    default_contract_registry,
    ensure_backtest_allowed,
    prepare_backtest_sql_override,
    resolve_backtest_cutoff,
    try_load_fred_pit,
)
from .requests import BfixSnapshotPublishRequest, DatasetRequest
from .types import (
    AccessPolicy,
    DataAccessError,
    DataResult,
    DataStatus,
    DataWarning,
    DatasetPublishResult,
)

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine

    from .contracts import DatasetRegistry


_DATASET_QUERIES = {
    "analytics.fx_carry.latest": """
        WITH ranked AS (
            SELECT pair, analysis_date, carry_bps, carry_zscore,
                   fwd_zscore, basis_zscore,
                   ROW_NUMBER() OVER (
                       PARTITION BY pair ORDER BY analysis_date DESC
                   ) AS rn
            FROM fx_carry_analysis
        )
        SELECT pair, analysis_date, carry_bps, carry_zscore,
               fwd_zscore, basis_zscore
        FROM ranked
        WHERE rn = 1
        ORDER BY carry_zscore DESC
    """,
    "analytics.fx_carry.history": """
        SELECT pair, analysis_date, carry_bps, carry_zscore,
               fwd_zscore, basis_zscore
        FROM fx_carry_analysis
        WHERE (:start_date IS NULL OR analysis_date >= :start_date)
        ORDER BY analysis_date, pair
    """,
    "analytics.fx_signals.recent": """
        SELECT timestamp, pair, direction, strategy, confidence,
               entry_price, is_optimal, forward_pips_pnl
        FROM fx_signal_log
        ORDER BY timestamp DESC
        LIMIT :limit
    """,
    "curves.keys": """
        SELECT curve_key, currency, curve_type, bbg_ticker,
               COUNT(DISTINCT as_of_date) AS snapshots
        FROM curve_objects
        GROUP BY curve_key, currency, curve_type, bbg_ticker
        ORDER BY currency, curve_type
    """,
    "curves.dates": """
        SELECT DISTINCT as_of_date
        FROM curve_objects
        WHERE curve_key = :curve_key
        ORDER BY as_of_date DESC
    """,
    "curves.snapshot": """
        SELECT curve_id, curve_key, currency, curve_type, as_of_date,
               source, bbg_ticker, tenor_rates
        FROM curve_objects
        WHERE curve_key = :curve_key AND as_of_date = :as_of_date
        LIMIT 1
    """,
    "curves.history": """
        SELECT as_of_date, tenor_rates
        FROM curve_objects
        WHERE curve_key = :curve_key
          AND as_of_date BETWEEN :start_date AND :end_date
        ORDER BY as_of_date
    """,
    "curves.stats": """
        SELECT curve_key, MAX(as_of_date) AS max_date, COUNT(*) AS days_cached
        FROM curve_objects
        GROUP BY curve_key
    """,
    "curves.latest_all": """
        SELECT c.curve_key, c.currency, c.curve_type, c.as_of_date,
               c.source, c.tenor_rates
        FROM curve_objects c
        INNER JOIN (
            SELECT curve_key, MAX(as_of_date) AS max_date
            FROM curve_objects
            GROUP BY curve_key
        ) m ON c.curve_key = m.curve_key AND c.as_of_date = m.max_date
        ORDER BY c.curve_key
    """,
    "market.available_symbols": """
        SELECT DISTINCT symbol
        FROM daily_prices
        ORDER BY symbol
    """,
    "macro.central_bank_communications.history": """
        SELECT communication_date AS Date,
               central_bank AS Bank,
               speaker AS Speaker,
               sentiment_score AS Score,
               sentiment_label AS Sentiment,
               key_phrase AS Key_Phrase
        FROM central_bank_communications
        WHERE communication_date BETWEEN :start_date AND :end_date
        ORDER BY communication_date, central_bank
    """,
    "commodities.inventory.history": """
        SELECT observation_date, commodity, source, inventory,
               five_year_average, unit
        FROM commodity_inventory
        WHERE commodity = :commodity
          AND source = :source
          AND observation_date >= :start_date
        ORDER BY observation_date
    """,
    "commodities.supply_demand.year": """
        SELECT commodity, report_year AS year, supply, demand,
               balance, unit
        FROM commodity_supply_demand
        WHERE commodity = :commodity AND report_year = :year
        LIMIT 1
    """,
    "market.commodity_metrics.history": """
        SELECT symbol, trade_date, iv_30d_atm, iv_1m_mny, iv_2m_mny,
               agg_volume, agg_open_interest, source, available_at
        FROM commodity_market_metrics
        WHERE (:symbol IS NULL OR symbol = :symbol)
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY symbol, trade_date
    """,
    "macro.scores.latest": """
        SELECT country_code, report_date, bop_score, inflation_score,
               growth_score, financial_score, monetary_score, fiscal_score,
               tot_score, capital_flows_score, political_score,
               composite_score, overall_sentiment
        FROM macro_scores
        WHERE country_code = :country_code
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date DESC
        LIMIT 1
    """,
    "macro.scores.latest_all": """
        WITH ranked AS (
            SELECT country_code, report_date, bop_score, inflation_score,
                   growth_score, financial_score, monetary_score, fiscal_score,
                   tot_score, capital_flows_score, political_score,
                   composite_score, overall_sentiment,
                   ROW_NUMBER() OVER (
                       PARTITION BY country_code ORDER BY report_date DESC
                   ) AS rn
            FROM macro_scores
        )
        SELECT country_code, report_date, bop_score, inflation_score,
               growth_score, financial_score, monetary_score, fiscal_score,
               tot_score, capital_flows_score, political_score,
               composite_score, overall_sentiment
        FROM ranked
        WHERE rn = 1
        ORDER BY country_code
    """,
    "fx_forwards.records": """
        SELECT pair, COUNT(DISTINCT quote_date) AS snapshots,
               MAX(quote_date) AS latest_date
        FROM fx_forwards
        GROUP BY pair
        ORDER BY pair
    """,
    "fx_forwards.dates": """
        SELECT DISTINCT quote_date AS as_of_date
        FROM fx_forwards
        WHERE pair = :pair
        ORDER BY quote_date DESC
    """,
    "fx_forwards.snapshot": """
        SELECT pair, quote_date AS val_date, tenor,
               fwd_points AS forward_points, outright AS forward_rate
        FROM fx_forwards
        WHERE pair = :pair AND quote_date = :as_of_date
        ORDER BY tenor
    """,
    "fx_forwards.history": """
        SELECT quote_date, tenor, fwd_points, outright
        FROM fx_forwards
        WHERE pair = :pair AND quote_date >= :start_date
        ORDER BY quote_date, tenor
    """,
    "fx_forwards.history_all": """
        SELECT pair, quote_date, tenor, fwd_points, outright
        FROM fx_forwards
        WHERE quote_date >= :start_date
        ORDER BY quote_date, pair, tenor
    """,
    "fx.vol_surfaces.history": """
        SELECT pair, tenor, surface_date, atm_vol, rr_25_vol, bf_25_vol
        FROM vol_surfaces
        WHERE (:tenor IS NULL OR tenor = :tenor)
          AND (:start_date IS NULL OR surface_date >= :start_date)
        ORDER BY surface_date, pair
    """,
    "fx_forwards.latest_all": """
        WITH ranked AS (
            SELECT pair, tenor, quote_date, fwd_points, outright,
                   ROW_NUMBER() OVER (
                       PARTITION BY pair, tenor ORDER BY quote_date DESC
                   ) AS rn
            FROM fx_forwards
        )
        SELECT pair, tenor, quote_date,
               fwd_points AS forward_points, outright AS forward_rate
        FROM ranked
        WHERE rn = 1
        ORDER BY pair, tenor
    """,
    "risk.limits.by_portfolio": """
        SELECT portfolio_id, asset_class, max_exposure_pct, stop_loss_pct
        FROM risk_limits
        WHERE portfolio_id = :portfolio_id
        ORDER BY asset_class
    """,
    "macro.indicators.history": """
        SELECT indicator_code, report_date, metric_value
        FROM macro_data
        WHERE country_code = :country_code
          AND angle = 'actual'
          AND report_date >= :start_date
        ORDER BY indicator_code, report_date
    """,
    "pricing.swaption_vol_cube": """
        SELECT expiry AS Expiry, underlying_tenor AS Tenor,
               normal_vol_bps AS NormalVol_bps, as_of_date
        FROM swaption_vol_surfaces
        WHERE as_of_date = (SELECT MAX(as_of_date) FROM swaption_vol_surfaces)
        ORDER BY expiry, underlying_tenor
    """,
    "rates.ois.history": """
        SELECT quote_date, tenor, rate
        FROM ir_swaps
        WHERE ccy = :ccy AND quote_date >= :start_date
        ORDER BY quote_date, tenor
    """,
    "rates.deposits.snapshot": """
        SELECT tenor, rate, val_date
        FROM ir_deposits
        WHERE ccy = :ccy
          AND val_date = (
              SELECT MAX(val_date)
              FROM ir_deposits
              WHERE ccy = :ccy AND val_date <= :as_of_date
          )
        ORDER BY tenor
    """,
    "rates.swaps.snapshot": """
        SELECT tenor, rate, val_date
        FROM ir_swaps
        WHERE ccy = :ccy
          AND val_date = (
              SELECT MAX(val_date)
              FROM ir_swaps
              WHERE ccy = :ccy AND val_date <= :as_of_date
          )
        ORDER BY tenor
    """,
    "rates.government_yields.history": """
        SELECT curve_date, ccy, tenor, discount_factor
        FROM ir_curves
        WHERE curve_date >= :start_date
          AND (:ccy IS NULL OR ccy = :ccy)
          AND tenor IN ('2Y', '5Y', '10Y')
        ORDER BY curve_date, ccy, tenor
    """,
    "rates.government_yields.currencies": """
        SELECT DISTINCT ccy
        FROM ir_curves
        ORDER BY ccy
    """,
    "rates.government_yields.latest": """
        WITH ranked AS (
            SELECT ccy, curve_date, tenor, discount_factor,
                   ROW_NUMBER() OVER (
                       PARTITION BY ccy, tenor ORDER BY curve_date DESC
                   ) AS rn
            FROM ir_curves
        )
        SELECT ccy, curve_date, tenor, discount_factor
        FROM ranked
        WHERE rn = 1 AND tenor = :tenor
        ORDER BY discount_factor DESC
    """,
    "macro.central_bank_policy.latest": """
        SELECT central_bank, as_of_date, current_rate, current_range,
               next_meeting, hold_prob, cut_25bp_prob, cut_50bp_prob,
               hike_25bp_prob, taylor_rule_estimate, output_gap,
               unemployment, gdp_nowcast, source, provider_timestamp
        FROM central_bank_policy_snapshots
        WHERE central_bank = :central_bank
        ORDER BY as_of_date DESC, provider_timestamp DESC
        LIMIT 1
    """,
    "market.intraday.recent": """
        SELECT trade_time, open_price, high_price, low_price,
               close_price, volume
        FROM minute_prices
        WHERE symbol = :symbol
        ORDER BY trade_time DESC
        LIMIT :limit
    """,
    "bonds.issuance.calendar": """
        SELECT *
        FROM bond_issuance_calendar
        LIMIT :limit
    """,
    "bonds.issuance.volume": """
        SELECT *
        FROM bond_issuance_volume
        LIMIT :limit
    """,
    "equity.china.connect_flows": """
        SELECT * FROM equity_china_connect_flows LIMIT :limit
    """,
    "equity.china.credit_impulse": """
        SELECT * FROM equity_china_credit_impulse LIMIT :limit
    """,
    "equity.china.industry": """
        SELECT * FROM equity_china_industry LIMIT :limit
    """,
    "equity.china.ah_premium": """
        SELECT * FROM equity_china_ah_premium LIMIT :limit
    """,
    "equity.china.market_temperature": """
        SELECT * FROM equity_china_market_temperature LIMIT :limit
    """,
    "equity.china.dragon_tiger": """
        SELECT * FROM equity_china_dragon_tiger LIMIT :limit
    """,
    "positioning.gamma.history": """
        SELECT trade_date, open_interest, spot_price, atm_vol
        FROM positioning_gamma_history
        WHERE currency = :currency
          AND trade_date >= :start_date
        ORDER BY trade_date
    """,
    "macro.event_releases.history": """
        SELECT release_date, actual_pit, actual_revised, survey, whisper,
               preliminary_revision, final_revision
        FROM macro_event_releases
        WHERE event_name = :event_name
          AND release_date >= :start_date
        ORDER BY release_date
    """,
    "fx.bfix.snapshot": """
        SELECT currency, f043_base_price, f193_curr_price, is_ndf_fallback
        FROM bfix_prices
        WHERE bfix_date = :target_date
        ORDER BY currency
    """,
    "macro.taylor.inputs.latest_all": """
        WITH ranked AS (
            SELECT country_code, region, report_date, inflation, output_gap,
                   policy_rate, source,
                   ROW_NUMBER() OVER (
                       PARTITION BY country_code ORDER BY report_date DESC
                   ) AS rn
            FROM macro_taylor_inputs
            WHERE (:region IS NULL OR region = :region)
        )
        SELECT country_code, report_date, inflation, output_gap,
               policy_rate, source
        FROM ranked
        WHERE rn = 1
        ORDER BY country_code
    """,
    "macro.taylor.inputs.history": """
        SELECT report_date, inflation, output_gap, policy_rate, source
        FROM macro_taylor_inputs
        WHERE country_code = :country_code
          AND report_date >= :start_date
        ORDER BY report_date
    """,
    "market.daily_prices": """
        SELECT symbol, trade_date, open_price, high_price, low_price,
               close_price, volume
        FROM daily_prices
        WHERE (:symbol IS NULL OR symbol = :symbol)
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY trade_date DESC
        LIMIT :limit
    """,
    "market.daily_prices.probe": """
        SELECT COUNT(*) AS row_count,
               MAX(trade_date) AS latest_date,
               COUNT(DISTINCT symbol) AS symbol_count
        FROM daily_prices
    """,
    "equity.korea.flows": """
        SELECT trade_date, close_price AS foreign_net_flow, volume AS foreign_futures
        FROM daily_prices
        WHERE symbol = 'equity.korea.flows'
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY trade_date
    """,
    "equity.korea.retail": """
        SELECT trade_date, close_price AS retail_value
        FROM daily_prices
        WHERE symbol = 'equity.korea.retail'
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY trade_date
    """,
    "equity.korea.seibro": """
        SELECT trade_date, close_price AS outbound_net_flow
        FROM daily_prices
        WHERE symbol = 'equity.korea.seibro'
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY trade_date
    """,
    "bop.korea.current_account": """
        SELECT report_date, period, fiscal_year, ca_balance_usd_mn, semiconductor_usd_mn
        FROM bok_bop_current_account
        ORDER BY report_date
    """,
    "bop.korea.nps_flows": """
        SELECT report_date, period, fiscal_year, equity_usd_mn, debt_usd_mn, total_usd_mn
        FROM nps_overseas_investment
        ORDER BY report_date
    """,
    "bop.korea.household_foreign_assets": """
        SELECT report_date, period, fiscal_year, equity_usd_mn, debt_usd_mn, total_usd_mn
        FROM household_overseas_investment
        ORDER BY report_date
    """,
    "bop.korea.foreign_local_holdings": """
        SELECT report_date, period, market_cap_tn_krw, foreign_net_buy_tn_krw, foreign_holdings_tn_krw, holding_ratio_pct
        FROM krx_kospi_foreign_holdings
        ORDER BY report_date
    """,
    "trade.korea.customs_flash": """
        SELECT report_date, period, period_type, total_export_usd_mn, semiconductor_usd_mn, total_import_usd_mn, trade_balance_usd_mn
        FROM kcs_customs_trade_flash
        ORDER BY report_date
    """,
    "macro.china.property.history": """
        SELECT indicator_code, metric_name, category, tier, frequency,
               report_date, metric_value, unit, raw_value, raw_unit,
               scale_factor, vendor_ticker, source, dataset_version
        FROM china_property_data
        WHERE (:indicator_code IS NULL OR indicator_code = :indicator_code)
          AND (:category IS NULL OR category = :category)
          AND (:tier IS NULL OR tier = :tier)
          AND (:frequency IS NULL OR frequency = :frequency)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, indicator_code
        LIMIT :limit
    """,
    "macro.china.property.latest": """
        WITH ranked AS (
            SELECT indicator_code, metric_name, category, tier, frequency,
                   report_date, metric_value, unit, raw_value, raw_unit,
                   scale_factor, vendor_ticker, source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY indicator_code ORDER BY report_date DESC
                   ) AS rn
            FROM china_property_data
            WHERE (:category IS NULL OR category = :category)
              AND (:frequency IS NULL OR frequency = :frequency)
              AND (:tier IS NULL OR tier = :tier)
        )
        SELECT indicator_code, metric_name, category, tier, frequency,
               report_date, metric_value, unit, raw_value, raw_unit,
               scale_factor, vendor_ticker, source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY category, indicator_code
    """,
    "macro.china.fiscal.history": """
        SELECT indicator_code, metric_name, govt_level, account_type, period_type,
               report_date, metric_value, unit, raw_value, raw_unit,
               scale_factor, vendor_ticker, source, dataset_version
        FROM china_fiscal_data
        WHERE (:indicator_code IS NULL OR indicator_code = :indicator_code)
          AND (:govt_level IS NULL OR govt_level = :govt_level)
          AND (:account_type IS NULL OR account_type = :account_type)
          AND (:period_type IS NULL OR period_type = :period_type)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, indicator_code
        LIMIT :limit
    """,
    "macro.china.fiscal.latest": """
        WITH ranked AS (
            SELECT indicator_code, metric_name, govt_level, account_type, period_type,
                   report_date, metric_value, unit, raw_value, raw_unit,
                   scale_factor, vendor_ticker, source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY indicator_code ORDER BY report_date DESC
                   ) AS rn
            FROM china_fiscal_data
            WHERE (:govt_level IS NULL OR govt_level = :govt_level)
              AND (:account_type IS NULL OR account_type = :account_type)
              AND (:period_type IS NULL OR period_type = :period_type)
        )
        SELECT indicator_code, metric_name, govt_level, account_type, period_type,
               report_date, metric_value, unit, raw_value, raw_unit,
               scale_factor, vendor_ticker, source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY govt_level, account_type, indicator_code
    """,
    "macro.china.provincial_fiscal.history": """
        SELECT province_code, province_name, region, metric_code, metric_name,
               frequency, period_type, report_date, metric_value, unit,
               raw_value, raw_unit, scale_factor, vendor_ticker, source,
               dataset_version
        FROM china_provincial_fiscal
        WHERE (:province_code IS NULL OR province_code = :province_code)
          AND (:region IS NULL OR region = :region)
          AND (:metric_code IS NULL OR metric_code = :metric_code)
          AND (:frequency IS NULL OR frequency = :frequency)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, province_code, metric_code
        LIMIT :limit
    """,
    "macro.china.provincial_fiscal.latest": """
        WITH ranked AS (
            SELECT province_code, province_name, region, metric_code, metric_name,
                   frequency, period_type, report_date, metric_value, unit,
                   raw_value, raw_unit, scale_factor, vendor_ticker, source,
                   dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY province_code, metric_code ORDER BY report_date DESC
                   ) AS rn
            FROM china_provincial_fiscal
            WHERE (:metric_code IS NULL OR metric_code = :metric_code)
              AND (:region IS NULL OR region = :region)
              AND (:frequency IS NULL OR frequency = :frequency)
        )
        SELECT province_code, province_name, region, metric_code, metric_name,
               frequency, period_type, report_date, metric_value, unit,
               raw_value, raw_unit, scale_factor, vendor_ticker, source,
               dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY metric_code, metric_value DESC
    """,
    "free.fred.history": """
        SELECT series_id, series_name, category, frequency, report_date,
               metric_value, unit, raw_value, raw_unit, scale_factor,
               source, dataset_version
        FROM fred_series_data
        WHERE (:series_id IS NULL OR series_id = :series_id)
          AND (:category IS NULL OR category = :category)
          AND (:frequency IS NULL OR frequency = :frequency)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, series_id
        LIMIT :limit
    """,
    "free.fred.latest": """
        WITH ranked AS (
            SELECT series_id, series_name, category, frequency, report_date,
                   metric_value, unit, raw_value, raw_unit, scale_factor,
                   source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY series_id ORDER BY report_date DESC
                   ) AS rn
            FROM fred_series_data
            WHERE (:category IS NULL OR category = :category)
              AND (:frequency IS NULL OR frequency = :frequency)
        )
        SELECT series_id, series_name, category, frequency, report_date,
               metric_value, unit, raw_value, raw_unit, scale_factor,
               source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY category, series_id
    """,
    "free.ken_french.history": """
        SELECT portfolio_set, factor_name, frequency, report_date,
               metric_value, unit, source, dataset_version
        FROM ken_french_factors
        WHERE (:portfolio_set IS NULL OR portfolio_set = :portfolio_set)
          AND (:factor_name IS NULL OR factor_name = :factor_name)
          AND (:frequency IS NULL OR frequency = :frequency)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, portfolio_set, factor_name
        LIMIT :limit
    """,
    "free.ken_french.latest": """
        WITH ranked AS (
            SELECT portfolio_set, factor_name, frequency, report_date,
                   metric_value, unit, source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY portfolio_set, factor_name, frequency
                       ORDER BY report_date DESC
                   ) AS rn
            FROM ken_french_factors
            WHERE (:portfolio_set IS NULL OR portfolio_set = :portfolio_set)
              AND (:frequency IS NULL OR frequency = :frequency)
        )
        SELECT portfolio_set, factor_name, frequency, report_date,
               metric_value, unit, source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY portfolio_set, frequency, factor_name
    """,
    "free.sec_edgar.filings": """
        SELECT cik, ticker, company_name, accession_number, form_type,
               filing_date, report_date, primary_document, filing_url,
               source, dataset_version
        FROM sec_edgar_filings
        WHERE (:ticker IS NULL OR ticker = :ticker)
          AND (:form_type IS NULL OR form_type = :form_type)
          AND (:start_date IS NULL OR filing_date >= :start_date)
          AND (:end_date IS NULL OR filing_date <= :end_date)
        ORDER BY filing_date DESC, ticker
        LIMIT :limit
    """,
    "free.sec_edgar.facts": """
        SELECT cik, ticker, concept, taxonomy, tag, unit, period_end,
               period_start, fiscal_year, fiscal_period, form_type,
               filed_date, accession_number, value, source, dataset_version
        FROM sec_edgar_facts
        WHERE (:ticker IS NULL OR ticker = :ticker)
          AND (:concept IS NULL OR concept = :concept)
          AND (:form_type IS NULL OR form_type = :form_type)
          AND (:start_date IS NULL OR period_end >= :start_date)
          AND (:end_date IS NULL OR period_end <= :end_date)
        ORDER BY period_end DESC, ticker, concept
        LIMIT :limit
    """,
    "free.shiller.history": """
        SELECT report_date, sp500_price, dividend, earnings, cpi, gs10,
               real_price, real_dividend, real_earnings, cape,
               excess_cape_yield, source, dataset_version
        FROM shiller_market_data
        WHERE (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date
        LIMIT :limit
    """,
    "free.shiller.latest": """
        SELECT report_date, sp500_price, dividend, earnings, cpi, gs10,
               real_price, real_dividend, real_earnings, cape,
               excess_cape_yield, source, dataset_version
        FROM shiller_market_data
        ORDER BY report_date DESC
        LIMIT 1
    """,
    "free.us_treasury.history": """
        SELECT report_date, tenor, yield_pct, unit, raw_value, raw_unit,
               scale_factor, source, dataset_version
        FROM us_treasury_yield_curve
        WHERE (:tenor IS NULL OR tenor = :tenor)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, tenor
        LIMIT :limit
    """,
    "free.us_treasury.latest": """
        SELECT report_date, tenor, yield_pct, unit, source, dataset_version
        FROM us_treasury_yield_curve
        WHERE report_date = (SELECT MAX(report_date) FROM us_treasury_yield_curve)
        ORDER BY tenor
    """,
    "free.kaggle.registry": """
        SELECT dataset_slug, file_name, row_count, column_count,
               columns_json, parquet_uri, content_hash, source,
               dataset_version, ingested_at
        FROM kaggle_dataset_registry
        WHERE (:dataset_slug IS NULL OR dataset_slug = :dataset_slug)
        ORDER BY ingested_at DESC, dataset_slug, file_name
        LIMIT :limit
    """,
    "free.crypto.history": """
        SELECT symbol, exchange, trade_date, open_price, high_price,
               low_price, close_price, volume, quote_volume, unit,
               source, dataset_version
        FROM crypto_ohlcv
        WHERE (:symbol IS NULL OR symbol = :symbol)
          AND (:exchange IS NULL OR exchange = :exchange)
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY trade_date, symbol
        LIMIT :limit
    """,
    "free.crypto.latest": """
        WITH ranked AS (
            SELECT symbol, exchange, trade_date, open_price, high_price,
                   low_price, close_price, volume, quote_volume, unit,
                   source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY symbol ORDER BY trade_date DESC
                   ) AS rn
            FROM crypto_ohlcv
        )
        SELECT symbol, exchange, trade_date, open_price, high_price,
               low_price, close_price, volume, quote_volume, unit,
               source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY symbol
    """,
    "free.finra.short_interest": """
        SELECT symbol, issue_name, settlement_date, short_position,
               prev_short_position, avg_daily_volume, days_to_cover,
               change_pct, market_class, source, dataset_version
        FROM finra_short_interest
        WHERE (:symbol IS NULL OR symbol = :symbol)
          AND (:start_date IS NULL OR settlement_date >= :start_date)
          AND (:end_date IS NULL OR settlement_date <= :end_date)
        ORDER BY settlement_date DESC, symbol
        LIMIT :limit
    """,
    "free.finra.regsho": """
        SELECT symbol, trade_date, short_volume, short_exempt_volume,
               total_volume, short_ratio, market, source, dataset_version
        FROM finra_regsho_daily
        WHERE (:symbol IS NULL OR symbol = :symbol)
          AND (:start_date IS NULL OR trade_date >= :start_date)
          AND (:end_date IS NULL OR trade_date <= :end_date)
        ORDER BY trade_date DESC, symbol
        LIMIT :limit
    """,
    "free.cftc_cot.history": """
        SELECT report_type, contract_code, contract_name, asset_class,
               report_date, open_interest,
               noncomm_long, noncomm_short, noncomm_net,
               comm_long, comm_short, comm_net,
               asset_mgr_long, asset_mgr_short, asset_mgr_net,
               lev_money_long, lev_money_short, lev_money_net,
               dealer_long, dealer_short, dealer_net,
               managed_money_long, managed_money_short, managed_money_net,
               prod_merc_long, prod_merc_short, prod_merc_net,
               unit, source, dataset_version
        FROM cftc_cot_reports
        WHERE (:report_type IS NULL OR report_type = :report_type)
          AND (:contract_code IS NULL OR contract_code = :contract_code)
          AND (:asset_class IS NULL OR asset_class = :asset_class)
          AND (:start_date IS NULL OR report_date >= :start_date)
          AND (:end_date IS NULL OR report_date <= :end_date)
        ORDER BY report_date, report_type, contract_code
        LIMIT :limit
    """,
    "free.cftc_cot.latest": """
        WITH ranked AS (
            SELECT report_type, contract_code, contract_name, asset_class,
                   report_date, open_interest,
                   noncomm_long, noncomm_short, noncomm_net,
                   comm_long, comm_short, comm_net,
                   asset_mgr_long, asset_mgr_short, asset_mgr_net,
                   lev_money_long, lev_money_short, lev_money_net,
                   dealer_long, dealer_short, dealer_net,
                   managed_money_long, managed_money_short, managed_money_net,
                   prod_merc_long, prod_merc_short, prod_merc_net,
                   unit, source, dataset_version,
                   ROW_NUMBER() OVER (
                       PARTITION BY report_type, contract_code
                       ORDER BY report_date DESC
                   ) AS rn
            FROM cftc_cot_reports
            WHERE (:report_type IS NULL OR report_type = :report_type)
              AND (:asset_class IS NULL OR asset_class = :asset_class)
        )
        SELECT report_type, contract_code, contract_name, asset_class,
               report_date, open_interest,
               noncomm_long, noncomm_short, noncomm_net,
               comm_long, comm_short, comm_net,
               asset_mgr_long, asset_mgr_short, asset_mgr_net,
               lev_money_long, lev_money_short, lev_money_net,
               dealer_long, dealer_short, dealer_net,
               managed_money_long, managed_money_short, managed_money_net,
               prod_merc_long, prod_merc_short, prod_merc_net,
               unit, source, dataset_version
        FROM ranked
        WHERE rn = 1
        ORDER BY report_type, asset_class, contract_code
    """,
    "free.lse_options_chain.latest": """
        WITH latest_dt AS (
            SELECT underlying, MAX(as_of_date) AS max_dt
            FROM lse_options_chain_backup
            WHERE (:underlying IS NULL OR underlying = :underlying)
            GROUP BY underlying
        )
        SELECT c.as_of_date, c.underlying, c.contract_ticker, c.contract_type,
               c.expiry_date, c.strike, c.dte, c.underlying_price, c.last_price,
               c.iv, c.delta, c.gamma, c.theta, c.vega,
               c.volume_today, c.premium_today, c.greeks_as_of, c.last_trade_at,
               c.source, c.dataset_version
        FROM lse_options_chain_backup c
        INNER JOIN latest_dt l
          ON c.underlying = l.underlying AND c.as_of_date = l.max_dt
        WHERE (:contract_type IS NULL OR c.contract_type = :contract_type)
          AND (:min_dte IS NULL OR c.dte >= :min_dte)
          AND (:max_dte IS NULL OR c.dte <= :max_dte)
        ORDER BY c.underlying, c.expiry_date, c.strike, c.contract_type
        LIMIT :limit
    """,
    "free.lse_options_chain.history": """
        SELECT as_of_date, underlying, contract_ticker, contract_type,
               expiry_date, strike, dte, underlying_price, last_price,
               iv, delta, gamma, theta, vega,
               volume_today, premium_today, greeks_as_of, last_trade_at,
               source, dataset_version
        FROM lse_options_chain_backup
        WHERE (:underlying IS NULL OR underlying = :underlying)
          AND (:contract_type IS NULL OR contract_type = :contract_type)
          AND (:start_date IS NULL OR as_of_date >= :start_date)
          AND (:end_date IS NULL OR as_of_date <= :end_date)
          AND (:min_dte IS NULL OR dte >= :min_dte)
          AND (:max_dte IS NULL OR dte <= :max_dte)
        ORDER BY as_of_date DESC, underlying, expiry_date, strike, contract_type
        LIMIT :limit
    """,
}


class DatasetRepository(Protocol):
    """Storage boundary for registered analytical datasets."""

    def load(self, request: DatasetRequest) -> pd.DataFrame: ...
    def publish_bfix_snapshot(
        self, request: BfixSnapshotPublishRequest
    ) -> DatasetPublishResult: ...


_KOREA_FLOW_DATASETS = frozenset(
    {
        "equity.korea.flows",
        "equity.korea.retail",
        "equity.korea.seibro",
        "bop.korea.current_account",
        "bop.korea.nps_flows",
        "bop.korea.household_foreign_assets",
        "bop.korea.foreign_local_holdings",
        "trade.korea.customs_flash",
    }
)
_KOREA_DUCKDB_TABLES: Mapping[str, tuple[str, ...]] = {
    "equity.korea.flows": ("krx_investor_flows", "krx_flows"),
    "equity.korea.retail": ("kofia_retail_flows",),
    "equity.korea.seibro": ("seibro_outbound_flows",),
    "bop.korea.current_account": ("bok_bop_current_account",),
    "bop.korea.nps_flows": ("nps_overseas_investment",),
    "bop.korea.household_foreign_assets": ("household_overseas_investment",),
    "bop.korea.foreign_local_holdings": ("krx_kospi_foreign_holdings",),
    "trade.korea.customs_flash": ("kcs_customs_trade_flash",),
}
_REQUIRED_FILTER_SPECS: Mapping[str, tuple[str, ...]] = {
    "curves.dates": ("curve_key",),
    "curves.snapshot": ("curve_key", "as_of_date"),
    "curves.history": ("curve_key", "start_date", "end_date"),
    "fx_forwards.dates": ("pair",),
    "fx_forwards.snapshot": ("pair", "as_of_date"),
    "fx_forwards.history": ("pair", "start_date"),
    "fx_forwards.history_all": ("start_date",),
    "risk.limits.by_portfolio": ("portfolio_id",),
    "rates.ois.history": ("ccy", "start_date"),
    "rates.deposits.snapshot": ("ccy", "as_of_date"),
    "rates.swaps.snapshot": ("ccy", "as_of_date"),
    "rates.government_yields.latest": ("tenor",),
    "macro.central_bank_policy.latest": ("central_bank",),
    "macro.central_bank_communications.history": ("start_date", "end_date"),
    "commodities.inventory.history": ("commodity", "source", "start_date"),
    "commodities.supply_demand.year": ("commodity", "year"),
    "positioning.gamma.history": ("currency", "start_date"),
    "macro.event_releases.history": ("event_name", "start_date"),
    "fx.bfix.snapshot": ("target_date",),
    "macro.taylor.inputs.history": ("country_code", "start_date"),
}
_OPTIONAL_FILTER_SPECS: Mapping[str, tuple[str, ...]] = {
    "analytics.fx_carry.history": ("start_date",),
    "fx.vol_surfaces.history": ("tenor", "start_date"),
    "macro.taylor.inputs.latest_all": ("region",),
    "market.daily_prices": ("symbol", "start_date", "end_date"),
    "market.commodity_metrics.history": ("symbol", "start_date", "end_date"),
    "macro.china.property.history": (
        "indicator_code", "category", "tier", "frequency", "start_date", "end_date",
    ),
    "macro.china.property.latest": ("category", "frequency", "tier"),
    "macro.china.fiscal.history": (
        "indicator_code", "govt_level", "account_type", "period_type", "start_date", "end_date",
    ),
    "macro.china.fiscal.latest": ("govt_level", "account_type", "period_type"),
    "macro.china.provincial_fiscal.history": (
        "province_code", "region", "metric_code", "frequency", "start_date", "end_date",
    ),
    "macro.china.provincial_fiscal.latest": ("metric_code", "region", "frequency"),
    "free.fred.history": ("series_id", "category", "frequency", "start_date", "end_date"),
    "free.fred.latest": ("category", "frequency"),
    "free.ken_french.history": ("portfolio_set", "factor_name", "frequency", "start_date", "end_date"),
    "free.ken_french.latest": ("portfolio_set", "frequency"),
    "free.sec_edgar.filings": ("ticker", "form_type", "start_date", "end_date"),
    "free.sec_edgar.facts": ("ticker", "concept", "form_type", "start_date", "end_date"),
    "free.shiller.history": ("start_date", "end_date"),
    "free.us_treasury.history": ("tenor", "start_date", "end_date"),
    "free.kaggle.registry": ("dataset_slug",),
    "free.crypto.history": ("symbol", "exchange", "start_date", "end_date"),
    "free.finra.short_interest": ("symbol", "start_date", "end_date"),
    "free.finra.regsho": ("symbol", "start_date", "end_date"),
    "free.cftc_cot.history": ("report_type", "contract_code", "asset_class", "start_date", "end_date"),
    "free.cftc_cot.latest": ("report_type", "asset_class"),
    "free.lse_options_chain.latest": ("underlying", "contract_type", "min_dte", "max_dte"),
    "free.lse_options_chain.history": ("underlying", "contract_type", "start_date", "end_date", "min_dte", "max_dte"),
}
_LIMIT_SPECS: Mapping[str, tuple[int, int]] = {
    "analytics.fx_signals.recent": (200, 10_000),
    "market.intraday.recent": (10_000, 100_000),
    "bonds.issuance.calendar": (5_000, 10_000),
    "bonds.issuance.volume": (5_000, 10_000),
    "equity.china.connect_flows": (5_000, 10_000),
    "equity.china.credit_impulse": (5_000, 10_000),
    "equity.china.industry": (5_000, 10_000),
    "equity.china.ah_premium": (5_000, 10_000),
    "equity.china.market_temperature": (5_000, 10_000),
    "equity.china.dragon_tiger": (5_000, 10_000),
    "market.daily_prices": (5_000, 10_000),
    "macro.china.property.history": (10_000, 100_000),
    "macro.china.fiscal.history": (10_000, 50_000),
    "macro.china.provincial_fiscal.history": (10_000, 50_000),
    "free.fred.history": (25_000, 200_000),
    "free.ken_french.history": (25_000, 200_000),
    "free.sec_edgar.filings": (5_000, 50_000),
    "free.sec_edgar.facts": (10_000, 100_000),
    "free.shiller.history": (5_000, 50_000),
    "free.us_treasury.history": (25_000, 200_000),
    "free.kaggle.registry": (1_000, 10_000),
    "free.crypto.history": (25_000, 200_000),
    "free.finra.short_interest": (10_000, 100_000),
    "free.finra.regsho": (10_000, 100_000),
    "free.cftc_cot.history": (25_000, 200_000),
    "free.lse_options_chain.latest": (5_000, 50_000),
    "free.lse_options_chain.history": (10_000, 100_000),
}


def _bind_dataset_params(request: DatasetRequest) -> dict[str, object]:
    ds_id = request.dataset_id
    params: dict[str, object] = {}
    for key in _REQUIRED_FILTER_SPECS.get(ds_id, ()):
        params[key] = _required_filter(request, key)
    for key in _OPTIONAL_FILTER_SPECS.get(ds_id, ()):
        params[key] = request.filters.get(key)
    if ds_id == "macro.scores.latest":
        params["country_code"] = _required_filter(request, "country_code")
        params["end_date"] = request.filters.get("end_date")
    elif ds_id == "macro.indicators.history":
        params["country_code"] = _required_filter(request, "country_code")
        params["start_date"] = request.filters.get("start_date") or date(2000, 1, 1)
    elif ds_id == "rates.government_yields.history":
        params["start_date"] = _required_filter(request, "start_date")
        params["ccy"] = request.filters.get("ccy")
    elif ds_id == "market.intraday.recent":
        params["symbol"] = _required_filter(request, "symbol")
    elif ds_id in _KOREA_FLOW_DATASETS:
        params["start_date"] = request.filters.get("start_date")
        params["end_date"] = request.filters.get("end_date")
    if ds_id in _LIMIT_SPECS:
        default_limit, max_limit = _LIMIT_SPECS[ds_id]
        params["limit"] = _bounded_limit(
            request.filters.get("limit", default_limit),
            max_limit=max_limit,
        )
    return params


def _load_korea_duckdb(
    dataset_id: str,
    start_date: object,
    end_date: object,
) -> pd.DataFrame:
    import pandas as pd

    try:
        from src.data.korea_flows.bop import init_bop_tables

        init_bop_tables()
    except Exception:
        pass
    try:
        from src.data.korea_flows.cache import KOREA_FLOWS_DB, _get_conn

        if not KOREA_FLOWS_DB.exists():
            return pd.DataFrame()
        conn = _get_conn(read_only=True)
        try:
            tables = {t[0] for t in conn.execute("SHOW TABLES").fetchall()}
            target = next(
                (t for t in _KOREA_DUCKDB_TABLES.get(dataset_id, ()) if t in tables),
                None,
            )
            if not target:
                return pd.DataFrame()
            df = conn.execute(f"SELECT * FROM {target}").fetchdf()
            date_col = next(
                (c for c in ("date", "trade_date", "report_date") if c in df.columns),
                None,
            )
            if date_col:
                df["trade_date"] = pd.to_datetime(df[date_col])
                if start_date:
                    df = df[df["trade_date"] >= pd.to_datetime(start_date)]
                if end_date:
                    df = df[df["trade_date"] <= pd.to_datetime(end_date)]
            return df
        finally:
            conn.close()
    except Exception:
        return pd.DataFrame()


class SQLDatasetRepository:
    """Read allow-listed analytical datasets through a supplied SQL engine."""

    def __init__(
        self,
        engine: Engine,
        *,
        snapshot_store: object | None = None,
        contract_registry: DatasetRegistry | None = None,
    ) -> None:
        self._engine = engine
        self._snapshot_store = snapshot_store
        self._contract_registry = contract_registry

    def _execute_dataset_query(
        self,
        request: DatasetRequest,
        *,
        cutoff_utc: datetime | None = None,
    ) -> pd.DataFrame:
        import pandas as pd

        statement = _DATASET_QUERIES[request.dataset_id]
        params = _bind_dataset_params(request)
        if cutoff_utc is not None:
            statement, params = prepare_backtest_sql_override(
                request.dataset_id, statement, params, cutoff_utc
            )
        if request.dataset_id in _KOREA_FLOW_DATASETS:
            df = pd.DataFrame()
            try:
                df = pd.read_sql(text(statement), self._engine, params=params)
            except Exception:
                pass
            if df.empty:
                df = _load_korea_duckdb(
                    request.dataset_id,
                    params.get("start_date"),
                    params.get("end_date"),
                )
            return df
        return pd.read_sql(text(statement), self._engine, params=params)

    def load(self, request: DatasetRequest) -> pd.DataFrame:
        if request.dataset_id in CANONICAL_DATASET_IDS:
            return load_canonical_dataset(
                request.dataset_id,
                filters=request.filters,
                engine=self._engine,
                registry=self._contract_registry,
            )
        if request.dataset_id not in _DATASET_QUERIES:
            raise LookupError(f"dataset is not registered: {request.dataset_id}")
        if request.policy != AccessPolicy.BACKTEST:
            return self._execute_dataset_query(request)
        cutoff_utc = resolve_backtest_cutoff(request, self._engine, self._snapshot_store)
        pit_df = try_load_fred_pit(self._engine, request, cutoff_utc)
        if pit_df is not None:
            return pit_df
        registry = self._contract_registry or default_contract_registry()
        ensure_backtest_allowed(request.dataset_id, self._engine, registry)
        df = self._execute_dataset_query(request, cutoff_utc=cutoff_utc)
        return apply_backtest_gate(
            df,
            request=request,
            cutoff_utc=cutoff_utc,
            engine=self._engine,
            registry=registry,
        )

    def publish_bfix_snapshot(
        self,
        request: BfixSnapshotPublishRequest,
    ) -> DatasetPublishResult:
        published_at = datetime.now(timezone.utc)
        rows = [
            {
                "target_date": request.target_date,
                "currency": record.currency,
                "f043_base_price": record.f043_base_price,
                "f193_curr_price": record.f193_curr_price,
                "is_ndf_fallback": record.is_ndf_fallback,
            }
            for record in request.records
        ]
        with self._engine.begin() as connection:
            connection.execute(
                text("DELETE FROM bfix_prices WHERE bfix_date = :target_date"),
                {"target_date": request.target_date},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO bfix_prices
                        (bfix_date, currency, f043_base_price, f193_curr_price,
                         is_ndf_fallback)
                    VALUES
                        (:target_date, :currency, :f043_base_price,
                         :f193_curr_price, :is_ndf_fallback)
                    """
                ),
                rows,
            )
        return DatasetPublishResult(
            dataset_id="fx.bfix.snapshot",
            natural_key={"target_date": request.target_date.isoformat()},
            published_at=published_at,
            records_updated=len(rows),
        )


def _resolve_service_request(
    request: DatasetRequest | str,
    filters: Mapping[str, object] | None,
) -> DatasetRequest:
    if isinstance(request, str):
        resolved = DatasetRequest(dataset_id=request, filters=filters or {})
    elif filters is not None:
        raise TypeError("filters may only be supplied with a dataset identifier")
    elif not isinstance(request, DatasetRequest):
        raise TypeError("request must be a DatasetRequest or dataset identifier")
    else:
        resolved = request
    ctx = get_current_context()
    if ctx is None:
        return resolved
    eff_policy = (
        AccessPolicy.BACKTEST
        if ctx.policy is AccessPolicy.BACKTEST
        else resolved.policy
    )
    eff_cutoff = (
        resolved.knowledge_cutoff
        if resolved.knowledge_cutoff is not None
        else ctx.knowledge_cutoff
    )
    eff_snap = (
        resolved.snapshot_id
        if resolved.snapshot_id is not None
        else ctx.requested_snapshots.get(resolved.dataset_id)
    )
    if (
        eff_policy == resolved.policy
        and eff_cutoff == resolved.knowledge_cutoff
        and eff_snap == resolved.snapshot_id
    ):
        return resolved
    return replace(
        resolved,
        policy=eff_policy,
        knowledge_cutoff=eff_cutoff,
        snapshot_id=eff_snap,
    )


class DatasetService:
    """Return stored datasets with explicit availability and warning metadata."""

    def __init__(self, repository: DatasetRepository) -> None:
        self._repository = repository

    def load(
        self,
        request: DatasetRequest | str,
        *,
        filters: Mapping[str, object] | None = None,
    ) -> DataResult[pd.DataFrame]:
        resolved = _resolve_service_request(request, filters)
        return _read_result(
            dataset_id=resolved.dataset_id,
            read=lambda: self._repository.load(resolved),
        )

    def publish_bfix_snapshot(
        self,
        request: BfixSnapshotPublishRequest,
    ) -> DatasetPublishResult:
        return self._repository.publish_bfix_snapshot(request)


def _bounded_limit(value: object, *, max_limit: int = 10_000) -> int:
    try:
        numeric = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("limit must be an integer") from exc
    if not 1 <= numeric <= max_limit:
        raise ValueError(f"limit must be between 1 and {max_limit:,}")
    return numeric


def _required_filter(request: DatasetRequest, name: str) -> object:
    try:
        return request.filters[name]
    except KeyError as exc:
        raise ValueError(
            f"{name!r} is required for dataset {request.dataset_id!r}"
        ) from exc


_AS_OF_DATE_COLUMNS = (
    "trade_date",
    "filing_date",
    "settlement_date",
    "report_date",
    "period_end",
    "date",
    "as_of_date",
    "val_date",
)


def _extract_as_of_and_freshness(
    frame: pd.DataFrame,
    retrieved_at: datetime,
) -> tuple[datetime, float | None]:
    date_col = next((col for col in _AS_OF_DATE_COLUMNS if col in frame.columns), None)
    if not date_col:
        return retrieved_at, None
    try:
        import pandas as _pd

        max_dt = _pd.to_datetime(frame[date_col], errors="coerce").dropna().max()
        if _pd.notna(max_dt):
            as_of = max_dt.to_pydatetime()
            if as_of.tzinfo is None:
                as_of = as_of.replace(tzinfo=timezone.utc)
            return as_of, max(0.0, (retrieved_at - as_of).total_seconds())
    except Exception:
        pass
    return retrieved_at, None


def _extract_status_and_warnings(
    frame: pd.DataFrame,
) -> tuple[DataStatus, tuple[DataWarning, ...]]:
    attrs = getattr(frame, "attrs", {}) or {}
    raw_status = attrs.get("data_status")
    status = DataStatus.DEGRADED if raw_status == DataStatus.DEGRADED.value else DataStatus.VALID
    warn_code = attrs.get("pit_warning_code")
    if warn_code:
        warning = DataWarning(
            code=str(warn_code),
            message=str(
                attrs.get("pit_warning_message")
                or f"Dataset loaded under degraded PIT grading ({warn_code})."
            ),
            severity="warning",
            details=dict(attrs.get("pit_warning_details") or {}),
        )
        return status, (warning,)
    return status, ()


def _read_result(
    *,
    dataset_id: str,
    read: Callable[[], pd.DataFrame],
) -> DataResult[pd.DataFrame]:
    retrieved_at = datetime.now(timezone.utc)
    try:
        frame = read()
    except Exception as exc:
        extra = tuple(exc.warnings) if isinstance(exc, DataAccessError) else ()
        return _unavailable(dataset_id, retrieved_at, type(exc).__name__, extra_warnings=extra)
    if frame is None or frame.empty:
        return _unavailable(dataset_id, retrieved_at, "empty_result")
    as_of, freshness_seconds = _extract_as_of_and_freshness(frame, retrieved_at)
    from .freshness import evaluate_freshness

    sla_status = evaluate_freshness(dataset_id, as_of).sla_status
    status, warnings = _extract_status_and_warnings(frame)
    resolved_source = _resolve_result_source(frame)
    return DataResult(
        data=frame,
        status=status,
        source=resolved_source,
        as_of=as_of,
        retrieved_at=retrieved_at,
        ingested_at=retrieved_at,
        sla_status=sla_status,
        freshness_seconds=freshness_seconds,
        coverage=1.0,
        warnings=warnings,
        dataset_id=dataset_id,
    )


def _resolve_result_source(frame: pd.DataFrame) -> str:
    """Resolve the winning source name for DataResult.source without leaking storage details."""
    attrs = getattr(frame, "attrs", {}) or {}
    explicit = str(attrs.get("dao_source") or "").strip()
    if explicit:
        return explicit
    if "source" in frame.columns:
        try:
            vals = [
                str(v).strip()
                for v in frame["source"].dropna().unique().tolist()
                if str(v).strip()
            ]
            if len(vals) == 1:
                return vals[0]
            if len(vals) > 1:
                ordered = sorted(vals)
                if len(ordered) <= 3:
                    return ",".join(ordered)
                return f"{ordered[0]},{ordered[1]}+{len(ordered) - 2}"
        except Exception:
            pass
    return "canonical"


def _unavailable(
    dataset_id: str,
    retrieved_at: datetime,
    reason: str,
    sla_status: str = "UNKNOWN",
    *,
    extra_warnings: tuple[DataWarning, ...] = (),
) -> DataResult[pd.DataFrame]:
    base_warning = DataWarning(
        code="DATASET_UNAVAILABLE",
        message=f"Required dataset {dataset_id!r} is unavailable.",
        severity="critical",
        details={"dataset_id": dataset_id, "reason": reason},
    )
    warnings = extra_warnings if extra_warnings else (base_warning,)
    return DataResult(
        data=None,
        status=DataStatus.UNAVAILABLE,
        source="canonical",
        retrieved_at=retrieved_at,
        dataset_id=dataset_id,
        sla_status=sla_status,
        missing=(dataset_id,),
        warnings=warnings,
    )


__all__ = ["DatasetRepository", "DatasetService", "SQLDatasetRepository"]
