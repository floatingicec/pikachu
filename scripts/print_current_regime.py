"""
Print the current 7-pillar macro regime snapshot to console.
Run:  python scripts/print_current_regime.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.risk.macro_surprise_monitor import (
    fetch_chinese_macro_momentum,
    fetch_breakeven_momentum,
    fetch_yield_curve_momentum,
    fetch_fx_sentiment_momentum,
    fetch_credit_momentum,
    fetch_financial_conditions_momentum,
    fetch_vol_risk_aversion_momentum,
    compute_composite_score,
)


def _label(z: float) -> str:
    if z > 1.5: return "Strong Positive"
    if z > 0.5: return "Positive"
    if z < -1.5: return "Strong Negative"
    if z < -0.5: return "Negative"
    return "Neutral"


fetchers = [
    ("Chinese Macro", fetch_chinese_macro_momentum),
    ("Breakeven Inflation", fetch_breakeven_momentum),
    ("Yield Curve", fetch_yield_curve_momentum),
    ("FX Sentiment", fetch_fx_sentiment_momentum),
    ("Credit Risk Premium", fetch_credit_momentum),
    ("Financial Conditions", fetch_financial_conditions_momentum),
    ("Vol/Risk Aversion", fetch_vol_risk_aversion_momentum),
]

print("=" * 72)
print("  MACRO REGIME SNAPSHOT — 7 Pillar Breakdown")
print("=" * 72)

all_dfs = []
for name, fn in fetchers:
    df = fn()
    all_dfs.append(df)
    if df.empty:
        print(f"  {name:25s}  NO DATA")
        continue
    avg_z = df["z_score"].mean()
    print(f"  {name:25s}  z={avg_z:+.2f}  {_label(avg_z):20s}  ({len(df)} sub-signals)")
    for _, row in df.iterrows():
        print(f"    ├─ {row['sub_component']:35s}  z={row['z_score']:+.2f}  {row['signal']}")

composite = compute_composite_score(
    cn_df=all_dfs[0], be_df=all_dfs[1], yc_df=all_dfs[2],
    fx_df=all_dfs[3], cr_df=all_dfs[4], fc_df=all_dfs[5], va_df=all_dfs[6],
)

print("=" * 72)
if not composite.empty:
    comp = composite[composite["component"] == "Composite Surprise Score"]
    if not comp.empty:
        z = float(comp["avg_z_score"].iloc[0])
        coh = float(comp["coherence"].iloc[0])
        print(f"  COMPOSITE:  z={z:+.2f}  ({_label(z)})  —  {coh*100:.0f}% pillar coherence")
print("=" * 72)
