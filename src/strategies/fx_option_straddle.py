import numpy as np
import pandas as pd
import scipy.stats as stats_sci
from datetime import timedelta
import logging

from src.backtest.strategy import Strategy
from src.data import dao, unified_dao
from src.data.access.types import AccessPolicy

logger = logging.getLogger(__name__)


def parse_tenor_days(tenor: str) -> int:
    t = str(tenor).strip().upper()
    if t.endswith('W'):
        return max(1, int(t[:-1]) * 7)
    elif t.endswith('M'):
        return max(1, int(t[:-1]) * 30)
    elif t.endswith('Y'):
        return max(1, int(t[:-1]) * 365)
    elif t.endswith('D'):
        return max(1, int(t[:-1]))
    try:
        return max(1, int(t))
    except Exception:
        return 7


HEDGE_FREQ_DRAG = {
    '1h_intraday': 0.25,
    '2h_intraday': 0.35,
    '4h_intraday': 0.50,
    'daily_tokyo_fix': 1.0,
    'daily_london_fix': 1.0,
    'daily_ny_close': 1.0,
    'no_hedge': 0.0
}


class FXOptionStraddleAdapter(Strategy):
    """
    FX Option Gamma & Delta-Hedged Backtest Strategy Template with discrete
    roll cycle accounting, dynamic Black-Scholes deltas, and futures contract lot sizing.
    """

    def __init__(self, parameters: dict = None, *, data_access=dao):
        super().__init__('FXOptionStraddle', parameters or {})
        self._dao = data_access
        p = self.parameters
        self.tenor_str = str(p.get('tenor', '1W'))
        self.tenor_days = parse_tenor_days(self.tenor_str)
        self.target_delta = float(p.get('target_delta', 0.25))
        self.hedge_freq = str(p.get('hedge_freq', 'daily_tokyo_fix'))
        self.roll_policy = str(p.get('roll_policy', 'weekly_friday'))
        self.direction = str(p.get('direction', 'short')).lower()
        self.entry_day = int(p.get('entry_day', 4))
        self.implied_vol_override = p.get('implied_vol', None)
        self.hedge_lot_mode = str(p.get('hedge_lot_mode', 'otc_exact')).lower()
        self.custom_lot_size = float(p.get('futures_lot_size', 0.0))
        self.initial_capital = float(p.get('initial_capital', 100000.0))

        self.roll_ledger = pd.DataFrame()
        self.daily_position_ledger = pd.DataFrame()

    def _resolve_futures_lot_size(self, spot: float) -> float:
        """Resolve futures contract notional size in USD."""
        if self.hedge_lot_mode == 'cme_std_100k':
            return 100000.0
        elif self.hedge_lot_mode == 'cme_micro_10k':
            return 10000.0
        elif self.hedge_lot_mode == 'cme_krw_25m':
            return 25000000.0 / max(1.0, spot)
        elif self.custom_lot_size > 0.0:
            return self.custom_lot_size
        return 0.0  # 0.0 implies continuous fractional OTC spot

    def _calc_strikes(self, spot: float, iv: float) -> tuple[float, float]:
        """Compute initial Call and Put strikes based on target delta."""
        tau = max(1.0 / 365.0, self.tenor_days / 365.0)
        if abs(self.target_delta - 0.50) < 0.05:
            return spot, spot
        z_d = float(stats_sci.norm.ppf(self.target_delta))
        kc = spot * np.exp((0.5 * iv**2) * tau - iv * np.sqrt(tau) * z_d)
        kp = spot * np.exp((0.5 * iv**2) * tau + iv * np.sqrt(tau) * z_d)
        return float(kc), float(kp)

    def _calc_deltas_and_greeks(
        self, spot: float, kc: float, kp: float, tau: float, iv: float
    ) -> tuple[float, float, float]:
        """Compute Black-Scholes deltas, net option delta, and theta/gamma."""
        tau_safe = max(1.0 / 365.0, tau)
        vol_sqrt = max(1e-4, iv * np.sqrt(tau_safe))
        d1_c = (np.log(spot / kc) + 0.5 * (iv**2) * tau_safe) / vol_sqrt
        d1_p = (np.log(spot / kp) + 0.5 * (iv**2) * tau_safe) / vol_sqrt
        delta_c = float(stats_sci.norm.cdf(d1_c))
        delta_p = float(stats_sci.norm.cdf(d1_p) - 1.0)
        net_opt_delta = (delta_c + delta_p) * (-1.0 if self.direction == 'short' else 1.0)

        dt_years = self.tenor_days / 365.0
        theta_daily = (spot * iv / (2.0 * np.sqrt(2.0 * np.pi * max(0.01, dt_years)))) * (2.0 * self.target_delta) * (1.0 / 252.0)
        gamma_approx = (stats_sci.norm.pdf(stats_sci.norm.ppf(self.target_delta)) / (spot * iv * np.sqrt(max(0.01, dt_years)))) * 2.0
        return net_opt_delta, theta_daily, gamma_approx

    def _calc_hedge_step(
        self, net_delta: float, prev_hdg_usd: float, spot_ret: float, lot_size_usd: float, drag: float
    ) -> tuple[float, float, float, float, float]:
        """Compute delta hedge execution, contracts, residual delta, and hedge turnover."""
        if self.hedge_freq == 'no_hedge':
            return 0.0, 0.0, 0.0, net_delta, 0.0

        req_hdg_usd = -net_delta * self.initial_capital
        if lot_size_usd > 0.0:
            n_contracts = round(req_hdg_usd / lot_size_usd)
            actual_hdg_usd = n_contracts * lot_size_usd
        else:
            n_contracts = req_hdg_usd / 100000.0
            actual_hdg_usd = req_hdg_usd

        res_delta = net_delta + (actual_hdg_usd / self.initial_capital)
        hedge_turnover = abs(actual_hdg_usd - prev_hdg_usd) / max(1.0, self.initial_capital)
        rebal_cost = abs(actual_hdg_usd - prev_hdg_usd) * 0.00015 * drag
        hdg_pnl_usd = (prev_hdg_usd * spot_ret) - rebal_cost
        return (hdg_pnl_usd / self.initial_capital), actual_hdg_usd, n_contracts, res_delta, hedge_turnover

    def _build_roll_summary(
        self, num: int, incept_d, exit_d, kc: float, kp: float, s_in: float, s_out: float,
        iv: float, opt_pnl: float, hdg_pnl: float
    ) -> dict:
        """Construct one discrete roll cycle summary record."""
        net = opt_pnl + hdg_pnl
        ret = f"{net / self.initial_capital:+.2%}" if self.initial_capital > 0 else "0.0%"
        return {
            "Roll #": num,
            "Inception Date": incept_d.strftime("%Y-%m-%d"),
            "Roll Date": exit_d.strftime("%Y-%m-%d"),
            "Tenor": self.tenor_str,
            "Call Strike": round(kc, 2),
            "Put Strike": round(kp, 2),
            "Inception Spot": round(s_in, 2),
            "Roll Spot": round(s_out, 2),
            "Inception IV (%)": round(iv * 100.0, 2),
            "Option PnL ($)": round(opt_pnl, 2),
            "Hedge PnL ($)": round(hdg_pnl, 2),
            "Net Cycle PnL ($)": round(net, 2),
            "Return (%)": ret,
        }

    def _init_signals_state(self, df: pd.DataFrame):
        prices = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        dates = pd.to_datetime(df.index)
        log_ret = np.log(prices / prices.shift(1))
        rolling_rv = log_ret.rolling(21).std() * np.sqrt(252)

        signals = pd.DataFrame(index=df.index)
        for col in ['signal', 'target_position', 'option_pnl', 'hedge_pnl', 'total_strat_pnl', 'daily_turnover']:
            signals[col] = 0.0

        daily_records = [{
            "Date": dates[0].strftime("%Y-%m-%d"),
            "Spot": round(float(prices.iloc[0]), 2),
            "Straddle Position": f"{self.direction.title()} {self.tenor_str} Straddle",
            "Option Delta": 0.0, "Hedge Contracts": 0, "Hedge Notional ($)": 0.0,
            "Residual Delta": 0.0, "Option PnL ($)": 0.0, "Hedge PnL ($)": 0.0, "Total Daily PnL ($)": 0.0,
        }]
        return prices, dates, rolling_rv, signals, daily_records

    def _is_roll_due(self, curr_d, curr_expiry) -> bool:
        is_friday = (curr_d.weekday() == self.entry_day)
        is_expired = (curr_expiry is not None and curr_d >= curr_expiry)
        return (self.roll_policy == 'weekly_friday' and is_friday) or \
               (self.roll_policy == 'hold_to_expiry' and is_expired) or \
               (self.roll_policy == 'constant_maturity') or (curr_expiry is None)

    def _execute_roll(
        self, curr_d, curr_s, dates, prices, roll_records, roll_start_idx,
        curr_expiry, kc, kp, iv_at_roll, cum_opt_pnl, cum_hdg_pnl, iv, i
    ):
        if curr_expiry is not None:
            roll_records.append(self._build_roll_summary(
                len(roll_records) + 1, dates[roll_start_idx], curr_d,
                kc, kp, float(prices.iloc[roll_start_idx]), curr_s,
                iv_at_roll, cum_opt_pnl, cum_hdg_pnl
            ))
        new_expiry = curr_d + timedelta(days=self.tenor_days)
        new_kc, new_kp = self._calc_strikes(curr_s, iv)
        return new_expiry, i, iv, new_kc, new_kp, 0.0, 0.0

    def _finalize_roll_records(
        self, curr_expiry, roll_start_idx, n_obs, dates, kc, kp, prices, iv, opt_pnl, hdg_pnl, roll_records
    ) -> pd.DataFrame:
        if curr_expiry is not None and roll_start_idx < n_obs - 1:
            roll_records.append(self._build_roll_summary(
                len(roll_records) + 1, dates[roll_start_idx], dates[-1],
                kc, kp, float(prices.iloc[roll_start_idx]), float(prices.iloc[-1]),
                iv, opt_pnl, hdg_pnl
            ))
        return pd.DataFrame(roll_records)

    def _append_warmup_record(self, daily_records: list, curr_d, curr_s: float) -> None:
        daily_records.append({
            "Date": curr_d.strftime("%Y-%m-%d"),
            "Spot": round(curr_s, 2),
            "Straddle Position": f"{self.direction.title()} {self.tenor_str} Straddle",
            "Option Delta": 0.0,
            "Hedge Contracts": 0,
            "Hedge Notional ($)": 0.0,
            "Residual Delta": 0.0,
            "Option PnL ($)": 0.0,
            "Hedge PnL ($)": 0.0,
            "Total Daily PnL ($)": 0.0,
        })

    def _step_active_bar(
        self, signals: pd.DataFrame, daily_records: list, prices: pd.Series, dates,
        roll_records: list, state: dict, i: int, iv: float, dir_mult: float,
        opt_sign: float, drag: float, lot_size_usd: float,
    ) -> None:
        curr_d, curr_s = dates[i], float(prices.iloc[i])
        spot_ret = (curr_s - float(prices.iloc[i - 1])) / float(prices.iloc[i - 1])
        rolled = self._is_roll_due(curr_d, state["curr_expiry"])
        roll_turnover = 1.0 if rolled else 0.0
        if rolled:
            (
                state["curr_expiry"], state["roll_start_idx"], state["iv_at_roll"],
                state["kc"], state["kp"], state["cum_opt_pnl"], state["cum_hdg_pnl"],
            ) = self._execute_roll(
                curr_d, curr_s, dates, prices, roll_records, state["roll_start_idx"],
                state["curr_expiry"], state["kc"], state["kp"], state["iv_at_roll"],
                state["cum_opt_pnl"], state["cum_hdg_pnl"], iv, i,
            )
        tau_t = max(1.0 / 365.0, (state["curr_expiry"] - curr_d).days / 365.0)
        net_delta, theta_d, gamma_ap = self._calc_deltas_and_greeks(
            curr_s, state["kc"], state["kp"], tau_t, iv
        )
        opt_ret = (theta_d - 0.5 * gamma_ap * (curr_s * spot_ret)**2) / curr_s * opt_sign
        opt_pnl_usd = opt_ret * self.initial_capital
        state["cum_opt_pnl"] += opt_pnl_usd
        hdg_ret, actual_hdg_usd, n_contracts, res_delta, hedge_turnover = self._calc_hedge_step(
            net_delta, state["prev_hdg_usd"], spot_ret, lot_size_usd, drag
        )
        state["cum_hdg_pnl"] += hdg_ret * self.initial_capital
        state["prev_hdg_usd"] = actual_hdg_usd
        self._record_bar_metrics(
            signals, daily_records, i, curr_d, curr_s, state["kc"], net_delta,
            n_contracts, actual_hdg_usd, res_delta, opt_pnl_usd, hdg_ret,
            opt_ret + hdg_ret, dir_mult, lot_size_usd,
            daily_turnover=roll_turnover + hedge_turnover,
        )

    def generate_signals(self, data: pd.DataFrame = None) -> pd.DataFrame:
        df = data if data is not None else self.data
        if df is None or df.empty:
            return pd.DataFrame()
        prices, dates, rolling_rv, signals, daily_records = self._init_signals_state(df)
        dir_mult = -1.0 if self.direction == 'short' else 1.0
        opt_sign = 1.0 if self.direction == 'short' else -1.0
        drag = HEDGE_FREQ_DRAG.get(self.hedge_freq, 1.0)
        lot_size_usd = self._resolve_futures_lot_size(float(prices.iloc[0]))
        roll_records: list = []
        state = {
            "curr_expiry": None, "kc": float(prices.iloc[0]), "kp": float(prices.iloc[0]),
            "roll_start_idx": 0, "iv_at_roll": 0.08,
            "cum_opt_pnl": 0.0, "cum_hdg_pnl": 0.0, "prev_hdg_usd": 0.0,
        }
        for i in range(1, len(df)):
            rv_val = rolling_rv.iloc[i]
            if self.implied_vol_override is None and not np.isfinite(rv_val):
                self._append_warmup_record(daily_records, dates[i], float(prices.iloc[i]))
                continue
            iv = float(self.implied_vol_override) / 100.0 if self.implied_vol_override else float(rv_val) * 1.15
            self._step_active_bar(
                signals, daily_records, prices, dates, roll_records, state,
                i, iv, dir_mult, opt_sign, drag, lot_size_usd,
            )
        self.signals = signals
        self.roll_ledger = self._finalize_roll_records(
            state["curr_expiry"], state["roll_start_idx"], len(df), dates,
            state["kc"], state["kp"], prices, state["iv_at_roll"],
            state["cum_opt_pnl"], state["cum_hdg_pnl"], roll_records,
        )
        self.daily_position_ledger = pd.DataFrame(daily_records)
        return signals

    def _record_bar_metrics(
        self, signals: pd.DataFrame, daily_records: list, i: int, curr_d, curr_s: float, kc: float,
        net_delta: float, n_contracts: float, actual_hdg_usd: float, res_delta: float,
        opt_pnl_usd: float, hdg_ret: float, daily_total: float, dir_mult: float, lot_size_usd: float,
        daily_turnover: float = 0.0,
    ) -> None:
        signals.iloc[i, signals.columns.get_loc('option_pnl')] = opt_pnl_usd / self.initial_capital
        signals.iloc[i, signals.columns.get_loc('hedge_pnl')] = hdg_ret
        signals.iloc[i, signals.columns.get_loc('total_strat_pnl')] = daily_total
        signals.iloc[i, signals.columns.get_loc('daily_turnover')] = float(daily_turnover)
        signals.iloc[i, signals.columns.get_loc('signal')] = 1.0 if daily_total > 0 else -1.0
        signals.iloc[i, signals.columns.get_loc('target_position')] = dir_mult

        hdg_pnl_usd = hdg_ret * self.initial_capital
        daily_records.append({
            "Date": curr_d.strftime("%Y-%m-%d"),
            "Spot": round(curr_s, 2),
            "Straddle Position": f"{self.direction.title()} {self.tenor_str} Straddle (K={kc:.1f})",
            "Option Delta": round(net_delta, 4),
            "Hedge Contracts": int(n_contracts) if lot_size_usd > 0 else round(n_contracts, 2),
            "Hedge Notional ($)": round(actual_hdg_usd, 2),
            "Residual Delta": round(res_delta, 4),
            "Option PnL ($)": round(opt_pnl_usd, 2),
            "Hedge PnL ($)": round(hdg_pnl_usd, 2),
            "Total Daily PnL ($)": round(opt_pnl_usd + hdg_pnl_usd, 2),
        })
