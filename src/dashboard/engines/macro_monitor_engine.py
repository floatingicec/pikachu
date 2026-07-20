import pandas as pd
import datetime as _dt
import src.core.api_bloomberg as bw
from src.risk.market_driver_engine import MarketDriverEngine

class MacroMonitorEngine:
    CYCLE_COUNTRY_CONTEXT = {
        "US": {
            "label": "United States",
            "policy_label": "Fed funds futures",
            "proxy_prefix": "US/global",
        },
        "CN": {
            "label": "China",
            "policy_label": "China proxy policy",
            "proxy_prefix": "China proxy",
        },
        "EZ": {
            "label": "Eurozone",
            "policy_label": "Eurozone proxy policy",
            "proxy_prefix": "Eurozone proxy",
        },
        "JP": {
            "label": "Japan",
            "policy_label": "Japan proxy policy",
            "proxy_prefix": "Japan proxy",
        },
        "UK": {
            "label": "United Kingdom",
            "policy_label": "UK proxy policy",
            "proxy_prefix": "UK proxy",
        },
        "HK": {
            "label": "Hong Kong",
            "policy_label": "Hong Kong proxy policy",
            "proxy_prefix": "Hong Kong proxy",
        },
        "GLOBAL": {
            "label": "Global",
            "policy_label": "Global proxy policy",
            "proxy_prefix": "Global proxy",
        },
    }
    CYCLE_SUMMARY_COLUMNS = [
        "Country",
        "Cycle",
        "Score",
        "Phase",
        "Direction",
        "Key Evidence",
        "Market Bias",
        "Confidence",
    ]

    @staticmethod
    def get_cycle_country_options() -> list[dict[str, str]]:
        return [
            {"label": "United States", "value": "US"},
            {"label": "China", "value": "CN"},
            {"label": "Eurozone", "value": "EZ"},
            {"label": "Japan", "value": "JP"},
            {"label": "United Kingdom", "value": "UK"},
            {"label": "Hong Kong", "value": "HK"},
            {"label": "Global", "value": "GLOBAL"},
        ]

    @staticmethod
    def _country_context(country_code: str | None) -> dict[str, str]:
        code = (country_code or "US").upper()
        return MacroMonitorEngine.CYCLE_COUNTRY_CONTEXT.get(code, MacroMonitorEngine.CYCLE_COUNTRY_CONTEXT["US"])

    @staticmethod
    def _clip_score(value: float) -> float:
        try:
            return round(max(-2.0, min(2.0, float(value))), 2)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _direction(series: pd.Series) -> str:
        clean = pd.to_numeric(series, errors="coerce").dropna()
        if len(clean) < 2:
            return "Stable"
        change = clean.iloc[-1] - clean.iloc[max(0, len(clean) - 21)]
        if change > 0.1:
            return "Easing"
        if change < -0.1:
            return "Tightening"
        return "Stable"

    @staticmethod
    def _score_phase(score: float) -> str:
        if score >= 0.75:
            return "Supportive"
        if score <= -0.75:
            return "Tightening"
        return "Neutral"

    @staticmethod
    def _market_bias(score: float) -> str:
        if score >= 0.75:
            return "Risk-on tailwind"
        if score <= -0.75:
            return "Risk-off headwind"
        return "Mixed / watch transitions"

    @staticmethod
    def _empty_cycle_map() -> dict[str, pd.DataFrame]:
        return {
            "summary": pd.DataFrame(columns=MacroMonitorEngine.CYCLE_SUMMARY_COLUMNS),
            "history": pd.DataFrame(),
        }

    @staticmethod
    def build_cycle_map(
        fci_df: pd.DataFrame,
        regime_df: pd.DataFrame,
        ff_df: pd.DataFrame | None = None,
        country_code: str = "US",
    ) -> dict[str, pd.DataFrame]:
        """Build a Howard Marks-style multi-cycle map from available proxies."""
        if fci_df is None or fci_df.empty:
            return MacroMonitorEngine._empty_cycle_map()

        country = MacroMonitorEngine._country_context(country_code)
        is_us = (country_code or "US").upper() == "US"
        fci = fci_df.copy()
        for col in [
            "FCI",
            "Short_Rates_Contrib",
            "Long_Rates_Contrib",
            "Credit_Contrib",
            "Equity_Contrib",
            "FX_Contrib",
        ]:
            if col not in fci:
                fci[col] = 0.0
            fci[col] = pd.to_numeric(fci[col], errors="coerce").fillna(0.0)

        history = pd.DataFrame(index=fci.index)
        history["Credit Cycle"] = (-2.0 * fci["Credit_Contrib"]).clip(-2, 2)
        history["Liquidity Cycle"] = (-1.5 * fci[["FCI", "FX_Contrib"]].mean(axis=1)).clip(-2, 2)
        history["Valuation Cycle"] = (-1.5 * fci[["Equity_Contrib", "Long_Rates_Contrib"]].mean(axis=1)).clip(-2, 2)
        history["Risk Appetite Cycle"] = (-2.0 * fci["Equity_Contrib"]).clip(-2, 2)
        history["Capital Markets Cycle"] = (
            -1.25 * fci[["Credit_Contrib", "Equity_Contrib", "FCI"]].mean(axis=1)
        ).clip(-2, 2)

        if regime_df is not None and not regime_df.empty:
            regime = regime_df.reindex(history.index).ffill().bfill()
            growth_score = (
                regime.get("Expansion", 0.0)
                + 0.5 * regime.get("Recovery", 0.0)
                - regime.get("Slowdown", 0.0)
                - 1.5 * regime.get("Contraction", 0.0)
            )
            history["Business Cycle"] = pd.to_numeric(growth_score, errors="coerce").fillna(0.0).clip(-2, 2)
            dominant_regime = str(regime_df["Dominant_Regime"].iloc[-1]) if "Dominant_Regime" in regime_df else "Unknown"
        else:
            history["Business Cycle"] = 0.0
            dominant_regime = "Unknown"

        policy_proxy = -(fci["Short_Rates_Contrib"] + fci["Long_Rates_Contrib"])
        policy_direction = MacroMonitorEngine._direction(policy_proxy)
        policy_evidence = f"{country['policy_label']}: rates contribution from FCI"
        if is_us and ff_df is not None and not ff_df.empty and "Implied Rate" in ff_df:
            rates = pd.to_numeric(ff_df["Implied Rate"], errors="coerce").dropna()
            if len(rates) >= 2:
                slope = rates.iloc[-1] - rates.iloc[0]
                policy_proxy = pd.Series(slope, index=history.index)
                policy_direction = "Easing" if slope < -0.05 else "Tightening" if slope > 0.05 else "Stable"
                policy_evidence = f"Fed funds curve slope {slope:+.2f} pp"
        history["Policy Cycle"] = pd.to_numeric(policy_proxy, errors="coerce").fillna(0.0).clip(-2, 2)

        history = history[
            [
                "Business Cycle",
                "Credit Cycle",
                "Liquidity Cycle",
                "Policy Cycle",
                "Valuation Cycle",
                "Risk Appetite Cycle",
                "Capital Markets Cycle",
            ]
        ]

        latest = history.iloc[-1]
        evidence = {
            "Business Cycle": f"{country['proxy_prefix']}: dominant regime {dominant_regime}",
            "Credit Cycle": f"{country['proxy_prefix']} credit FCI contribution {fci['Credit_Contrib'].iloc[-1]:+.2f}",
            "Liquidity Cycle": f"{country['proxy_prefix']} FCI {fci['FCI'].iloc[-1]:+.2f}, FX funding {fci['FX_Contrib'].iloc[-1]:+.2f}",
            "Policy Cycle": policy_evidence,
            "Valuation Cycle": f"{country['proxy_prefix']} equity/rate valuation proxy {fci[['Equity_Contrib', 'Long_Rates_Contrib']].iloc[-1].mean():+.2f}",
            "Risk Appetite Cycle": f"{country['proxy_prefix']} equity risk contribution {fci['Equity_Contrib'].iloc[-1]:+.2f}",
            "Capital Markets Cycle": f"{country['proxy_prefix']} composite of credit, equity and broad FCI proxies",
        }
        confidence = {
            "Business Cycle": "Medium",
            "Credit Cycle": "Medium",
            "Liquidity Cycle": "Medium",
            "Policy Cycle": "High" if ff_df is not None and not ff_df.empty else "Medium",
            "Valuation Cycle": "Low",
            "Risk Appetite Cycle": "Medium",
            "Capital Markets Cycle": "Low",
        }

        rows = []
        for cycle, score in latest.items():
            score = MacroMonitorEngine._clip_score(score)
            rows.append(
                {
                    "Country": country["label"],
                    "Cycle": cycle,
                    "Score": score,
                    "Phase": "Business " + dominant_regime if cycle == "Business Cycle" else MacroMonitorEngine._score_phase(score),
                    "Direction": policy_direction if cycle == "Policy Cycle" else MacroMonitorEngine._direction(history[cycle]),
                    "Key Evidence": evidence[cycle],
                    "Market Bias": MacroMonitorEngine._market_bias(score),
                    "Confidence": confidence[cycle],
                }
            )

        return {
            "summary": pd.DataFrame(rows, columns=MacroMonitorEngine.CYCLE_SUMMARY_COLUMNS),
            "history": history.round(2),
        }

    @staticmethod
    def get_cycle_map_data(lookback_days: int = 365, country_code: str = "US") -> dict[str, pd.DataFrame]:
        fci_df = MacroMonitorEngine.get_fci_data(lookback_days)
        regime_df = MacroMonitorEngine.get_regime_probabilities(lookback_days)
        ff_df = MacroMonitorEngine.fetch_fed_funds_futures() if (country_code or "US").upper() == "US" else pd.DataFrame()
        return MacroMonitorEngine.build_cycle_map(fci_df, regime_df, ff_df, country_code=country_code)

    @staticmethod
    def get_regime_probabilities(lookback_days: int) -> pd.DataFrame:
        from src.strategies.regime_model import get_regime_probabilities
        return get_regime_probabilities(lookback_days)

    @staticmethod
    def get_fci_data(lookback_days: int) -> pd.DataFrame:
        from src.strategies.fci_model import get_fci_data
        return get_fci_data(lookback_days)

    @staticmethod
    def fetch_fed_funds_futures() -> pd.DataFrame:
        """Fetch Fed Funds Futures implied policy rates."""
        # FF1 Comdty through FF12 Comdty
        tickers = [f"FF{i} Comdty" for i in range(1, 13)]
        
        # 100 - Price = Implied Rate for Fed Funds
        df = bw.bdp(tickers, ["PX_LAST"])
        if df is not None and not df.empty:
            df["Implied Rate"] = 100 - df["PX_LAST"]
            df["Contract"] = df.index
            return df[["Contract", "Implied Rate", "PX_LAST"]]
        return pd.DataFrame()

    @staticmethod
    def fetch_inflation_metrics() -> pd.DataFrame:
        """Fetch US CPI and Wage Growth metrics."""
        tickers = [
            "USCPI YoY Index",    # US CPI YoY
            "USCPCore YoY Index", # US Core CPI YoY
            "AHE YOY% Index",     # Average Hourly Earnings YoY
            "ECCPEYOY Index",     # Eurozone CPI YoY
        ]
        end_date = _dt.datetime.now()
        start_date = end_date - _dt.timedelta(days=730)
        df = bw.bdh(tickers, ["PX_LAST"], start_date, end_date)
        if df is not None and not df.empty:
            # Resample to monthly end to align prints
            freq = 'ME' if pd.__version__ >= '2.2.0' else 'M'
            df = df.resample(freq).last().dropna(how='all')
            return df.tail(12).sort_index(ascending=False) # Last 12 months
        return pd.DataFrame()

    @staticmethod
    def compute_market_drivers(target_asset: str, window_size: int) -> pd.DataFrame:
        """
        Fetches historical data for target_asset and macro factors, computes returns,
        and runs variance decomposition.
        """
        engine = MarketDriverEngine()
        end_date = _dt.datetime.now()
        start_date = end_date - _dt.timedelta(days=730)  # 2 years back
        
        # Fetch Target Data
        df_target_raw = bw.bdh(target_asset, ["PX_LAST"], start_date, end_date)
        if df_target_raw is None or df_target_raw.empty:
            raise ValueError(f"Could not fetch data for target: {target_asset}")
            
        # Calculate target returns
        df_target = df_target_raw["PX_LAST"].pct_change().dropna()
        
        # Fetch Factor Data
        factors = engine.default_factors
        factor_tickers = list(factors.values())
        df_factors_raw = bw.bdh(factor_tickers, ["PX_LAST"], start_date, end_date)
        
        if df_factors_raw is None or df_factors_raw.empty:
            raise ValueError("Could not fetch data for macro factors.")
            
        # Process Factor Data
        factor_returns = pd.DataFrame()
        for name, ticker in factors.items():
            if ticker in df_factors_raw.columns.get_level_values(0):
                if isinstance(df_factors_raw.columns, pd.MultiIndex):
                    price_series = df_factors_raw[ticker]["PX_LAST"]
                else:
                    price_series = df_factors_raw[ticker]
            elif ticker in df_factors_raw.columns:
                price_series = df_factors_raw[ticker]
            else:
                continue
                
            # VIX/Yields: absolute change, others: pct_change
            if "USGG" in ticker or "VIX" in ticker:
                factor_returns[name] = price_series.diff()
            else:
                factor_returns[name] = price_series.pct_change()
                
        factor_returns = factor_returns.dropna()
        
        # Run Decomposition
        return engine.decompose_drivers(df_target, factor_returns, window=window_size)
