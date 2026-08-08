import duckdb

from src.risk.rv_analyzer import RVAnalyzer


def _make_analyzer_with_carry_table() -> RVAnalyzer:
    con = duckdb.connect(":memory:")
    con.execute(
        """
        CREATE TABLE fx_carry_analysis (
            pair VARCHAR,
            analysis_date DATE,
            carry_bps DOUBLE,
            carry_zscore DOUBLE,
            fwd_zscore DOUBLE,
            basis_zscore DOUBLE
        )
        """
    )
    con.execute(
        """
        INSERT INTO fx_carry_analysis VALUES
        ('USDCNH', '2026-07-01', 12.0, 0.5, 0.2, -0.1),
        ('USDCNH', '2026-07-02', 15.0, 0.8, 0.1, -0.2),
        ('USDJPY', '2026-07-01', -8.0, -1.1, 0.3, 0.0),
        ('USDJPY', '2026-07-02', -6.0, -0.7, 0.4, 0.1)
        """
    )
    analyzer = RVAnalyzer.__new__(RVAnalyzer)
    analyzer._duckdb_con = con
    return analyzer


def test_get_carry_matrix_works_without_tenor_column():
    analyzer = _make_analyzer_with_carry_table()

    df = analyzer.get_carry_matrix()

    assert not df.empty
    assert list(df.columns) == ["pair", "carry_bps", "carry_zscore", "valuation"]
    assert set(df["pair"]) == {"USDCNH", "USDJPY"}


def test_compute_zscore_table_uses_whitelisted_metric_identifier():
    analyzer = _make_analyzer_with_carry_table()

    df = analyzer.compute_zscore_table(metric="carry_bps", lookback=30)

    assert not df.empty
    assert "zscore" in df.columns
    assert set(df["pair"]) == {"USDCNH", "USDJPY"}
