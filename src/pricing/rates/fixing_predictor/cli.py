"""
Analytical CLI for APAC Rates Fixing Predictor.
Supported Subcommands:
- live: Display current real-time fixing predictions across HIBOR, SORA, and THOR
- backtest: Run walk-forward out-of-sample backtest with risk & P&L metrics
- fit: Train or recalibrate the Stage 2 GBDT residual predictors on historical data
"""

from __future__ import annotations

import datetime
import json
import logging
import sys
from typing import List
import click
import pandas as pd

from src.pricing.rates.fixing_predictor.types import BenchmarkId, BENCHMARK_SPECS
from src.pricing.rates.fixing_predictor.dao import UnifiedFixingDAO
from src.pricing.rates.fixing_predictor.predictor import RealTimeFixingPredictor
from src.pricing.rates.fixing_predictor.backtester import FixingBacktester

logger = logging.getLogger(__name__)


def _format_ascii_table(headers: List[str], rows: List[List[str]]) -> str:
    """Format tabular data as a clean ASCII grid without external dependency."""
    col_widths = [len(h) for h in headers]
    for row in rows:
        for idx, val in enumerate(row):
            col_widths[idx] = max(col_widths[idx], len(str(val)))

    sep = "+-" + "-+-".join("-" * w for w in col_widths) + "-+"
    header_str = "| " + " | ".join(h.ljust(col_widths[i]) for i, h in enumerate(headers)) + " |"
    
    body_lines = []
    for row in rows:
        line = "| " + " | ".join(str(val).ljust(col_widths[i]) for i, val in enumerate(row)) + " |"
        body_lines.append(line)
        
    return "\n".join([sep, header_str, sep] + body_lines + [sep])


@click.group()
def cli():
    """APAC Short-Term Rates Real-Time Fixing Predictor CLI."""
    pass


@cli.command("live")
@click.option(
    "--benchmark",
    "-b",
    type=click.Choice([b.value for b in BenchmarkId] + ["ALL"]),
    default="ALL",
    help="Benchmark to forecast (HIBOR_ON, HIBOR_1M, SORA_ON, THOR_ON, or ALL)",
)
@click.option("--json-out", is_flag=True, help="Output predictions in JSON format")
def live(benchmark: str, json_out: bool):
    """Generate real-time fixing predictions with 90% and 99% Bayesian predictive intervals."""
    predictor = RealTimeFixingPredictor()
    now = datetime.datetime.now()

    targets = [BenchmarkId(benchmark)] if benchmark != "ALL" else list(BenchmarkId)
    results = {}

    for b in targets:
        pred = predictor.predict(b, now)
        results[b.value] = pred.model_dump()

    if json_out:
        click.echo(json.dumps(results, indent=2, default=str))
        return

    table_data = []
    for b_str, res in results.items():
        spec = BENCHMARK_SPECS[BenchmarkId(b_str)]
        table_data.append([
            b_str,
            f"{res['predicted_fixing']:.4f}%",
            f"{res['anchor_rate']:.4f}%",
            f"{res['ml_spread_adjustment']*100:+.2f} bps",
            f"{res['vwap_observed']:.4f}%" if res['vwap_observed'] is not None else "N/A",
            f"{res['vwap_weight']*100:.1f}%",
            f"[{res['ci_90_lower']:.4f}%, {res['ci_90_upper']:.4f}%]",
            f"[{res['ci_99_lower']:.4f}%, {res['ci_99_upper']:.4f}%]",
            f"{res['uncertainty_std']*100:.2f} bps",
            spec.publication_time_local + " " + spec.currency,
        ])

    headers = [
        "Benchmark",
        "Forecast",
        "Stage1 Anchor",
        "Stage2 ML Dev",
        "Obs. VWAP",
        "VWAP Weight",
        "90% Credible Int",
        "99% Credible Int",
        "Sigma",
        "Publication",
    ]
    click.echo(f"\n=== APAC RATES REAL-TIME FIXING PREDICTOR (As of {now.strftime('%Y-%m-%d %H:%M:%S')}) ===")
    click.echo(_format_ascii_table(headers, table_data))


@cli.command("backtest")
@click.option(
    "--benchmark",
    "-b",
    type=click.Choice([b.value for b in BenchmarkId]),
    default="HIBOR_ON",
    help="Benchmark to evaluate",
)
@click.option("--days", "-d", default=90, help="Number of historical days to backtest")
@click.option("--threshold-bps", default=1.0, help="Trading execution threshold in bps")
def backtest(benchmark: str, days: int, threshold_bps: float):
    """Run historical out-of-sample backtest with RMSE, MAE, Hit Ratio, and P&L Sharpe."""
    b_id = BenchmarkId(benchmark)
    backtester = FixingBacktester(trade_threshold_bps=threshold_bps)
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=days)

    click.echo(f"Running walk-forward backtest for {benchmark} ({start_date} to {end_date})...")
    summary, _ = backtester.run_backtest(b_id, start_date, end_date)

    summary_table = [
        ["Benchmark", summary.benchmark_id.value],
        ["Sample Size", f"{summary.n_observations} days"],
        ["RMSE", f"{summary.rmse_bps:.2f} bps"],
        ["MAE", f"{summary.mae_bps:.2f} bps"],
        ["Directional Hit Ratio", f"{summary.hit_ratio_pct:.1f}%"],
        ["90% CI Coverage", f"{summary.coverage_90_pct:.1f}%"],
        ["99% CI Coverage", f"{summary.coverage_99_pct:.1f}%"],
        ["Trading P&L", f"{summary.total_pnl_bps:+.2f} bps"],
        ["Sharpe Ratio", f"{summary.sharpe_ratio:.2f}"],
        ["Max Drawdown", f"{summary.max_drawdown_bps:.2f} bps"],
        ["Month-End MAE", f"{summary.month_end_mae_bps:.2f} bps"],
        ["Normal Day MAE", f"{summary.normal_mae_bps:.2f} bps"],
    ]

    click.echo("\n=== OUT-OF-SAMPLE BACKTEST SUMMARY ===")
    click.echo(_format_ascii_table(["Metric", "Result"], summary_table))


@cli.command("fit")
@click.option("--days", "-d", default=180, help="Lookback window for training in days")
def fit(days: int):
    """Fit or recalibrate Stage 2 GBDT models on historical data."""
    predictor = RealTimeFixingPredictor()
    end_date = datetime.date.today()
    start_date = end_date - datetime.timedelta(days=days)

    click.echo(f"Calibrating GBDT residual models across APAC benchmarks ({start_date} to {end_date})...")
    importances = predictor.train_models(start_date=start_date, end_date=end_date)

    for b, imp in importances.items():
        click.echo(f"\n--- Feature Importances for {b.value} ---")
        rows = [[k, f"{v*100:.1f}%"] for k, v in imp.items()]
        click.echo(_format_ascii_table(["Feature", "Importance"], rows))


if __name__ == "__main__":
    cli()
