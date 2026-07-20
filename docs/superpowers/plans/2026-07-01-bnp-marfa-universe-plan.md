# MARFA-Derived DataHub Curve/Object Coverage Plan

## Progress Update - 2026-07-02

Direction corrected: there should be no standalone `BNP MarFA` universe, no `BnpMarfaUniverse` class, and no `config/data/bnp_marfa_universe.json`. MARFA is only a source document for identifying missing instruments. The output should be normal DataHub coverage:

- Raw tickers are assigned to existing or generic flat universes in `json/universes.json`.
- Derived instruments live in `config/data/computed_instruments.json` as curve spreads, butterflies, ticker spreads, cross rates, ratios, or future generic computed object types.
- DataHub exposes these through `DataHub.get_computed()` / `get_computed_bulk()`, not through a `.marfa` accessor.

Completed in the current pass:

- Added MARFA-derived curve and butterfly objects to `config/data/computed_instruments.json`; computed registry now has 91 objects.
- Removed the standalone MARFA universe config and query layer.
- Removed `DataHub.marfa` and `_marfa` state.
- Reworked `json/universes.json` so all universe values are flat ticker lists and formerly MARFA-only tickers are distributed into generic buckets such as `Global Rates`, `Global Breakevens`, `MSCI Equity Indices`, `US Equity Sectors`, `EU Equity Sectors`, `Equity Style Factors`, and `Global Credit`.
- Added `USSW2 Curncy`, `USSW5 Curncy`, and `USSW10 Curncy` to `json/instrument_master.json` for ASW formulas.
- Corrected credit OAS computed formulas to use the DataHub-registered OAS tickers (`I07447US`, `I38220US`, `I08476US`, `I08474US`, `I03967US`, `I05678US`, `I13871US`) rather than unregistered `LP/LF/LU/JPEG` alternatives.
- Fixed ticker-spread bp scaling in `src/data/computed_registry.py`: yield/spread tickers quoted in percentage points now convert to bp with `* 100`, while curve-set zero rates keep their existing percent-to-bp path.
- Added tests to enforce no standalone MARFA universe/file/API and to verify formula tickers are registered in `instrument_master` and present in flat universes.

Verification so far:

- Formula-reference audit: `missing_refs []`.
- `json/universes.json`: 22 flat universes, all values are lists.
- `config/data/computed_instruments.json`: 91 computed objects.
- Grep confirms no runtime `BnpMarfa`, `bnp_marfa_universe`, `DataHub.marfa`, or `BNP MarFA` universe hooks remain. Remaining `BNP MarFA source` text is descriptive metadata inside computed object descriptions.

Open verification:

- Re-run the focused pytest file after the latest mapping changes; the previous full run hit a shell timeout, while the formula-reference audit completed cleanly.
- If Bloomberg/live data access is available, spot-check that the ASW swap tickers (`USSW2/5/10 Curncy`) and the OAS tickers resolve in the live DataHub path.
- Decide whether to rename `tests/data/test_bnp_marfa_universe.py` to a neutral name such as `test_computed_registry_marfa_source.py`; the test now asserts that no MARFA universe exists.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Extend the DataHub to cover the useful instruments identified from the BNP MARFA source (raw tickers + computed curve/spread/butterfly objects) without creating a MARFA-specific universe or API.

**Architecture:** Two-layer system: (1) `ComputedRegistry` resolves formula/curve-based derived instruments, (2) normal flat DataHub universes and `instrument_master.json` entries provide underlying raw ticker membership and validation.

**Tech Stack:** Python 3.10+, pandas, NumPy, existing DataHub + rv_analyzer curve bootstrapper

---

## Task 1: Create ComputedInstrumentRegistry

**Files:**
- `src/data/computed_registry.py` (create)
- `config/data/computed_instruments.json` (create)

**Interfaces:**

```python
@dataclass
class ComputedDef:
    output_name: str
    description: str
    type: Literal["curve_spread", "butterfly", "ticker_spread", "cross_rate", "ratio"]
    asset_class: str
    bnp_category: str
    unit: str
    currency: str | None = None
    tenor1: str | None = None
    tenor2: str | None = None
    tenor_short: str | None = None
    tenor_mid: str | None = None
    tenor_long: str | None = None
    formula: str | None = None

class ComputedRegistry:
    def __init__(self, defs_path: str = "config/data/computed_instruments.json"): ...
    @property
    def names(self) -> list[str]: ...
    @property
    def by_type(self, t: str) -> dict[str, ComputedDef]: ...
    def get(self, name: str) -> ComputedDef: ...
    def resolve(self, name: str, hub, curve_set=None) -> pd.Series: ...
    def resolve_bulk(self, names: list[str], hub, curve_set=None) -> dict[str, pd.Series]: ...
```

**Steps:**

### Step 1.1: Create `src/data/computed_registry.py`

```python
"""
computed_registry.py — Central registry for derived/computed instruments.

Three computation modes:
- curve_spread / butterfly: via rv_analyzer curve bootstrapper (zero rates)
- ticker_spread / cross_rate / ratio: via DataHub ticker arithmetic
"""
from __future__ import annotations
import json
from dataclasses import dataclass, field
from typing import Literal, Optional
import pandas as pd


@dataclass
class ComputedDef:
    output_name: str = ""
    description: str = ""
    type: Literal["curve_spread", "butterfly", "ticker_spread", "cross_rate", "ratio"] = "ticker_spread"
    asset_class: str = ""
    bnp_category: str = ""
    unit: str = ""
    currency: Optional[str] = None
    tenor1: Optional[str] = None
    tenor2: Optional[str] = None
    tenor_short: Optional[str] = None
    tenor_mid: Optional[str] = None
    tenor_long: Optional[str] = None
    formula: Optional[str] = None


def _eval_formula(formula: str, data: dict[str, pd.Series]) -> pd.Series:
    """Evaluate a formula string like '${TICKER1} - ${TICKER2}' against a data dict."""
    import re
    def _replace(m):
        key = m.group(1)
        if key not in data:
            raise KeyError(f"Ticker '{key}' not found in data for formula evaluation")
        return f"data['{key}']"
    expr = re.sub(r'\$\{([^}]+)\}', _replace, formula)
    return eval(expr)


class ComputedRegistry:
    """Registry of computed instrument definitions with resolution logic."""

    def __init__(self, defs_path: str = "config/data/computed_instruments.json"):
        self._defs: dict[str, ComputedDef] = {}
        self._defs_path = defs_path
        self._load()

    def _load(self):
        try:
            with open(self._defs_path) as f:
                raw = json.load(f)
        except FileNotFoundError:
            raw = {}
        for name, cfg in raw.items():
            self._defs[name] = ComputedDef(output_name=name, **cfg)

    @property
    def names(self) -> list[str]:
        return list(self._defs.keys())

    def by_type(self, t: str) -> dict[str, ComputedDef]:
        return {n: d for n, d in self._defs.items() if d.type == t}

    def get(self, name: str) -> ComputedDef:
        if name not in self._defs:
            raise KeyError(f"Unknown computed instrument: {name}")
        return self._defs[name]

    def resolve(self, name: str, hub=None, curve_set=None) -> pd.Series:
        d = self.get(name)
        if d.type in ("curve_spread", "butterfly"):
            return self._resolve_curve(d, curve_set)
        return self._resolve_ticker(d, hub)

    def resolve_bulk(self, names: list[str], hub=None, curve_set=None) -> dict[str, pd.Series]:
        return {n: self.resolve(n, hub, curve_set) for n in names}

    def _resolve_curve(self, d: ComputedDef, curve_set) -> pd.Series:
        if curve_set is None:
            from src.risk.rv_analyzer import build_all_curves
            curve_set = build_all_curves(ccy_list=[d.currency])
        curve = curve_set.curves.get(d.currency)
        if curve is None:
            raise ValueError(f"Currency '{d.currency}' not found in curve set")
        if d.type == "curve_spread":
            r1 = curve.get_zero_rate_tenor(d.tenor1) / 100
            r2 = curve.get_zero_rate_tenor(d.tenor2) / 100
            result = r2 - r1
            return pd.Series(result * 10000, index=[curve_set.val_date])  # bp
        elif d.type == "butterfly":
            rs = curve.get_zero_rate_tenor(d.tenor_short) / 100
            rm = curve.get_zero_rate_tenor(d.tenor_mid) / 100
            rl = curve.get_zero_rate_tenor(d.tenor_long) / 100
            result = (rs + rl) / 2 - rm
            return pd.Series(result * 10000, index=[curve_set.val_date])
        raise ValueError(f"Unknown curve type: {d.type}")

    def _resolve_ticker(self, d: ComputedDef, hub) -> pd.Series:
        import re
        tickers = list(set(re.findall(r'\$\{([^}]+)\}', d.formula or "")))
        data = {}
        if hub is not None:
            df = hub.get_bulk(tickers)
            for t in tickers:
                data[t] = df[t] if t in df.columns else pd.Series(dtype=float)
        result = _eval_formula(d.formula or "", data)
        if d.unit == "bp":
            return result * 10000
        return result
```

### Step 1.2: Create `config/data/computed_instruments.json`

Write the full config with all ~60 computed instruments. Structure:

```json
{
  "US 2s10s": {
    "type": "curve_spread",
    "currency": "USD",
    "tenor1": "2Y",
    "tenor2": "10Y",
    "asset_class": "Rates",
    "bnp_category": "Curves",
    "unit": "bp",
    "description": "US 2Y-10Y Treasury curve slope"
  },
  "US 2s5s10s Butterfly": {
    "type": "butterfly",
    "currency": "USD",
    "tenor_short": "2Y",
    "tenor_mid": "5Y",
    "tenor_long": "10Y",
    "asset_class": "Rates",
    "bnp_category": "Butterflies",
    "unit": "bp"
  },
  "US 10y Real Yield": {
    "type": "ticker_spread",
    "formula": "${USGG10YR Index} - ${USGGBE10 Index}",
    "asset_class": "Rates",
    "bnp_category": "Real Yields",
    "unit": "bp"
  },
  "EURPLN": {
    "type": "cross_rate",
    "formula": "${EURUSD Curncy} * ${USDPLN Curncy}",
    "asset_class": "FX",
    "bnp_category": "CEEMEA"
  },
  "EURAUD": {
    "type": "cross_rate",
    "formula": "${EURUSD Curncy} / ${AUDUSD Curncy}",
    "asset_class": "FX",
    "bnp_category": "G10"
  }
}
```

Include ALL computed instruments from this list:

**Curve spreads (12):** US 2s10s, US 2s5s, US 5s30s, US 10s30s, US 30s50s, DE 2s10s, DE 5s30s, UK 2s10s, UK 5s30s, JP 2s10s, JP 5s30s, CA 2s10s

**Butterflies (8):** US 2s5s10s, US 5s10s30s, DE 2s5s10s, DE 5s10s30s, UK 2s5s10s, UK 5s10s30s, JP 2s5s10s, JP 5s10s30s

**Cross rates (7):** EURPLN, EURCZK, EURRON, EURHUF, EURAUD, AUDJPY, EURGBP (verify EURGBP is already a ticker; if so, skip)

**Real yields (6):** US 10y Real Yield, DE 10y Real Yield, UK 10y Real Yield, USD 5y5y Real Yield, EUR 5y5y Real Yield, GBP 5y5y Real Yield

**Benchmark spreads (7):** Bono-Bund, UST-Bund, OAT-Bund, BTP-Schatz, BTP-Bund, BTP-Bono, UST-Bobl

**ASW spreads (6):** US 2y ASW, US 5y ASW, US 10y ASW, Bobl ASW, Schatz ASW, Bund ASW

**Inflation/BE (5):** EUR 5y5y Inflation, USD 5y5y Inflation, GBP 5y5y Inflation, UK 10y BE, Germany 10y BE

**Credit OAS (7):** UK IG OAS, US HY OAS, EZ HY OAS, EZ IG OAS, Japan IG OAS, US IG OAS, EM Credit OAS

**HY-IG spread (1):** HY-IG Spread (US HY - US IG ETF return)

**Commodity ratios (3):** Gold/Silver Ratio, Brent/WTI Spread, Platinum/Palladium Ratio

---

## Task 2: Create BNP MarFA Universe

**Files:**
- `config/data/bnp_marfa_universe.json` (create)
- `src/data/bnp_marfa.py` (create)

**Steps:**

### Step 2.1: Create `config/data/bnp_marfa_universe.json`

This is the master taxonomy config. Structure described in the spec (section 5). Data to include:

- FX → G10 (16 entries), CEEMEA (7), LATAM (5), APAC (9)
- Rates → Yields (30), Real Yields (6), Curves (12), Butterflies (8), Breakevens (5), ASW (6), Spreads (7)
- Equities → Major Indices (30), MSCI (19), US Sectors (25), EU Sectors (20), Asia DM (21), Asia EM (8), Style Factors (17)
- Commodities → Energy (5), Base Metals (4), Precious Metals (4)
- Credit → OAS (7)

Each entry has: `{"type": "ticker"|"computed", "ref": "...", "asset_class": "..."}`.

### Step 2.2: Create `src/data/bnp_marfa.py`

```python
"""bnp_marfa.py — BNP MarFA universe query layer over DataHub + ComputedRegistry."""

from __future__ import annotations
import json
from typing import Optional
import pandas as pd


class BnpMarfaUniverse:
    """Taxonomy-driven access to all BNP MarFA instruments."""

    def __init__(self, registry, config_path: str = "config/data/bnp_marfa_universe.json"):
        self.registry = registry
        self._marfa_config = {}
        try:
            with open(config_path) as f:
                self._marfa_config = json.load(f)
        except FileNotFoundError:
            pass
        self._build_index()

    def _build_index(self):
        """Build flat name -> (section, category, entry) lookup."""
        self._index: dict[str, tuple[str, str, dict]] = {}
        for section, cats in self._marfa_config.items():
            if section.startswith("_"):
                continue
            for cat_name, cat_data in cats.items():
                if cat_name.startswith("_"):
                    continue
                for entry in cat_data.get("instruments", []):
                    name = entry.get("name") or entry.get("ref", "")
                    if name:
                        self._index[name] = (section, cat_name, entry)

    @property
    def sections(self) -> list[str]:
        return [k for k in self._marfa_config if not k.startswith("_")]

    def categories(self, section: str) -> list[str]:
        cat_dict = self._marfa_config.get(section, {})
        return [k for k in cat_dict if not k.startswith("_")]

    def instruments(self, section: str, category: str) -> list[dict]:
        cat = self._marfa_config.get(section, {}).get(category, {})
        return cat.get("instruments", [])

    def get(self, name: str, hub=None, curve_set=None) -> pd.Series:
        if name not in self._index:
            raise KeyError(f"Unknown BNP MarFA instrument: {name}")
        _, _, entry = self._index[name]
        typ = entry.get("type", "ticker")
        ref = entry.get("ref", name)
        if typ == "computed":
            return self.registry.resolve(ref, hub, curve_set)
        else:
            if hub is None:
                raise ValueError("hub required for ticker-type instruments")
            return hub.get(ref)

    def get_section(self, section: str, hub=None, curve_set=None) -> dict[str, pd.Series]:
        result = {}
        for cat_name in self.categories(section):
            for entry in self.instruments(section, cat_name):
                name = entry.get("name") or entry.get("ref", "")
                try:
                    result[name] = self.get(name, hub, curve_set)
                except Exception as e:
                    result[name] = pd.Series(dtype=float, name=name)
        return result
```

---

## Task 3: Add Tier 1 Raw Tickers to instrument_master.json

**File:** `json/instrument_master.json`

Add 21 entries for non-US government yields and breakevens:

- Canada 2Y/10Y Govt → `GCAN2YR Index`, `GCAN10YR Index` / Global Sovereign Rates
- Japan 2Y/10Y Govt → `GJGB2 Index`, `GJGB10 Index` / Global Sovereign Rates
- Australia 2Y/10Y Govt → `GACGB2 Index`, `GACGB10 Index` / Global Sovereign Rates
- Switzerland 10Y Govt → `GSWISS10 Index` / Global Sovereign Rates
- UK 2Y/10Y Govt → `GUKG2 Index`, `GUKG10 Index` / Global Sovereign Rates
- Spain 10Y Govt → `GSPG10YR Index` / Global Sovereign Rates
- France 2Y/10Y Govt → `GFRN2 Index`, `GFRN10 Index` / Global Sovereign Rates
- Germany 2Y/10Y Govt → `GDBR2 Index`, `GDBR10 Index` / Global Sovereign Rates
- Italy 10Y Govt → `GBTPGR10 Index` / Global Sovereign Rates
- Sweden 2Y/10Y Govt → `GSGB2YR Index`, `GSGB10YR Index` / Global Sovereign Rates
- Germany 10Y BE → `GDBE10 Index` / US Rates & Spreads
- UK 10Y BE → `GUKBE10 Index` / US Rates & Spreads
- EUR 5y5y Fwd BE → `EUSYFWD Index` / US Rates & Spreads
- GBP 5y5y Fwd BE → `GBSYFWD Index` / US Rates & Spreads
- USD 5y5y Fwd BE → `USSYFWD Index` / US Rates & Spreads

Each entry follows the existing JSON format:
```json
"Canada 2Y Govt": {
    "name": "Canada 2Y Govt",
    "asset_class": "Global Sovereign Rates",
    "bloomberg": "GCAN2YR Index",
    "wind": null
}
```

---

## Task 4: Add Tier 2 Raw Tickers to instrument_master.json

**File:** `json/instrument_master.json`

Add 28 entries: 19 MSCI indices + 9 missing major indices.

MSCI country/regional indices (Bloomberg: `MX?? Index` convention):
MSCI World, USA, Japan, EM, Switzerland, Korea, Europe, Australia, Taiwan, Mexico, Brazil, Canada, India, Norway, HK, South Africa, China, New Zealand, Sweden

Major indices: CSI 300 (`SHSZ300 Index`), CSI 500 (`SHSZ500 Index`), CSI 1000 (`SHSZ1000 Index`), FTSE 250 (`MCX Index`), KOSPI 200 (`KO200 Index`), Euro Stoxx (`SXXP Index`), TOPIX (`TPX Index`), OSEBX (`OSEBX Index`), FTSE/JSE Africa Top40 (`JTOP40 Index`)

Asset class assignments:
- CSI indices → Asia Equities
- FTSE 250 → European Equities
- KOSPI 200 → Asia Equities
- Euro Stoxx → European Equities
- TOPIX → Asia Equities
- OSEBX → European Equities
- FTSE/JSE Top40 → LatAm & EMEA FX

---

## Task 5: Add Tier 3 Raw Tickers to instrument_master.json

**File:** `json/instrument_master.json`

Add ~42 entries: 15 US S&P 500 sub-sectors, 10 EU Stoxx 600 sub-sectors, 17 MSCI style factors.

### US Sub-Sectors (asset class: US Equity Sectors)
`S5AIRL Index` (Airlines), `S5RBAX Index` (Regional Banks), `S5BANK Index` (Banks), `S5INDU Index` (Industrials), `S5HOME Index` (Homebuilders), `S5MATR Index` (Materials), `S5RETL Index` (Retail), `S5CNST Index` (Cons Staples), `S5BIOT Index` (Biotech), `S5HLTH Index` (Health Care), `S5FINL Index` (Financials), `S5UTIL Index` (Utilities), `S5SEMI Index` (Semiconductors), `S5ENRS Index` (Energy), `S5INFT Index` (Technology)

### EU Sub-Sectors (asset class: European Equities)
`SXTP Index` (Travel), `SX3P Index` (Food & Beverage), `SX86P Index` (Real Estate), `SXDP Index` (HealthCare), `SX7P Index` (Banks), `SXIP Index` (Insurance), `SXOP Index` (Construction), `SX4P Index` (Chemicals), `SXNP Index` (Industrials), `SX8P Index` (Technology)

### Style Factors (asset class: US Equity Sectors or European Equities as appropriate)
MSCI style factor tickers (verify conventions during implementation):
- EU Quality, EU Value, EU Momentum, EU Min Vol, EU Growth
- US Value, US Min Vol, US Momentum, US Quality, US Growth
- World Value, World Min Vol, World Momentum, World Quality, World Growth
- Stoxx Europe Mid Cap, Stoxx Europe Small Cap

### Credit OAS (asset class: Global Credit)
7 OAS indices as listed in the spec section 5.

---

## Task 6: Add BNP MarFA Universe to universes.json

**File:** `json/universes.json`

Add a new universe entry:

```json
"BNP MarFA": {
    "FX G10": ["EURUSD Curncy", "GBPUSD Curncy", ...],
    "FX CEEMEA": ["USDPLN Curncy", "USDCZK Curncy", ...],
    "FX LATAM": ["USDBRL Curncy", "USDMXN Curncy", ...],
    "FX APAC": ["USDCNH Curncy", "USDKRW Curncy", ...],
    "Rates Yields": ["USGG2YR Index", "USGG10YR Index", ...],
    "Rates Real Yields": [],  # computed
    "Rates Curves": [],  # computed
    ... etc
}
```

Note: For entries that are computed (not raw tickers), leave the array empty or use a comment string `"#computed: US 2s10s"` — these are resolved via the registry, not universes.json.

---

## Task 7: Modify DataHub (s_data_hub.py)

**File:** `src/data/s_data_hub.py`

Add two features:

### Step 7.1: Add computed instrument resolution

```python
class DataHub:
    def __init__(self):
        ...
        self._registry = None  # lazy import to avoid circular deps
    
    @property
    def registry(self):
        if self._registry is None:
            from src.data.computed_registry import ComputedRegistry
            self._registry = ComputedRegistry()
        return self._registry
    
    def get_computed(self, name: str, **kwargs) -> pd.Series:
        return self.registry.resolve(name, self, **kwargs)
    
    def get_computed_bulk(self, names: list[str], **kwargs) -> dict[str, pd.Series]:
        return self.registry.resolve_bulk(names, self, **kwargs)
```

### Step 7.2: Add MarFA property

```python
from src.data.bnp_marfa import BnpMarfaUniverse  # at top

class DataHub:
    ...
    @property
    def marfa(self) -> BnpMarfaUniverse:
        if not hasattr(self, '_marfa') or self._marfa is None:
            self._marfa = BnpMarfaUniverse(self.registry)
        return self._marfa
```

---

## Task 8: Write Tests

**File:** `tests/test_computed_registry.py` (create)

Test cases:

```python
def test_computed_registry_loads():
    r = ComputedRegistry("config/data/computed_instruments.json")
    assert len(r.names) > 50  # ~60 computed instruments expected
    assert "US 2s10s" in r.names
    assert "US 2s5s10s Butterfly" in r.names

def test_ticker_formula_evaluation():
    import pandas as pd
    data = {
        "USGG10YR Index": pd.Series([4.5, 4.6]),
        "USGG2YR Index": pd.Series([4.0, 4.1]),
    }
    result = _eval_formula("${USGG10YR Index} - ${USGG2YR Index}", data)
    assert abs(result.iloc[0] - 0.5) < 0.001

def test_bnp_marfa_universe_loads():
    r = ComputedRegistry("config/data/computed_instruments.json")
    u = BnpMarfaUniverse(r, "config/data/bnp_marfa_universe.json")
    assert "FX" in u.sections
    assert len(u.instruments("FX", "G10")) > 5

def test_instrument_master_has_new_tiers():
    import json
    with open("json/instrument_master.json") as f:
        master = json.load(f)
    # Check Tier 1
    assert "Canada 2Y Govt" in master
    assert "Japan 10Y Govt" in master
    # Check Tier 2
    assert "MSCI World" in master
    assert "CSI 300 Index" in master
    # Check Tier 3
    assert "US Airlines" in master or "S5AIRL" in master
```

---

## Task 9: Verification

1. Run tests: `python -m pytest tests/test_computed_registry.py -v`
2. Verify instrument_master.json is valid JSON: `python -c "import json; json.load(open('json/instrument_master.json'))"`
3. Quick integration smoke test:
```python
from src.data.computed_registry import ComputedRegistry
from src.data.bnp_marfa import BnpMarfaUniverse

r = ComputedRegistry()
u = BnpMarfaUniverse(r)
print(f"Sections: {u.sections}")
print(f"G10 FX instruments: {len(u.instruments('FX', 'G10'))}")
print(f"Computed instrument count: {len(r.names)}")
```
4. Verify universes.json is valid JSON
5. Verify s_data_hub.py imports without errors

---

## Execution Handoff

Choose execution mode:

1. **Subagent-Driven (recommended)** — one subagent per task, parallel execution where possible
2. **Inline Execution** — execute all tasks in this session sequentially
