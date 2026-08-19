import os
import shutil

RENAME_MAP = {
    # Root unnamed/cryptic files
    r"V:\nicetohave\17e6d397-d7c6-4259-bd5c-0cc99a8db79d.JPG": r"V:\nicetohave\seasonality_scanner_active_signals_ui.jpg",
    r"V:\nicetohave\2024-05-13_10-20-27.jpg": r"V:\nicetohave\skfolio_portfolio_optimization_reference.jpg",
    r"V:\nicetohave\bcbdc10a-34d3-49eb-8287-85db2f34525a.JPG": r"V:\nicetohave\rates_4y1y_vs_1y_relative_value_cointegration.jpg",
    r"V:\nicetohave\erm_bonus_watermark.JPG": r"V:\nicetohave\capula_offer_high_watermark_terms.jpg",
    r"V:\nicetohave\Esong.jpg": r"V:\nicetohave\pca_dashboard_cnh6x12_relative_value.jpg",
    r"V:\nicetohave\Esong2.jpg": r"V:\nicetohave\rates_1y1y_vs_1y_relative_value.jpg",
    r"V:\nicetohave\Esong5.jpg": r"V:\nicetohave\rates_4y1y_vs_1y_relative_value_analysis.jpg",
    r"V:\nicetohave\H3_AP202205241567582047_1.pdf": r"V:\nicetohave\china_excess_reserve_rate_tracking_minsheng.pdf",
    r"V:\nicetohave\IMG_2592.JPG": r"V:\nicetohave\db_fx_short_usd_optionality_skew_percentiles.jpg",
    r"V:\nicetohave\IMG_2593.JPG": r"V:\nicetohave\db_fx_usdinr_skew_dislocation_carry_trade.jpg",
    r"V:\nicetohave\IMG_2594.JPG": r"V:\nicetohave\db_fx_usdsgd_downside_vol_dislocation_risk_premium.jpg",
    r"V:\nicetohave\IMG_2595.JPG": r"V:\nicetohave\db_fx_long_vol_fva_vol_swap_structuring.jpg",
    r"V:\nicetohave\IMG_2596.JPG": r"V:\nicetohave\db_fx_long_vol_fva_vol_swap_structuring_dup.jpg",
    r"V:\nicetohave\IMG_2597.JPG": r"V:\nicetohave\db_fx_vol_term_structure_slope_scatter_pairs.jpg",
    r"V:\nicetohave\IMG_2598.JPG": r"V:\nicetohave\db_fx_fva_analysis_vol_rolldown_grids.jpg",
    r"V:\nicetohave\IMG_5257.jpeg": r"V:\nicetohave\irs_rates_1w_signal_change_cross_asset_momentum_carry_scorecard.jpeg",
    r"V:\nicetohave\IMG_5258.jpeg": r"V:\nicetohave\irs_rates_1m_signal_change_cross_asset_momentum_carry_scorecard.jpeg",
    r"V:\nicetohave\IMG_5259.jpeg": r"V:\nicetohave\fx_signals_multivariate_factor_scorecard_df_agg_fx.jpeg",
    r"V:\nicetohave\IMG_5260.jpeg": r"V:\nicetohave\fx_1w_signal_change_momentum_value_carry_scorecard.jpeg",
    r"V:\nicetohave\IMG_5319.jpeg": r"V:\nicetohave\jpm_cpi_event_study_rates_breakeven_spx_scenario_matrix.jpeg",
    r"V:\nicetohave\IMG_5325.png": r"V:\nicetohave\india_ndois_mibor_fixing_vs_repo_rate_pricing_model.png",
    r"V:\nicetohave\IMG_5326.heic": r"V:\nicetohave\barclays_japan_rates_research_sales_business_cards.heic",
    r"V:\nicetohave\IMG_5327.heic": r"V:\nicetohave\ms_qds_metli_inbox_momentum_crowding_reports.heic",
    r"V:\nicetohave\IMG_5352.jpeg": r"V:\nicetohave\bnpp_us_election_tracker_fx_vol_binary_risk_event.jpeg",
    r"V:\nicetohave\IMG_5353.jpeg": r"V:\nicetohave\bnpp_fx_vol_bimodal_election_pricing_model.jpeg",
    r"V:\nicetohave\PHOTO-2025-06-25-16-59-47.jpg": r"V:\nicetohave\pca_dashboard_cnh6x12_relative_value_full.jpg",
    r"V:\nicetohave\PHOTO-2025-11-11-15-44-04.jpg": r"V:\nicetohave\rates_relative_value_1y1y_vs_krw_7d_repo.jpg",
    r"V:\nicetohave\PHOTO-2025-11-11-16-13-43.jpg": r"V:\nicetohave\rates_relative_value_1y1y_vs_1y_hedge_stability.jpg",
    r"V:\nicetohave\PHOTO-2025-11-22-14-14-37.jpg": r"V:\nicetohave\seasonality_scanner_active_signals_ui_full.jpg",
    r"V:\nicetohave\PHOTO-2025-11-22-14-28-39.jpg": r"V:\nicetohave\rates_relative_value_4y1y_vs_1y_full_dashboard.jpg",
    r"V:\nicetohave\image.png": r"V:\nicetohave\etf_daily_flows_gold_vs_bitcoin.png",
    r"V:\nicetohave\image (4).png": r"V:\nicetohave\best_usd_carry_screen_table.png",
    r"V:\nicetohave\image (5).png": r"V:\nicetohave\eurusd_3m_implied_vol_seasonality_gs.png",
    r"V:\nicetohave\stats.jpg": r"V:\nicetohave\ml_algorithms_classification_clustering_reference.jpg",
    r"V:\nicetohave\busincess cycle.png": r"V:\nicetohave\business_cycle_4_quadrant_macro_regimes.png",
    r"V:\nicetohave\jessin_qin.pptx": r"V:\nicetohave\jessie_qin_macro_rates_regression_presentation.pptx",

    # Capu directory
    r"V:\nicetohave\Capu\IMG_2617.JPG": r"V:\nicetohave\Capu\capula_msf_copilot_trade_recommendations_ui.jpg",
    r"V:\nicetohave\Capu\IMG_2618.JPG": r"V:\nicetohave\Capu\capula_msf_macro_regime_detection_transition_model.jpg",
    r"V:\nicetohave\Capu\IMG_2619.JPG": r"V:\nicetohave\Capu\capula_msf_macro_regime_drivers_and_portfolio_exposure.jpg",
    r"V:\nicetohave\Capu\IMG_2620.JPG": r"V:\nicetohave\Capu\capula_msf_macro_event_probability_forecasting.jpg",
    r"V:\nicetohave\Capu\IMG_2621.JPG": r"V:\nicetohave\Capu\capula_msf_portfolio_scenario_impact_and_factor_exposures.jpg",
    r"V:\nicetohave\Capu\IMG_2622.JPG": r"V:\nicetohave\Capu\capula_msf_scenario_builder_macro_shocks.jpg",

    # jessie_analysis directory
    r"V:\nicetohave\jessie_analysis\1.JPG": r"V:\nicetohave\jessie_analysis\jessie_cb_monitors_taylor_rule_lead_lag_framework.jpg",
    r"V:\nicetohave\jessie_analysis\3.JPG": r"V:\nicetohave\jessie_analysis\jessie_rates_vs_rgdp_growth_lead_lag_regressions.jpg",
    r"V:\nicetohave\jessie_analysis\4.JPG": r"V:\nicetohave\jessie_analysis\jessie_rates_vs_cpi_inflation_lead_lag_regressions.jpg",
    r"V:\nicetohave\jessie_analysis\5.JPG": r"V:\nicetohave\jessie_analysis\jessie_rates_vs_m1_money_supply_lead_lag_regressions.jpg",
    r"V:\nicetohave\jessie_analysis\6.JPG": r"V:\nicetohave\jessie_analysis\jessie_rates_vs_17_econ_factors_full_lead_lag_table.jpg",
    r"V:\nicetohave\jessie_analysis\擷取.JPG": r"V:\nicetohave\jessie_analysis\jessie_rates_0y4y_vs_econ_factors_spec.jpg",
}

def main():
    success_count = 0
    skip_count = 0
    error_count = 0

    print("Starting renaming in V:\\nicetohave ...\n")
    for src, dst in RENAME_MAP.items():
        if not os.path.exists(src):
            if os.path.exists(dst):
                print(f"[ALREADY RENAMED] {os.path.basename(dst)}")
                skip_count += 1
            else:
                print(f"[MISSING SOURCE] {src}")
                error_count += 1
            continue
        try:
            os.rename(src, dst)
            print(f"[SUCCESS] {os.path.basename(src)} -> {os.path.basename(dst)}")
            success_count += 1
        except Exception as e:
            print(f"[ERROR] Failed to rename {src} -> {dst}: {e}")
            error_count += 1

    print(f"\nCompleted: {success_count} renamed, {skip_count} already renamed, {error_count} errors.")

if __name__ == "__main__":
    main()
