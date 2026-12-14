"""Typed access to stored analytical and derived datasets."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Callable, Mapping, Protocol

from sqlalchemy import text

from .requests import BfixSnapshotPublishRequest, DatasetRequest
from .types import DataResult, DataStatus, DataWarning, DatasetPublishResult

if TYPE_CHECKING:
    import pandas as pd
    from sqlalchemy.engine import Engine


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
}


class DatasetRepository(Protocol):
    """Storage boundary for registered analytical datasets."""

    def load(self, request: DatasetRequest) -> pd.DataFrame: ...
    def publish_bfix_snapshot(
        self, request: BfixSnapshotPublishRequest
    ) -> DatasetPublishResult: ...


class SQLDatasetRepository:
    """Read allow-listed analytical datasets through a supplied SQL engine."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def load(self, request: DatasetRequest) -> pd.DataFrame:
        import pandas as pd

        try:
            statement = _DATASET_QUERIES[request.dataset_id]
        except KeyError as exc:
            raise LookupError(f"dataset is not registered: {request.dataset_id}") from exc
        params: dict[str, object] = {}
        if request.dataset_id == "analytics.fx_signals.recent":
            params["limit"] = _bounded_limit(request.filters.get("limit", 200))
        elif request.dataset_id == "analytics.fx_carry.history":
            params["start_date"] = request.filters.get("start_date")
        elif request.dataset_id in {"curves.dates", "curves.snapshot", "curves.history"}:
            params["curve_key"] = _required_filter(request, "curve_key")
            if request.dataset_id == "curves.snapshot":
                params["as_of_date"] = _required_filter(request, "as_of_date")
            elif request.dataset_id == "curves.history":
                params["start_date"] = _required_filter(request, "start_date")
                params["end_date"] = _required_filter(request, "end_date")
        elif request.dataset_id == "macro.scores.latest":
            params["country_code"] = _required_filter(request, "country_code")
            params["end_date"] = request.filters.get("end_date")
        elif request.dataset_id in {
            "fx_forwards.dates",
            "fx_forwards.snapshot",
            "fx_forwards.history",
        }:
            params["pair"] = _required_filter(request, "pair")
            if request.dataset_id == "fx_forwards.snapshot":
                params["as_of_date"] = _required_filter(request, "as_of_date")
            elif request.dataset_id == "fx_forwards.history":
                params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id == "fx.vol_surfaces.history":
            params["tenor"] = request.filters.get("tenor")
            params["start_date"] = request.filters.get("start_date")
        elif request.dataset_id == "fx_forwards.history_all":
            params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id == "risk.limits.by_portfolio":
            params["portfolio_id"] = _required_filter(request, "portfolio_id")
        elif request.dataset_id == "macro.indicators.history":
            params["country_code"] = _required_filter(request, "country_code")
            params["start_date"] = request.filters.get("start_date") or date(2000, 1, 1)
        elif request.dataset_id == "rates.ois.history":
            params["ccy"] = _required_filter(request, "ccy")
            params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id in {
            "rates.deposits.snapshot",
            "rates.swaps.snapshot",
        }:
            params["ccy"] = _required_filter(request, "ccy")
            params["as_of_date"] = _required_filter(request, "as_of_date")
        elif request.dataset_id == "rates.government_yields.history":
            params["start_date"] = _required_filter(request, "start_date")
            params["ccy"] = request.filters.get("ccy")
        elif request.dataset_id == "rates.government_yields.latest":
            params["tenor"] = _required_filter(request, "tenor")
        elif request.dataset_id == "macro.central_bank_policy.latest":
            params["central_bank"] = _required_filter(request, "central_bank")
        elif request.dataset_id == "macro.central_bank_communications.history":
            params["start_date"] = _required_filter(request, "start_date")
            params["end_date"] = _required_filter(request, "end_date")
        elif request.dataset_id == "commodities.inventory.history":
            params["commodity"] = _required_filter(request, "commodity")
            params["source"] = _required_filter(request, "source")
            params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id == "commodities.supply_demand.year":
            params["commodity"] = _required_filter(request, "commodity")
            params["year"] = _required_filter(request, "year")
        elif request.dataset_id == "positioning.gamma.history":
            params["currency"] = _required_filter(request, "currency")
            params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id == "macro.event_releases.history":
            params["event_name"] = _required_filter(request, "event_name")
            params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id == "fx.bfix.snapshot":
            params["target_date"] = _required_filter(request, "target_date")
        elif request.dataset_id == "macro.taylor.inputs.latest_all":
            params["region"] = request.filters.get("region")
        elif request.dataset_id == "macro.taylor.inputs.history":
            params["country_code"] = _required_filter(request, "country_code")
            params["start_date"] = _required_filter(request, "start_date")
        elif request.dataset_id == "market.intraday.recent":
            params["symbol"] = _required_filter(request, "symbol")
            params["limit"] = _bounded_limit(
                request.filters.get("limit", 10_000),
                max_limit=100_000,
            )
        elif request.dataset_id in {
            "bonds.issuance.calendar",
            "bonds.issuance.volume",
            "equity.china.connect_flows",
            "equity.china.credit_impulse",
            "equity.china.industry",
            "equity.china.ah_premium",
            "equity.china.market_temperature",
            "equity.china.dragon_tiger",
        }:
            if request.dataset_id == "market.intraday.recent":
                params["symbol"] = _required_filter(request, "symbol")
            params["limit"] = _bounded_limit(request.filters.get("limit", 5_000))
        elif request.dataset_id == "market.daily_prices":
            params["symbol"] = request.filters.get("symbol")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 5_000))
        elif request.dataset_id == "macro.china.property.history":
            params["indicator_code"] = request.filters.get("indicator_code")
            params["category"] = request.filters.get("category")
            params["tier"] = request.filters.get("tier")
            params["frequency"] = request.filters.get("frequency")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 10_000), max_limit=100_000)
        elif request.dataset_id == "macro.china.property.latest":
            params["category"] = request.filters.get("category")
            params["frequency"] = request.filters.get("frequency")
            params["tier"] = request.filters.get("tier")
        elif request.dataset_id == "macro.china.fiscal.history":
            params["indicator_code"] = request.filters.get("indicator_code")
            params["govt_level"] = request.filters.get("govt_level")
            params["account_type"] = request.filters.get("account_type")
            params["period_type"] = request.filters.get("period_type")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 10_000), max_limit=50_000)
        elif request.dataset_id == "macro.china.fiscal.latest":
            params["govt_level"] = request.filters.get("govt_level")
            params["account_type"] = request.filters.get("account_type")
            params["period_type"] = request.filters.get("period_type")
        elif request.dataset_id == "macro.china.provincial_fiscal.history":
            params["province_code"] = request.filters.get("province_code")
            params["region"] = request.filters.get("region")
            params["metric_code"] = request.filters.get("metric_code")
            params["frequency"] = request.filters.get("frequency")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 10_000), max_limit=50_000)
        elif request.dataset_id == "macro.china.provincial_fiscal.latest":
            params["metric_code"] = request.filters.get("metric_code")
            params["region"] = request.filters.get("region")
            params["frequency"] = request.filters.get("frequency")
        elif request.dataset_id == "free.fred.history":
            params["series_id"] = request.filters.get("series_id")
            params["category"] = request.filters.get("category")
            params["frequency"] = request.filters.get("frequency")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 25_000), max_limit=200_000)
        elif request.dataset_id == "free.fred.latest":
            params["category"] = request.filters.get("category")
            params["frequency"] = request.filters.get("frequency")
        elif request.dataset_id == "free.ken_french.history":
            params["portfolio_set"] = request.filters.get("portfolio_set")
            params["factor_name"] = request.filters.get("factor_name")
            params["frequency"] = request.filters.get("frequency")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 25_000), max_limit=200_000)
        elif request.dataset_id == "free.ken_french.latest":
            params["portfolio_set"] = request.filters.get("portfolio_set")
            params["frequency"] = request.filters.get("frequency")
        elif request.dataset_id == "free.sec_edgar.filings":
            params["ticker"] = request.filters.get("ticker")
            params["form_type"] = request.filters.get("form_type")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 5_000), max_limit=50_000)
        elif request.dataset_id == "free.sec_edgar.facts":
            params["ticker"] = request.filters.get("ticker")
            params["concept"] = request.filters.get("concept")
            params["form_type"] = request.filters.get("form_type")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 10_000), max_limit=100_000)
        elif request.dataset_id == "free.shiller.history":
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 5_000), max_limit=50_000)
        elif request.dataset_id == "free.us_treasury.history":
            params["tenor"] = request.filters.get("tenor")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 25_000), max_limit=200_000)
        elif request.dataset_id == "free.kaggle.registry":
            params["dataset_slug"] = request.filters.get("dataset_slug")
            params["limit"] = _bounded_limit(request.filters.get("limit", 1_000), max_limit=10_000)
        elif request.dataset_id == "free.crypto.history":
            params["symbol"] = request.filters.get("symbol")
            params["exchange"] = request.filters.get("exchange")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 25_000), max_limit=200_000)
        elif request.dataset_id in {"free.finra.short_interest", "free.finra.regsho"}:
            params["symbol"] = request.filters.get("symbol")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 10_000), max_limit=100_000)
        elif request.dataset_id == "free.cftc_cot.history":
            params["report_type"] = request.filters.get("report_type")
            params["contract_code"] = request.filters.get("contract_code")
            params["asset_class"] = request.filters.get("asset_class")
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            params["limit"] = _bounded_limit(request.filters.get("limit", 25_000), max_limit=200_000)
        elif request.dataset_id == "free.cftc_cot.latest":
            params["report_type"] = request.filters.get("report_type")
            params["asset_class"] = request.filters.get("asset_class")
        elif request.dataset_id in (
            "equity.korea.flows", "equity.korea.retail", "equity.korea.seibro",
            "bop.korea.current_account", "bop.korea.nps_flows",
            "bop.korea.household_foreign_assets", "bop.korea.foreign_local_holdings",
            "trade.korea.customs_flash"
        ):
            params["start_date"] = request.filters.get("start_date")
            params["end_date"] = request.filters.get("end_date")
            df = pd.DataFrame()
            try:
                df = pd.read_sql(text(statement), self._engine, params=params)
            except Exception:
                pass
            if df.empty:
                try:
                    from src.data.korea_flows.bop import init_bop_tables
                    init_bop_tables()
                except Exception:
                    pass
                try:
                    from src.data.korea_flows.cache import _get_conn, KOREA_FLOWS_DB
                    if KOREA_FLOWS_DB.exists():
                        conn = _get_conn(read_only=True)
                        try:
                            tables = [t[0] for t in conn.execute("SHOW TABLES").fetchall()]
                            if request.dataset_id == "equity.korea.flows":
                                target = "krx_investor_flows" if "krx_investor_flows" in tables else ("krx_flows" if "krx_flows" in tables else None)
                            elif request.dataset_id == "equity.korea.retail":
                                target = "kofia_retail_flows" if "kofia_retail_flows" in tables else None
                            elif request.dataset_id == "equity.korea.seibro":
                                target = "seibro_outbound_flows" if "seibro_outbound_flows" in tables else None
                            elif request.dataset_id == "bop.korea.current_account":
                                target = "bok_bop_current_account" if "bok_bop_current_account" in tables else None
                            elif request.dataset_id == "bop.korea.nps_flows":
                                target = "nps_overseas_investment" if "nps_overseas_investment" in tables else None
                            elif request.dataset_id == "bop.korea.household_foreign_assets":
                                target = "household_overseas_investment" if "household_overseas_investment" in tables else None
                            elif request.dataset_id == "bop.korea.foreign_local_holdings":
                                target = "krx_kospi_foreign_holdings" if "krx_kospi_foreign_holdings" in tables else None
                            elif request.dataset_id == "trade.korea.customs_flash":
                                target = "kcs_customs_trade_flash" if "kcs_customs_trade_flash" in tables else None
                            else:
                                target = None

                            if target:
                                df = conn.execute(f"SELECT * FROM {target}").fetchdf()
                                date_col = next((c for c in ("date", "trade_date", "report_date") if c in df.columns), None)
                                if date_col:
                                    df["trade_date"] = pd.to_datetime(df[date_col])
                                    if params["start_date"]:
                                        df = df[df["trade_date"] >= pd.to_datetime(params["start_date"])]
                                    if params["end_date"]:
                                        df = df[df["trade_date"] <= pd.to_datetime(params["end_date"])]
                        finally:
                            conn.close()
                except Exception:
                    pass
            return df
        # market.daily_prices.probe has no bind parameters
        return pd.read_sql(text(statement), self._engine, params=params)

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
        if isinstance(request, str):
            request = DatasetRequest(dataset_id=request, filters=filters or {})
        elif filters is not None:
            raise TypeError("filters may only be supplied with a dataset identifier")
        if not isinstance(request, DatasetRequest):
            raise TypeError("request must be a DatasetRequest or dataset identifier")

        return _read_result(
            dataset_id=request.dataset_id,
            read=lambda: self._repository.load(request),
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


def _read_result(
    *,
    dataset_id: str,
    read: Callable[[], pd.DataFrame],
) -> DataResult[pd.DataFrame]:
    retrieved_at = datetime.now(timezone.utc)
    try:
        frame = read()
    except Exception as exc:
        return _unavailable(dataset_id, retrieved_at, type(exc).__name__)
    if frame is None or frame.empty:
        return _unavailable(dataset_id, retrieved_at, "empty_result")
    # Compute financial as_of and freshness_seconds if time-series data contains date/trade_date
    as_of = retrieved_at
    freshness_seconds = None
    date_col = next(
        (
            col
            for col in (
                "trade_date",
                "filing_date",
                "settlement_date",
                "report_date",
                "period_end",
                "date",
                "as_of_date",
                "val_date",
            )
            if col in frame.columns
        ),
        None,
    )
    if date_col:
        try:
            import pandas as _pd
            max_dt = _pd.to_datetime(frame[date_col], errors="coerce").dropna().max()
            if _pd.notna(max_dt):
                as_of = max_dt.to_pydatetime()
                if as_of.tzinfo is None:
                    as_of = as_of.replace(tzinfo=timezone.utc)
                freshness_seconds = max(0.0, (retrieved_at - as_of).total_seconds())
        except Exception:
            pass

    from .freshness import evaluate_freshness

    eval_res = evaluate_freshness(dataset_id, as_of)
    sla_status = eval_res.sla_status
    ingested_at = retrieved_at

    return DataResult(
        data=frame,
        status=DataStatus.VALID,
        source="canonical",
        as_of=as_of,
        retrieved_at=retrieved_at,
        ingested_at=ingested_at,
        sla_status=sla_status,
        freshness_seconds=freshness_seconds,
        coverage=1.0,
        dataset_id=dataset_id,
    )


def _unavailable(
    dataset_id: str,
    retrieved_at: datetime,
    reason: str,
    sla_status: str = "UNKNOWN",
) -> DataResult[pd.DataFrame]:
    return DataResult(
        data=None,
        status=DataStatus.UNAVAILABLE,
        source="canonical",
        retrieved_at=retrieved_at,
        dataset_id=dataset_id,
        sla_status=sla_status,
        missing=(dataset_id,),
        warnings=(
            DataWarning(
                code="DATASET_UNAVAILABLE",
                message=f"Required dataset {dataset_id!r} is unavailable.",
                severity="critical",
                details={"dataset_id": dataset_id, "reason": reason},
            ),
        ),
    )


__all__ = ["DatasetRepository", "DatasetService", "SQLDatasetRepository"]
