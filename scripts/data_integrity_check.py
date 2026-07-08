"""
data_integrity_check.py — Standalone data integrity audit for the datahub.

Runs six checks against the universe configuration, the curve registry, the
database state, and the FX forward/vol engine. Prints a single report and
exits with code 0 (all PASS/WARN) or 1 (any FAIL).

Usage:
    C:\\Users\\carso\\anaconda3\\envs\\antig\\python.exe scripts/data_integrity_check.py
"""
from __future__ import annotations

import json
import sys

import pandas as pd

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import List, Literal

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

Status = Literal["PASS", "FAIL", "WARN"]


@dataclass
class CheckResult:
    """One integrity check outcome."""
    name: str
    status: Status
    details: List[str] = field(default_factory=list)


@dataclass
class CountryRecord:
    """One country's authoritative mapping derived from the curve configs."""
    region: str           # "ASIA" | "LATAM" | "CEEMEA"
    country: str          # e.g. "BRL (Brazil)"
    currency: str         # e.g. "BRL"
    curncy_ticker: str    # e.g. "BRL Curncy"
    fx_pair: str          # e.g. "USDBRL"
    ycsw: str             # e.g. "YCSW0387 Index"
    market: str           # e.g. "OFFSHORE" or "ONSHORE"


def _curncy_ticker(currency: str) -> str:
    if currency in ("JPY", "SGD", "THB", "CNH"):
        return f"{currency} Curncy"
    return f"USD{currency} Curncy"


def _load_region(
    config_path: Path,
    group_key: str,
    region: str,
) -> List[CountryRecord]:
    if not config_path.exists():
        return []
    payload = json.loads(config_path.read_text())
    out: List[CountryRecord] = []
    for country, attrs in payload.get(group_key, {}).items():
        currency = country.split(" ")[0]
        out.append(
            CountryRecord(
                region=region,
                country=country,
                currency=currency,
                curncy_ticker=_curncy_ticker(currency),
                fx_pair=attrs.get("FX_Pair", ""),
                ycsw=attrs.get("IRS_Curve", ""),
                market=attrs.get("Market", "OFFSHORE"),
            )
        )
    return out


def load_authoritative_countries(
    asia_path: Path = PROJECT_ROOT / "config" / "data" / "asia_curves.json",
    latam_path: Path = PROJECT_ROOT / "config" / "data" / "latam_curves.json",
    ceemea_path: Path = PROJECT_ROOT / "config" / "data" / "ceemea_curves.json",
) -> List[CountryRecord]:
    """Merge the three regional curve configs into one list of 25 country records."""
    return (
        _load_region(asia_path, "ASIA_MACRO_CURVES", "ASIA")
        + _load_region(latam_path, "LATAM_MACRO_CURVES", "LATAM")
        + _load_region(ceemea_path, "CEEMEA_MACRO_CURVES", "CEEMEA")
    )


UNIVERSES_PATH = PROJECT_ROOT / "json" / "universes.json"


def _load_universes(path: Path = UNIVERSES_PATH) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def check_universe_membership(
    countries: List[CountryRecord] | None = None,
    universes_path: Path = UNIVERSES_PATH,
) -> CheckResult:
    """Check 1: every country's Curncy ticker is in at least one universe."""
    countries = countries or load_authoritative_countries()
    universes = _load_universes(universes_path)
    all_tickers = {t for tix in universes.values() for t in tix}
    missing = [c.curncy_ticker for c in countries if c.curncy_ticker not in all_tickers]
    if missing:
        return CheckResult(
            name="Universe membership (25 ccy)",
            status="FAIL",
            details=[f"missing in any universe: {', '.join(missing)}"],
        )
    return CheckResult(
        name="Universe membership (25 ccy)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} currencies in ≥1 universe"],
    )


def check_universe_tickers_valid(
    countries: List[CountryRecord] | None = None,  # noqa: ARG001
    universes_path: Path = UNIVERSES_PATH,
) -> CheckResult:
    """Check 2: every ticker in every universe is recognized by Bloomberg."""
    universes = _load_universes(universes_path)
    all_tickers = sorted({t for tix in universes.values() for t in tix})
    if not all_tickers:
        return CheckResult(
            name="Universe tickers valid",
            status="WARN",
            details=["no tickers found in universes.json"],
        )

    try:
        from src.core.api_bloomberg import get_connection, reset_bloomberg
        con = get_connection()
    except Exception as e:
        return CheckResult(
            name="Universe tickers valid",
            status="FAIL",
            details=[f"could not connect to Bloomberg: {e}"],
        )

    import re
    import pandas as pd
    unrecognized: List[str] = []
    tickers_to_query = list(all_tickers)

    try:
        while tickers_to_query:
            try:
                quotes = con.ref(tickers_to_query, ["NAME"])
                verified = set(quotes['ticker'])
                for ticker in tickers_to_query:
                    if ticker not in verified:
                        unrecognized.append(f"{ticker} (missing)")
                        continue
                    ticker_rows = quotes[quotes['ticker'] == ticker]
                    name_val = ticker_rows.iloc[0]['value'] if not ticker_rows.empty else None
                    if name_val is None or (isinstance(name_val, float) and pd.isna(name_val)):
                        unrecognized.append(f"{ticker} (no NAME)")
                break
            except Exception as e:
                match = re.search(r"Unknow security '([^']+)'", str(e))
                if match:
                    bad_ticker = match.group(1)
                    unrecognized.append(f"{bad_ticker} (unknown)")
                    if bad_ticker in tickers_to_query:
                        tickers_to_query.remove(bad_ticker)
                    else:
                        unrecognized.append(f"could not resolve bad ticker: {e}")
                        break
                else:
                    return CheckResult(
                        name="Universe tickers valid",
                        status="FAIL",
                        details=[f"Bloomberg query failed: {e}"],
                    )
    finally:
        try:
            reset_bloomberg()
        except Exception:
            pass

    if unrecognized:
        return CheckResult(
            name="Universe tickers valid",
            status="WARN",
            details=[f"{len(unrecognized)} tickers unrecognized: {', '.join(unrecognized[:5])}"],
        )
    return CheckResult(
        name="Universe tickers valid",
        status="PASS",
        details=[f"{len(all_tickers)}/{len(all_tickers)} tickers recognized"],
    )


RECENCY_DAYS = 30


def _make_engine():
    from sqlalchemy import create_engine
    from src.core.cfg_base import sql_string
    return create_engine(
        f"{sql_string}pikachu_v2",
        pool_pre_ping=True,
        pool_recycle=3600,
    )


def check_db_persistence(
    countries: List[CountryRecord] | None = None,
    recency_days: int = RECENCY_DAYS,
) -> CheckResult:
    """Check 3: each country's Curncy ticker has rows in daily_prices within `recency_days`."""
    countries = countries or load_authoritative_countries()
    engine = _make_engine()
    from sqlalchemy import text

    cutoff = (date.today() - pd.Timedelta(days=recency_days)).isoformat()
    stale: List[str] = []
    try:
        with engine.connect() as conn:
            for c in countries:
                row = conn.execute(
                    text(
                        "SELECT MAX(trade_date) FROM daily_prices "
                        "WHERE symbol = :t AND trade_date >= :cutoff"
                    ),
                    {"t": c.curncy_ticker, "cutoff": cutoff},
                ).fetchone()
                latest = row[0] if row else None
                if latest is None:
                    stale.append(f"{c.curncy_ticker} (no rows since {cutoff})")
    except Exception as e:
        return CheckResult(
            name=f"DB persistence (daily_prices, last {recency_days}d)",
            status="FAIL",
            details=[f"SQL error: {e}"],
        )

    if stale:
        return CheckResult(
            name=f"DB persistence (daily_prices, last {recency_days}d)",
            status="FAIL",
            details=[f"{len(stale)}/{len(countries)} stale: {', '.join(stale[:5])}"],
        )
    return CheckResult(
        name=f"DB persistence (daily_prices, last {recency_days}d)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} currencies have recent data"],
    )


def check_default_irs_curve(
    countries: List[CountryRecord] | None = None,
) -> CheckResult:
    """Check 4: every country has at least one bql_verified row in curve_objects."""
    countries = countries or load_authoritative_countries()
    engine = _make_engine()
    from sqlalchemy import text

    missing: List[str] = []
    try:
        with engine.connect() as conn:
            for c in countries:
                row = conn.execute(
                    text(
                        "SELECT COUNT(*) FROM curve_objects "
                        "WHERE bbg_ticker = :t AND source = 'bql_verified'"
                    ),
                    {"t": c.ycsw},
                ).fetchone()
                count = row[0] if row else 0
                if count == 0:
                    missing.append(f"{c.currency} ({c.ycsw})")
    except Exception as e:
        return CheckResult(
            name="Default IRS curve (25 ccy)",
            status="FAIL",
            details=[f"SQL error: {e}"],
        )

    if missing:
        return CheckResult(
            name="Default IRS curve (25 ccy)",
            status="FAIL",
            details=[f"missing: {', '.join(missing)}"],
        )
    return CheckResult(
        name="Default IRS curve (25 ccy)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} countries have a verified curve"],
    )


MIN_FORWARD_TENORS = 5


def _fx_forward_status(conn: Any, pair: str, cutoff: str, min_tenors: int) -> str | None:
    """Return a failure reason string for a pair, or None if it passes."""
    from sqlalchemy import text

    rows = conn.execute(
        text(
            "SELECT tenor, MAX(quote_date) AS latest "
            "FROM fx_forwards WHERE pair = :p "
            "GROUP BY tenor"
        ),
        {"p": pair},
    ).fetchall()
    tenors = {r[0] for r in rows}
    latest_dates = [r[1] for r in rows if r[1] is not None]
    latest = max(latest_dates) if latest_dates else None
    reasons: List[str] = []
    if len(tenors) < min_tenors:
        reasons.append(f"only {len(tenors)} tenors")
    if latest is None or latest.isoformat() < cutoff:
        reasons.append(f"latest={latest}")
    if reasons:
        return f"{pair} ({'; '.join(reasons)})"
    return None


def check_fx_forwards_saved(
    countries: List[CountryRecord] | None = None,
    recency_days: int = RECENCY_DAYS,
    min_tenors: int = MIN_FORWARD_TENORS,
) -> CheckResult:
    """Check 5: each pair has ≥ min_tenors in fx_forwards and recent data."""
    countries = countries or load_authoritative_countries()
    engine = _make_engine()
    cutoff = (date.today() - pd.Timedelta(days=recency_days)).isoformat()
    failing: List[str] = []
    try:
        with engine.connect() as conn:
            for c in countries:
                reason = _fx_forward_status(conn, c.fx_pair, cutoff, min_tenors)
                if reason is not None:
                    failing.append(reason)
    except Exception as e:
        return CheckResult(
            name=f"FX forwards saved (25 pairs, ≥{min_tenors} tenors)",
            status="FAIL",
            details=[f"SQL error: {e}"],
        )

    if failing:
        return CheckResult(
            name=f"FX forwards saved (25 pairs, ≥{min_tenors} tenors)",
            status="FAIL",
            details=[f"{len(failing)}/{len(countries)} failing: {', '.join(failing[:5])}"],
        )
    return CheckResult(
        name=f"FX forwards saved (25 pairs, ≥{min_tenors} tenors)",
        status="PASS",
        details=[f"{len(countries)}/{len(countries)} pairs have ≥{min_tenors} tenors and recent data"],
    )


def check_asian_engine_runs(
    countries: List[CountryRecord] | None = None,
) -> CheckResult:
    """Check 6: ForwardScanner returns non-empty data for each Asian pair."""
    countries = countries or load_authoritative_countries()
    asian = [c for c in countries if c.region == "ASIA"]
    if not asian:
        return CheckResult(
            name="Asian FX engine smoke test",
            status="WARN",
            details=["no ASIA currencies in curve configs"],
        )

    try:
        from src.strategies.fwdscanner import ForwardScanner
    except Exception as e:
        return CheckResult(
            name="Asian FX engine smoke test",
            status="FAIL",
            details=[f"could not import ForwardScanner: {e}"],
        )

    failing: List[str] = []
    for c in asian:
        try:
            scanner = ForwardScanner(ccy_pair=c.fx_pair)
            df = scanner.run_analysis()
            if df is None or df.empty:
                failing.append(f"{c.fx_pair} (empty result)")
        except Exception as e:
            failing.append(f"{c.fx_pair} (error: {type(e).__name__}: {e})")

    if failing:
        return CheckResult(
            name="Asian FX engine smoke test",
            status="FAIL",
            details=[f"{len(failing)}/{len(asian)} failing: {', '.join(failing[:5])}"],
        )
    return CheckResult(
        name="Asian FX engine smoke test",
        status="PASS",
        details=[f"{len(asian)}/{len(asian)} Asian pairs return data"],
    )


class Report:
    """Collects CheckResults and prints a final summary table."""

    def __init__(self) -> None:
        self.results: List[CheckResult] = []

    def add(self, result: CheckResult) -> None:
        self.results.append(result)

    def exit_code(self) -> int:
        return 1 if any(r.status == "FAIL" for r in self.results) else 0

    def print(self) -> None:
        today = date.today().isoformat()
        print(f"\nDATA INTEGRITY CHECK REPORT — {today}")
        print("=" * 70)
        header = f"{'#':<3} {'CHECK':<40} {'STATUS':<7} DETAILS"
        print(header)
        print("-" * 70)
        for i, r in enumerate(self.results, start=1):
            detail = "; ".join(r.details) if r.details else ""
            print(f"{i:<3} {r.name:<40} {r.status:<7} {detail}")
        print("=" * 70)

    def print_summary(self) -> None:
        print(self.summary_line())

    def summary_line(self) -> str:
        n_pass = sum(1 for r in self.results if r.status == "PASS")
        n_warn = sum(1 for r in self.results if r.status == "WARN")
        n_fail = sum(1 for r in self.results if r.status == "FAIL")
        return f"Summary: {n_pass} PASS, {n_warn} WARN, {n_fail} FAIL → exit code {self.exit_code()}"


def check_services_reachable() -> None:
    """Assert SQL and Bloomberg are reachable at script start, else exit with code 2."""
    import socket
    import sys
    # 1. Check SQL
    try:
        engine = _make_engine()
        with engine.connect() as conn:
            from sqlalchemy import text
            conn.execute(text("SELECT 1")).fetchone()
    except Exception as e:
        sys.stderr.write(f"ERROR: SQL database is unreachable: {e}\n")
        sys.exit(2)

    # 2. Check Bloomberg
    host = "localhost"
    port = 8194
    try:
        from src.core.api_bloomberg import host_name, port_num
        if host_name:
            host = host_name
        if port_num:
            port = port_num
    except Exception:
        pass

    try:
        with socket.create_connection((host, port), timeout=1.0):
            pass
    except Exception as e:
        sys.stderr.write(f"ERROR: Bloomberg is unreachable: Port {port} on {host} is closed.\n")
        sys.exit(2)


ALL_CHECKS = [
    check_universe_membership,
    check_universe_tickers_valid,
    check_db_persistence,
    check_default_irs_curve,
    check_fx_forwards_saved,
    check_asian_engine_runs,
]


def main() -> int:
    """Run all six integrity checks and print the report."""
    check_services_reachable()
    countries = load_authoritative_countries()
    rep = Report()
    for check in ALL_CHECKS:
        try:
            result = check(countries=countries)
        except Exception as e:
            result = CheckResult(
                name=check.__name__.replace("check_", "").replace("_", " "),
                status="FAIL",
                details=[f"unhandled exception: {type(e).__name__}: {e}"],
            )
        rep.add(result)
    rep.print()
    rep.print_summary()
    return rep.exit_code()


if __name__ == "__main__":
    sys.exit(main())
