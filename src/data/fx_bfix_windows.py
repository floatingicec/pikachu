# -*- coding: utf-8 -*-
"""Single-source-of-truth Bloomberg BFIX Active Asia T/N Rolling Window registry.

Verified live against local Bloomberg Terminal (127.0.0.1:8194) on 2026-12-07:
  - Bloomberg standardizes Asia intraday BFIX pricing-source codes on Tokyo time
    ``Txxx`` (e.g. ``T090`` = 09:00 JST, ``T123`` = 12:30 JST). ``Hxxx`` and ``Sxxx``
    are rejected by Bloomberg with ``BAD_SEC`` (code 43).
  - For NDF prefixes (``KWN``, ``NTN``, ``IRN``, ``IHN``, ``MRN``, ``PPN``),
    ``{prefix}{tenor} {cut} Curncy`` (WITHOUT ``+``) quotes **NDF swap points**,
    whereas ``{prefix}+{tenor} {cut} Curncy`` (WITH ``+``) quotes **NDF outrights**.
    Never mix outrights into swap-point calculations without subtracting spot.
  - All 5 deliverable/JPY pairs (``USDCNH``, ``USDJPY``, ``USDHKD``, ``USDSGD``,
    ``USDTHB``) publish live 30-min BFIX ``ON``, ``TN``, ``SN`` and full forward
    pillars (``1W..12M``). ``USDMYR`` and ``USDPHP`` publish onshore short-end rolls
    (``MYRON/TN/SN``, ``PHPON/TN``) alongside offshore NDF pillars (``MRN``, ``PPN``).
    ``USDKRW``, ``USDTWD``, ``USDINR``, and ``USDIDR`` do NOT publish BFIX ``ON/TN/SN``
    under Bloomberg RefData and must fail closed as ``UNAVAILABLE`` when requested.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

import pandas as pd

# Full 11-pair Asia FX BFIX universe (5 deliverable/JPY + 6 NDF/onshore)
ASIA_DELIVERABLE_PAIRS: tuple[str, ...] = (
    "USDCNH",
    "USDJPY",
    "USDHKD",
    "USDSGD",
    "USDTHB",
)

ASIA_NDF_PAIRS: tuple[str, ...] = (
    "USDKRW",
    "USDTWD",
    "USDINR",
    "USDIDR",
    "USDMYR",
    "USDPHP",
)

ASIA_BFIX_UNIVERSE: tuple[str, ...] = ASIA_DELIVERABLE_PAIRS + ASIA_NDF_PAIRS

BFIX_ROLL_TENORS: tuple[str, ...] = ("ON", "TN", "SN")
BFIX_FORWARD_TENORS: tuple[str, ...] = ("1W", "2W", "1M", "2M", "3M", "6M", "12M")

# Valid Bloomberg BFIX pricing-source codes: Tokyo (T), Frankfurt (F), London (L), New York (N)
# HH0 = :00, HH3 = :30 (Hxxx/Sxxx rejected with BAD_SEC by Bloomberg).
_BFIX_CUT_RE = re.compile(r"^[TFLN](?:[01][0-9]|2[0-3])[03]$")

_UTC9_CUTS: tuple[str, ...] = ("T090", "T093", "T100", "T103", "T110", "T113", "T120")
_UTC8_CUTS: tuple[str, ...] = ("T100", "T103", "T110", "T113", "T120", "T123", "T130")
_UTC7_CUTS: tuple[str, ...] = ("T110", "T113", "T120", "T123", "T130", "T133", "T140")
_UTC530_CUTS: tuple[str, ...] = ("T123", "T130", "T133", "T140", "T143", "T150", "T153")

_VALID_WINDOW_AGGS: frozenset[str] = frozenset({"median", "mean", "primary"})


@dataclass(frozen=True)
class BfixHubWindow:
    """Per-hub 09:00-12:00 local active T/N rolling window metadata and verified BFIX tickers."""

    pair: str
    hub_name: str
    utc_offset_hours: float
    bfix_cuts: tuple[str, ...]
    primary_cut: str
    fwd_prefix: str
    is_ndf: bool
    local_window: str = "09:00-12:00"
    timezone: str = "Asia/Tokyo"
    roll_prefix: str | None = None
    available_roll_tenors: tuple[str, ...] = ()
    available_fwd_tenors: tuple[str, ...] = BFIX_FORWARD_TENORS
    extra_verified_cuts: tuple[str, ...] = ()
    quote_pip_scale: float = 10000.0
    roll_is_onshore_basis: bool = False

    @property
    def hourly_cuts(self) -> tuple[str, ...]:
        """Return 60-minute stride cuts inside ``bfix_cuts`` (preserving endpoints)."""
        return tuple(self.bfix_cuts[::2])


ASIA_BFIX_HUB_WINDOWS: dict[str, BfixHubWindow] = {
    # ── UTC+9 (Tokyo / Seoul: 09:00-12:00 local = T090..T120 JST) ───────────
    "USDJPY": BfixHubWindow(
        pair="USDJPY",
        hub_name="Tokyo",
        timezone="Asia/Tokyo",
        utc_offset_hours=9.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC9_CUTS,
        primary_cut="T100",  # 10:00 JST (immediately post 09:55 Tokyo Nakane)
        fwd_prefix="JPY",
        roll_prefix="JPY",
        is_ndf=False,
        available_roll_tenors=("ON", "TN", "SN"),
        available_fwd_tenors=("1W", "2W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=100.0,
    ),
    "USDKRW": BfixHubWindow(
        pair="USDKRW",
        hub_name="Seoul",
        timezone="Asia/Seoul",
        utc_offset_hours=9.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC9_CUTS,
        primary_cut="T100",  # 10:00 KST
        fwd_prefix="KWN",
        roll_prefix=None,  # Bloomberg publishes NO BFIX ON/TN/SN for KRW/KWN
        is_ndf=True,
        available_roll_tenors=(),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=1.0,
    ),
    # ── UTC+8 (HK / SG / CNH / TWD / MYR / PHP: 09:00-12:00 local = T100..T130 JST) ─
    "USDCNH": BfixHubWindow(
        pair="USDCNH",
        hub_name="Hong Kong / CNH",
        timezone="Asia/Hong_Kong",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",  # 10:00 HKT
        fwd_prefix="CNH",
        roll_prefix="CNH",
        is_ndf=False,
        available_roll_tenors=("ON", "TN", "SN"),
        available_fwd_tenors=("1W", "2W", "1M", "2M", "3M", "6M", "12M"),
        extra_verified_cuts=("T090",),  # 09:00 JST / 08:00 HKT explicit cut override
        quote_pip_scale=10000.0,
    ),
    "USDHKD": BfixHubWindow(
        pair="USDHKD",
        hub_name="Hong Kong",
        timezone="Asia/Hong_Kong",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",  # 10:00 HKT
        fwd_prefix="HKD",
        roll_prefix="HKD",
        is_ndf=False,
        available_roll_tenors=("ON", "TN", "SN"),
        available_fwd_tenors=("1W", "2W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=10000.0,
    ),
    "USDSGD": BfixHubWindow(
        pair="USDSGD",
        hub_name="Singapore",
        timezone="Asia/Singapore",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",  # 10:00 SGT
        fwd_prefix="SGD",
        roll_prefix="SGD",
        is_ndf=False,
        available_roll_tenors=("ON", "TN", "SN"),
        available_fwd_tenors=("1W", "2W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=10000.0,
    ),
    "USDTWD": BfixHubWindow(
        pair="USDTWD",
        hub_name="Taipei",
        timezone="Asia/Taipei",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",  # 10:00 TWT
        fwd_prefix="NTN",
        roll_prefix=None,  # Bloomberg publishes NO BFIX ON/TN/SN for TWD/NTN
        is_ndf=True,
        available_roll_tenors=(),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M"),
        quote_pip_scale=1.0,  # NTN1M quotes directly in TWD (e.g. -0.034)
    ),
    "USDMYR": BfixHubWindow(
        pair="USDMYR",
        hub_name="Kuala Lumpur",
        timezone="Asia/Kuala_Lumpur",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",  # 10:00 MYT
        fwd_prefix="MRN",
        roll_prefix="MYR",  # Onshore MYRON/MYRTN/MYRSN; offshore NDF pillars use MRN
        is_ndf=True,
        available_roll_tenors=("ON", "TN", "SN"),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=10000.0,
        roll_is_onshore_basis=True,
    ),
    "USDPHP": BfixHubWindow(
        pair="USDPHP",
        hub_name="Manila",
        timezone="Asia/Manila",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",  # 10:00 PHT
        fwd_prefix="PPN",
        roll_prefix="PHP",  # Onshore PHPON/PHPTN; offshore NDF pillars use PPN
        is_ndf=True,
        available_roll_tenors=("ON", "TN"),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=1.0,  # PPN1M / PHPTN quote directly in PHP (e.g. 0.115 / 0.0048)
        roll_is_onshore_basis=True,
    ),
    # ── UTC+7 (Bangkok / Jakarta: 09:00-12:00 local = T110..T140 JST) ───────
    "USDTHB": BfixHubWindow(
        pair="USDTHB",
        hub_name="Bangkok",
        timezone="Asia/Bangkok",
        utc_offset_hours=7.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC7_CUTS,
        primary_cut="T120",  # 10:00 ICT
        fwd_prefix="THB",
        roll_prefix="THB",
        is_ndf=False,
        available_roll_tenors=("ON", "TN", "SN"),
        available_fwd_tenors=("1W", "2W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=100.0,
    ),
    "USDIDR": BfixHubWindow(
        pair="USDIDR",
        hub_name="Jakarta",
        timezone="Asia/Jakarta",
        utc_offset_hours=7.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC7_CUTS,
        primary_cut="T120",  # 10:00 WIB
        fwd_prefix="IHN",
        roll_prefix=None,  # Bloomberg publishes NO BFIX ON/TN/SN for IDR/IHN
        is_ndf=True,
        available_roll_tenors=(),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=1.0,
    ),
    # ── UTC+5:30 (Mumbai: 09:00-12:00 local = T123..T153 JST) ───────────────
    "USDINR": BfixHubWindow(
        pair="USDINR",
        hub_name="Mumbai",
        timezone="Asia/Kolkata",
        utc_offset_hours=5.5,
        local_window="09:00-12:00",
        bfix_cuts=_UTC530_CUTS,
        primary_cut="T133",  # 10:00 IST
        fwd_prefix="IRN",
        roll_prefix=None,  # Bloomberg publishes NO BFIX ON/TN/SN for INR/IRN
        is_ndf=True,
        available_roll_tenors=(),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=100.0,  # IRN1M quotes in paisa (1/100 INR)
    ),
}

# Supplementary onshore metadata (outside the 11-pair ASIA_BFIX_UNIVERSE)
_AUX_HUB_WINDOWS: dict[str, BfixHubWindow] = {
    "USDCNY": BfixHubWindow(
        pair="USDCNY",
        hub_name="Shanghai (Onshore)",
        timezone="Asia/Shanghai",
        utc_offset_hours=8.0,
        local_window="09:00-12:00",
        bfix_cuts=_UTC8_CUTS,
        primary_cut="T110",
        fwd_prefix="CCN",
        roll_prefix=None,
        is_ndf=True,
        available_roll_tenors=(),
        available_fwd_tenors=("1W", "1M", "2M", "3M", "6M", "12M"),
        quote_pip_scale=10000.0,
    ),
}


def normalize_pair(pair: str) -> str:
    """Normalize pair inputs such as ``'USD/CNH'`` or ``'USDCNH Curncy'`` to ``'USDCNH'``."""
    raw = str(pair or "").strip().upper()
    if raw.endswith(" CURNCY"):
        raw = raw[: -len(" CURNCY")].strip()
    token = raw.split()[0] if raw else ""
    clean = re.sub(r"[^A-Z]", "", token)
    if len(clean) == 3 and clean != "USD":
        return f"USD{clean}"
    return clean


def is_explicit_bfix_cut(close_cut: str | None) -> bool:
    """Return True iff ``close_cut`` is a valid Bloomberg BFIX cut code (e.g. ``'T090'``, ``'T123'``)."""
    if close_cut is None:
        return False
    return bool(_BFIX_CUT_RE.match(str(close_cut).strip().upper()))


def get_bfix_hub_window(pair: str) -> BfixHubWindow:
    """Return the :class:`BfixHubWindow` metadata for ``pair`` (raises ``KeyError`` if unknown)."""
    clean = normalize_pair(pair)
    if clean in ASIA_BFIX_HUB_WINDOWS:
        return ASIA_BFIX_HUB_WINDOWS[clean]
    if clean in _AUX_HUB_WINDOWS:
        return _AUX_HUB_WINDOWS[clean]
    raise KeyError(
        f"Unsupported BFIX hub pair: {pair!r}. "
        f"Supported Asia universe: {', '.join(ASIA_BFIX_UNIVERSE)}."
    )


def resolve_bfix_cuts(pair: str, close_cut: str | None = "ASIA_TN_WINDOW") -> tuple[str, ...]:
    """Resolve the ordered Bloomberg BFIX ``Txxx`` cuts to query for ``pair``.

    - Explicit cut code (e.g. ``"T090"``, ``"T100"``, ``"T123"``) -> ``(cut,)``
    - ``"ASIA_TN_WINDOW"``, ``"ASIA_CLOSE"``, or ``None`` -> hub's 09:00-12:00 local cuts
    - ``"BGN"`` / ``"DAILY_CLOSE"`` / ``"GENERIC"`` -> ``()`` (generic daily close mode)
    """
    hub = get_bfix_hub_window(pair)
    if close_cut is None or str(close_cut).strip() == "":
        return hub.bfix_cuts
    cut_u = str(close_cut).strip().upper()
    if cut_u in ("ASIA_TN_WINDOW", "ASIA_CLOSE"):
        return hub.bfix_cuts
    if cut_u in ("BGN", "DAILY_CLOSE", "GENERIC"):
        return ()
    if is_explicit_bfix_cut(cut_u):
        return (cut_u,)
    raise ValueError(
        f"Unsupported close_cut={close_cut!r}. Expected 'ASIA_TN_WINDOW', 'ASIA_CLOSE', "
        "'BGN', or a valid Bloomberg BFIX code such as 'T090', 'T100', 'T123'."
    )


def build_bfix_spot_ticker(pair: str, cut: str) -> str:
    """Return canonical Bloomberg BFIX spot ticker (e.g. ``'USDCNH T090 Curncy'``)."""
    clean = normalize_pair(pair)
    cut_u = str(cut).strip().upper()
    if not is_explicit_bfix_cut(cut_u):
        raise ValueError(f"Invalid Bloomberg BFIX cut code: {cut!r}")
    return f"{clean} {cut_u} Curncy"


def build_bfix_outright_ticker(pair: str, tenor: str, cut: str) -> str:
    """Return Bloomberg BFIX NDF/forward **outright** ticker (``{prefix}+{tenor} {cut} Curncy``)."""
    hub = get_bfix_hub_window(pair)
    tenor_u = str(tenor).strip().upper()
    cut_u = str(cut).strip().upper()
    if not is_explicit_bfix_cut(cut_u):
        raise ValueError(f"Invalid Bloomberg BFIX cut code: {cut!r}")
    return f"{hub.fwd_prefix}+{tenor_u} {cut_u} Curncy"


def build_bfix_fwd_tickers(
    pair: str,
    tenor: str,
    cut: str,
    *,
    include_outright: bool = False,
) -> list[str]:
    """Return Bloomberg BFIX swap-point tickers for ``(pair, tenor, cut)``.

    For NDFs, ``{prefix}{tenor} {cut} Curncy`` (no ``+``) quotes **points**, while
    ``{prefix}+{tenor} {cut} Curncy`` quotes **outrights**. Outright tickers are
    excluded by default so swap-point engines never mix outrights with points.
    For roll tenors (``ON``, ``TN``, ``SN``), uses ``hub.roll_prefix`` (e.g. onshore
    ``MYR``/``PHP`` where Bloomberg publishes ``MYRTN``/``PHPTN``) and returns ``[]``
    for NDF pairs lacking Bloomberg BFIX short-end rolls (``KRW``, ``TWD``, ``INR``, ``IDR``).
    """
    hub = get_bfix_hub_window(pair)
    tenor_u = str(tenor).strip().upper()
    cut_u = str(cut).strip().upper()
    if not is_explicit_bfix_cut(cut_u):
        raise ValueError(f"Invalid Bloomberg BFIX cut code: {cut!r}")

    if tenor_u in BFIX_ROLL_TENORS:
        if not hub.roll_prefix:
            return []
        if hub.available_roll_tenors and tenor_u not in hub.available_roll_tenors:
            return []
        return [f"{hub.roll_prefix}{tenor_u} {cut_u} Curncy"]

    tickers = [f"{hub.fwd_prefix}{tenor_u} {cut_u} Curncy"]
    if include_outright:
        tickers.append(f"{hub.fwd_prefix}+{tenor_u} {cut_u} Curncy")
    return tickers


def aggregate_bfix_window_series(
    cut_series_map: Mapping[str, pd.Series],
    window_agg: str = "median",
    primary_cut: str | None = None,
) -> tuple[pd.Series, pd.Series, str | None]:
    """Aggregate multiple timestamp-matched BFIX cut series across a rolling window.

    Returns
    -------
    tuple[pd.Series, pd.Series, str | None]
        ``(aggregated_series, dispersion_series, active_cut_used)`` where
        ``dispersion_series`` is the per-date cross-cut range ``max - min`` in
        native quote units (pips/points for swap points; FX rate for spot).
    """
    agg_mode = str(window_agg or "median").strip().lower()
    if agg_mode not in _VALID_WINDOW_AGGS:
        raise ValueError(
            f"Unsupported window_agg={window_agg!r}. Expected one of {sorted(_VALID_WINDOW_AGGS)}."
        )

    cleaned: dict[str, pd.Series] = {}
    for cut, ser in cut_series_map.items():
        if ser is None:
            continue
        s = pd.to_numeric(ser, errors="coerce").dropna()
        if s.empty:
            continue
        s = s.copy()
        s.index = pd.to_datetime(s.index)
        s = s[~s.index.duplicated(keep="last")].sort_index()
        cleaned[str(cut).strip().upper()] = s

    if not cleaned:
        empty = pd.Series(dtype=float)
        return empty, empty.copy(), None

    cuts = list(cleaned.keys())
    panel = pd.DataFrame(cleaned).sort_index()
    dispersion = (panel.max(axis=1) - panel.min(axis=1)).fillna(0.0).astype(float)

    if len(cuts) == 1:
        only_cut = cuts[0]
        return panel[only_cut].dropna().astype(float), dispersion.reindex(panel[only_cut].dropna().index), only_cut

    if agg_mode == "primary":
        pref = str(primary_cut).strip().upper() if primary_cut else None
        chosen = pref if (pref and pref in cleaned) else cuts[len(cuts) // 2]
        out = panel[chosen].dropna().astype(float)
        return out, dispersion.reindex(out.index).fillna(0.0), chosen

    if agg_mode == "mean":
        out = panel.mean(axis=1, skipna=True).dropna().astype(float)
        return out, dispersion.reindex(out.index).fillna(0.0), f"MEAN({','.join(cuts)})"

    out = panel.median(axis=1, skipna=True).dropna().astype(float)
    return out, dispersion.reindex(out.index).fillna(0.0), f"MEDIAN({','.join(cuts)})"


def build_verified_ingestion_tickers(
    pairs: Sequence[str] | None = None,
    *,
    hourly_only: bool = False,
    include_extra_cuts: bool = True,
    roll_tenors: Sequence[str] = ("ON", "TN", "SN"),
    fwd_tenors: Sequence[str] = BFIX_FORWARD_TENORS,
) -> dict[str, list[str]]:
    """Return ``{pair: [verified BFIX Bloomberg tickers]}`` for batched canonical ingestion."""
    target_pairs = [normalize_pair(p) for p in (pairs if pairs is not None else ASIA_BFIX_UNIVERSE)]
    out: dict[str, list[str]] = {}
    for pair in target_pairs:
        hub = get_bfix_hub_window(pair)
        cuts: list[str] = list(hub.hourly_cuts if hourly_only else hub.bfix_cuts)
        if include_extra_cuts:
            for ec in hub.extra_verified_cuts:
                if ec not in cuts:
                    cuts.insert(0, ec)
        tickers: list[str] = []
        for cut in cuts:
            tickers.append(build_bfix_spot_ticker(pair, cut))
            for rt in roll_tenors:
                rt_u = str(rt).strip().upper()
                if rt_u in hub.available_roll_tenors:
                    tickers.extend(build_bfix_fwd_tickers(pair, rt_u, cut))
            for ft in fwd_tenors:
                ft_u = str(ft).strip().upper()
                if ft_u in hub.available_fwd_tenors:
                    tickers.extend(build_bfix_fwd_tickers(pair, ft_u, cut))
        out[pair] = list(dict.fromkeys(tickers))
    return out


_LONDON_PRIMARY_CUT_PAIRS: frozenset[str] = frozenset({
    "EURUSD", "GBPUSD", "USDCHF", "EURGBP", "EURCHF",
    "EURJPY", "GBPJPY", "GBPCHF", "EURCNH",
})

_VERIFIED_UI_BFIX_CUT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ACTIVE_WINDOW", "Auto Active Window (09:00–12:00 Local BFIX)"),
    ("BGN", "EOD / BGN (NY 17:00 Close)"),
    ("T090", "T090 — Tokyo 09:00 / HKT 08:00 (e.g. CNHTN T090)"),
    ("T093", "T093 — Tokyo 09:30 / HKT 08:30"),
    ("T100", "T100 — Tokyo 10:00 / HKT 09:00 (JPY Primary)"),
    ("T103", "T103 — Tokyo 10:30 / HKT 09:30"),
    ("T110", "T110 — Tokyo 11:00 / HKT 10:00 (CNH/HKD/SGD Primary)"),
    ("T113", "T113 — Tokyo 11:30 / HKT 10:30"),
    ("T120", "T120 — Tokyo 12:00 / HKT 11:00 (THB Primary)"),
    ("T123", "T123 — Tokyo 12:30 / HKT 11:30"),
    ("T130", "T130 — Tokyo 13:00 / HKT 12:00"),
    ("T133", "T133 — Tokyo 13:30 / Mumbai 10:00 (INR Primary)"),
    ("T140", "T140 — Tokyo 14:00 / BKK 12:00"),
    ("L080", "L080 — London 08:00"),
    ("L100", "L100 — London 10:00 (EUR Primary)"),
    ("L120", "L120 — London 12:00"),
    ("L160", "L160 — London 16:00 (WM Close)"),
)


def get_bfix_cut_dropdown_options() -> list[dict[str, str]]:
    """Return Dash Select/Dropdown options for live-verified Bloomberg BFIX cuts (no Nxxx)."""
    return [{"label": label, "value": value} for value, label in _VERIFIED_UI_BFIX_CUT_OPTIONS]


def resolve_ui_bfix_cut(pair: str, selected_cut: str | None) -> tuple[str | None, bool]:
    """Map a UI BFIX cut choice to ``(bfix_cut, use_asia_tn_window)`` without raising."""
    if selected_cut is None:
        return None, False
    cut_u = str(selected_cut).strip().upper()
    if cut_u in ("", "BGN", "DAILY_CLOSE", "GENERIC"):
        return None, False
    clean = normalize_pair(pair)
    if cut_u in ("ACTIVE_WINDOW", "ASIA_TN_WINDOW", "ASIA_CLOSE"):
        if clean in ASIA_BFIX_HUB_WINDOWS or clean in _AUX_HUB_WINDOWS:
            return None, True
        if clean in _LONDON_PRIMARY_CUT_PAIRS:
            return "L100", False
        return None, False
    if is_explicit_bfix_cut(cut_u):
        return cut_u, False
    return None, False


def format_bfix_ref_cut_label(
    provenance: Mapping[str, Any] | None,
    *,
    requested_cut: str | None = None,
    use_asia_tn_window: bool = False,
    window_agg: str = "median",
) -> str:
    """Format a concise human-readable reference cut label from BFIX provenance."""
    prov = dict(provenance or {})
    src = str(prov.get("close_cut_source") or "daily_close_proxy")
    active = prov.get("active_cut_used") or prov.get("bfix_cut_used")
    loaded = tuple(prov.get("bfix_cuts_loaded") or ())
    local_win = prov.get("local_window") or "09:00–12:00"
    agg_lbl = str(prov.get("window_agg") or window_agg or "median").strip().title()
    roll_tkr = prov.get("roll_ticker_used")

    if src == "explicit_bfix_cut" and active:
        return f"{active} ({roll_tkr})" if roll_tkr else f"BFIX {active}"
    if src in ("explicit_bfix_window", "explicit_asia_close") and loaded:
        span = loaded[0] if len(loaded) == 1 else f"{loaded[0]}..{loaded[-1]}"
        return f"{local_win} Local {agg_lbl} ({span})"
    if active and is_explicit_bfix_cut(str(active)):
        return f"BFIX {active}"
    if requested_cut and str(requested_cut).strip().upper() not in ("", "BGN", "DAILY_CLOSE", "GENERIC"):
        return f"BGN (NY EOD — fallback from {str(requested_cut).strip().upper()})"
    if use_asia_tn_window:
        return "BGN (NY EOD — active window fallback)"
    return "BGN (NY EOD)"


__all__ = [
    "ASIA_BFIX_HUB_WINDOWS",
    "ASIA_BFIX_UNIVERSE",
    "ASIA_DELIVERABLE_PAIRS",
    "ASIA_NDF_PAIRS",
    "BFIX_FORWARD_TENORS",
    "BFIX_ROLL_TENORS",
    "BfixHubWindow",
    "aggregate_bfix_window_series",
    "build_bfix_fwd_tickers",
    "build_bfix_outright_ticker",
    "build_bfix_spot_ticker",
    "build_verified_ingestion_tickers",
    "format_bfix_ref_cut_label",
    "get_bfix_cut_dropdown_options",
    "get_bfix_hub_window",
    "is_explicit_bfix_cut",
    "normalize_pair",
    "resolve_bfix_cuts",
    "resolve_ui_bfix_cut",
]
