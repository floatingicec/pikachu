from __future__ import annotations
"""
regime_transition_detector.py — Integrated Regime-Transition Probability Engine

Combines 4 existing signals into a single transition probability score:
  1. PCA regime changes (regime_detector)
  2. Cycle phase shifts (cycle_regime_clock)
  3. Macro composite coherence drops (macro_surprise_monitor)
  4. CUSUM change-point detection on composite_z
"""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.risk.cross_asset_vol import fit_gaussian_hmm
from src.risk.cycle_regime_clock import CycleRegimeSnapshot, get_all_regimes
from src.risk.regime_detector import get_regime_history
from src.risk.macro_surprise_monitor import MacroSurpriseMonitor

logger = logging.getLogger(__name__)

TRANSITION_WINDOW_DAYS: int = 5
CYCLE_CHANGE_WINDOW: int = 10
COHERENCE_DROP_THRESHOLD: float = 0.20
CUSUM_THRESHOLD: float = 2.0
PCA_DIVERGENT_DROP: float = 0.05  # 5ppts drop in PC1 variance


# ── Dataclass ────────────────────────────────────────────────────────────────

@dataclass
class TransitionSnapshot:
    """Complete regime-transition assessment at one point in time."""
    score: float               # 0-100
    label: str                 # Stable / Transition Watch / High / Shift
    color: str                 # green / yellow / orange / red
    pca_signal: bool
    cycle_signal: bool
    coherence_signal: bool
    cusum_signal: bool
    current_pca_regime: str
    current_cycle_phase: str
    composite_z: float
    coherence: float
    triggered_components: List[str] = field(default_factory=list)
    as_of: date = field(default_factory=date.today)
    hmm_state: str = "Unknown"
    hmm_transition_prob: float = 0.0


def compute_hmm_transition_metrics(series: pd.Series, n_states: int = 3) -> Dict[str, Any]:
    """Fit a Gaussian HMM on a regime series and compute next-step transition probability.

    Returns current_state, state_probabilities, transition_matrix, expected_duration_days,
    and transition_prob = 1 - sum_k P(S_t = k) * A_{k,k}.
    """
    hmm = fit_gaussian_hmm(series, n_states=n_states)
    trans = hmm["transition_matrix"]
    prob_df = hmm["state_probabilities"]
    latest_probs = prob_df.iloc[-1].to_numpy(dtype=float)
    stay_prob = float(np.sum(latest_probs * np.diag(trans)))
    transition_prob = float(np.clip(1.0 - stay_prob, 0.0, 1.0))

    current_idx = int(np.argmax(latest_probs))
    current_state = hmm["labels"][current_idx]
    diag_stay = float(np.clip(trans[current_idx, current_idx], 0.0, 0.9999))
    expected_duration = float(1.0 / max(1.0 - diag_stay, 1e-4))

    return {
        "current_state": current_state,
        "state_probabilities": {lbl: float(latest_probs[i]) for i, lbl in enumerate(hmm["labels"])},
        "transition_matrix": trans,
        "transition_prob": transition_prob,
        "expected_duration_days": expected_duration,
        "regimes": hmm["regimes"],
        "history_probs": prob_df,
    }


# ── Signal Collection ────────────────────────────────────────────────────────

def _get_pca_signal(window_days: int = TRANSITION_WINDOW_DAYS) -> Tuple[bool, str, float]:
    """Check if PCA regime changed or PC1 variance dropped recently.

    Returns:
        (triggered, current_label, pc1_explained_var)
    """
    try:
        from src.risk.regime_detector import RegimeDetector
        detector = RegimeDetector()
        regime = detector.get_regime()
        if not regime or not regime.get("regime_label"):
            return False, "Unknown", 0.0

        label: str = regime["regime_label"]
        pc1_var: float = regime.get("pc1_explained_var", 0.0)

        # Check history for PC1 variance drop
        history = regime.get("history", [])
        if isinstance(history, list) and len(history) >= 2:
            recent_var = float(history[-1].get("pc1_explained_var", pc1_var))
            prior_var = float(history[-min(window_days, len(history))].get("pc1_explained_var", pc1_var))
            if (prior_var - recent_var) > PCA_DIVERGENT_DROP:
                return True, label, pc1_var

        return label == "Divergent", label, pc1_var
    except Exception as exc:
        logger.warning(f"RegimeTransition PCA signal failed: {exc}")
        return False, "Unknown", 0.0


def _get_cycle_signal(window_days: int = CYCLE_CHANGE_WINDOW) -> Tuple[bool, str]:
    """Check if cycle phases changed for a majority of currencies.

    Returns:
        (triggered, dominant_phase_str)
    """
    try:
        regimes: List[CycleRegimeSnapshot] = get_all_regimes()
        if not regimes:
            return False, "Unknown"
        # Current phases
        current_phases = {r.ccy: r.cycle_phase for r in regimes}

        # No historical data available from get_all_regimes directly,
        # so check for transition-risk phases as proxy
        transition_phases = {"Peak / Late Cycle", "Contraction", "Trough / Recovery"}
        in_transition = sum(1 for p in current_phases.values() if p in transition_phases)
        total = max(len(current_phases), 1)
        if in_transition / total > 0.5:
            return True, max(set(current_phases.values()), key=list(current_phases.values()).count)
        return False, max(set(current_phases.values()), key=list(current_phases.values()).count)
    except Exception as exc:
        logger.warning(f"RegimeTransition cycle signal failed: {exc}")
        return False, "Unknown"


def _get_coherence_signal(
    window_days: int = TRANSITION_WINDOW_DAYS,
) -> Tuple[bool, float, float]:
    """Check if macro composite coherence dropped sharply.

    Returns:
        (triggered, current_coherence, composite_z)
    """
    try:
        monitor = MacroSurpriseMonitor()
        composite_df = monitor.get_composite()
        if composite_df.empty:
            return False, 0.0, 0.0

        composite_row = composite_df[composite_df["component"] == "Composite Surprise Score"]
        if composite_row.empty:
            return False, 0.0, 0.0

        coherence: float = float(composite_row.iloc[0].get("coherence", 0.0))
        composite_z: float = float(composite_row.iloc[0].get("avg_z_score", 0.0))

        # We can't get historical coherence from the cached monitor,
        # so use composite_z change as a proxy: rapid drop = regime shift
        # Also: coherence < 0.5 with non-negligible |composite_z| > 0.3 is suspicious
        triggered = coherence < 0.50 and abs(composite_z) > 0.3
        return triggered, coherence, composite_z
    except Exception as exc:
        logger.warning(f"RegimeTransition coherence signal failed: {exc}")
        return False, 0.0, 0.0


def _run_cusum(series: pd.Series, threshold: float = CUSUM_THRESHOLD) -> bool:
    """Run CUSUM change-point detection on a series.

    Pure function — returns True if cumulative sum exceeds threshold AND
    the crossing is sustained (uses gap-based logic: multiple consecutive
    points past the threshold = real shift, not a random walk).

    Args:
        series: Time series of values (indexed by date).
        threshold: CUSUM threshold in standard deviations.

    Returns:
        True if a sustained regime change is detected.
    """
    if len(series) < 30:
        return False
    changes = series.diff().dropna().values
    if len(changes) < 30:
        return False
    mean_chg = float(np.nanmean(changes))
    std_chg = float(np.nanstd(changes))
    if std_chg == 0:
        return False
    cusum = np.cumsum((changes - mean_chg) / std_chg)
    abs_cusum = np.abs(cusum)
    threshold_crossings = np.where(abs_cusum > threshold)[0]
    if len(threshold_crossings) < 3:
        return False
    # Require a sustained crossing: a gap of at least 5 index positions
    # between first and last crossing (ensures the drift is persistent)
    gap = threshold_crossings[-1] - threshold_crossings[0]
    return bool(gap >= 10)


def _get_cusum_signal(window_days: int = 90) -> Tuple[bool, float]:
    """Run CUSUM on macro composite_z history.

    Returns:
        (triggered, latest_composite_z)
    """
    try:
        # Fetch composite z-score history via get_regime_history PC1 as proxy
        hist = get_regime_history(lookback_days=window_days)
        if hist.empty or "pc1_score" not in hist.columns:
            return False, 0.0

        latest_pc1 = float(hist["pc1_score"].iloc[-1]) if not hist.empty else 0.0
        triggered = _run_cusum(hist["pc1_score"], threshold=CUSUM_THRESHOLD)
        return triggered, latest_pc1
    except Exception as exc:
        logger.warning(f"RegimeTransition CUSUM signal failed: {exc}")
        return False, 0.0


# ── Scoring & Classification ─────────────────────────────────────────────────

def _score_to_label(score: float) -> Tuple[str, str]:
    """Classify a transition score into a label and color."""
    if score >= 75:
        return "Regime Shift Likely", "#ff1744"
    if score >= 50:
        return "High Transition Risk", "#ff6b35"
    if score >= 25:
        return "Transition Watch", "#ffa000"
    return "Stable", "#00c853"


def compute_transition_score(
    pca_triggered: bool,
    cycle_triggered: bool,
    coherence_triggered: bool,
    cusum_triggered: bool,
) -> float:
    """Compute composite transition score 0-100.

    Each of the 4 component signals contributes up to 25 points.
    """
    count = sum([pca_triggered, cycle_triggered, coherence_triggered, cusum_triggered])
    return float(count * 25)


def get_transition_snapshot() -> TransitionSnapshot:
    """Collect all signals and produce a single TransitionSnapshot.

    Returns a fully populated TransitionSnapshot. Graceful degradation:
    if any signal source fails, it's treated as not-triggered.
    """
    pca_t, pca_label, pc1_var = _get_pca_signal()
    cycle_t, cycle_phase = _get_cycle_signal()
    coh_t, coherence, composite_z = _get_coherence_signal()
    cusum_t, latest_pc1 = _get_cusum_signal()

    score = compute_transition_score(pca_t, cycle_t, coh_t, cusum_t)
    label, color = _score_to_label(score)

    triggered: List[str] = []
    if pca_t:
        triggered.append("PCA Regime Shift")
    if cycle_t:
        triggered.append("Cycle Phase Change")
    if coh_t:
        triggered.append("Coherence Drop")
    if cusum_t:
        triggered.append("CUSUM Detected")

    hmm_state = "Unknown"
    hmm_trans_prob = 0.0
    try:
        hist = get_regime_history(lookback_days=120)
        if not hist.empty and "pc1_score" in hist.columns and len(hist) >= 20:
            hmm_metrics = compute_hmm_transition_metrics(hist["pc1_score"])
            hmm_state = hmm_metrics["current_state"]
            hmm_trans_prob = hmm_metrics["transition_prob"]
    except Exception as exc:
        logger.debug(f"HMM transition metrics unavailable: {exc}")

    return TransitionSnapshot(
        score=score,
        label=label,
        color=color,
        pca_signal=pca_t,
        cycle_signal=cycle_t,
        coherence_signal=coh_t,
        cusum_signal=cusum_t,
        current_pca_regime=pca_label,
        current_cycle_phase=cycle_phase,
        composite_z=composite_z,
        coherence=coherence,
        triggered_components=triggered,
        as_of=date.today(),
        hmm_state=hmm_state,
        hmm_transition_prob=hmm_trans_prob,
    )


def get_transition_history(lookback_days: int = 90) -> pd.DataFrame:
    """Compute transition snapshots over the last N days with HMM state probabilities."""
    rows: List[Dict[str, Any]] = []
    try:
        hist = get_regime_history(lookback_days=lookback_days)
        if hist.empty:
            return pd.DataFrame(rows)

        hmm_regimes = None
        hmm_trans_probs = None
        if "pc1_score" in hist.columns and len(hist) >= 20:
            try:
                hmm_res = compute_hmm_transition_metrics(hist["pc1_score"])
                hmm_regimes = hmm_res["regimes"]
                diag_stay = np.diag(hmm_res["transition_matrix"])
                stay_series = hmm_res["history_probs"].to_numpy(dtype=float) @ diag_stay
                hmm_trans_probs = pd.Series(np.clip(1.0 - stay_series, 0.0, 1.0), index=hmm_res["history_probs"].index)
            except Exception as exc:
                logger.debug(f"HMM transition history skipped: {exc}")

        for idx_val, row in hist.iterrows():
            pca_t = bool(row.get("regime_label", "") == "Divergent")
            t_prob = float(hmm_trans_probs.loc[idx_val]) if hmm_trans_probs is not None and idx_val in hmm_trans_probs.index else 0.0
            h_state = str(hmm_regimes.loc[idx_val]) if hmm_regimes is not None and idx_val in hmm_regimes.index else "Unknown"
            score = (25.0 if pca_t else 0.0) + round(t_prob * 25.0, 2)
            rows.append({
                "date": row.get("date"),
                "score": score,
                "label": _score_to_label(score)[0],
                "pca_signal": pca_t,
                "pc1_explained_var": row.get("pc1_explained_var", 0.0),
                "hmm_state": h_state,
                "hmm_transition_prob": round(t_prob, 4),
            })
    except Exception as exc:
        logger.warning(f"RegimeTransition history failed: {exc}")

    return pd.DataFrame(rows)


def get_transition_dataframe() -> pd.DataFrame:
    """Return current transition snapshot as a single-row DataFrame."""
    snap = get_transition_snapshot()
    return pd.DataFrame([{
        "Score": snap.score,
        "Label": snap.label,
        "PCA Signal": snap.pca_signal,
        "Cycle Signal": snap.cycle_signal,
        "Coherence Signal": snap.coherence_signal,
        "CUSUM Signal": snap.cusum_signal,
        "PCA Regime": snap.current_pca_regime,
        "Cycle Phase": snap.current_cycle_phase,
        "Composite Z": round(snap.composite_z, 2),
        "Coherence": round(snap.coherence, 2),
        "Triggered": ", ".join(snap.triggered_components) if snap.triggered_components else "None",
        "As Of": snap.as_of,
    }])
