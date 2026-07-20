# BNP MarFA Universe — DataHub Integration Design

**Date:** 2026-07-01
**Status:** Draft
**Author:** AI-generated

## 1. Motivation

The BNP Paribas MarFA™ (Market Factor Analysis) Macro report tracks ~300+ assets across FX, Rates, Equities, Commodities, and Credit using PCA-based z-score signals. Integrating this universe into the Pikachu DataHub enables:

- Quant strategies to use the same asset universe as the BNP report
- Cross-asset coverage validation against a top-tier sell-side framework
- Computed instruments (curve spreads, butterflies, real yields, FX crosses) derived from existing data rather than new Bloomberg subscriptions

## 2. Design Overview

Two-layer architecture:

| Layer | What | Source |
|-------|------|--------|
| **Raw tickers** | Bloomberg/Wind tickers for individual instruments | `instrument_master.json` additions |
| **Computed instruments** | Derived via arithmetic or curve bootstrapper | `ComputedInstrumentRegistry` |

A new `bnp_marfa_universe.json` config maps BNP's taxonomy to both layers, making any instrument addressable by BNP's name.

## 3. ComputedInstrumentRegistry

**File:** `src/data/computed_registry.py`

### 3.1 Data Model

```python
@dataclass
class ComputedDef:
    output_name: str
    description: str
    type: Literal["curve_spread", "butterfly", "ticker_spread", "cross_rate", "ratio"]
    asset_class: str
    bnp_category: str
    unit: str  # "bp", "%", "ratio"
    # Curve-based fields
    currency: Optional[str] = None
    tenor1: Optional[str] = None  # curve_spread
    tenor2: Optional[str] = None
    tenor_short: Optional[str] = None  # butterfly
    tenor_mid: Optional[str] = None
    tenor_long: Optional[str] = None
    # Ticker/cross/ratio fields
    formula: Optional[str] = None  # "${TICKER} +/- ${TICKER}"
```

### 3.2 Config File

**File:** `config/data/computed_instruments.json`

Three computation modes:

#### Mode A: `curve_spread` / `butterfly` (via Curve Bootstrapper)
```json
{
  "US 2s10s": {
    "type": "curve_spread",
    "currency": "USD",
    "tenor1": "2Y",
    "tenor2": "10Y",
    "asset_class": "Rates",
    "bnp_category": "Curves",
    "unit": "bp"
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
  }
}
```

Evaluation: calls `rv_analyzer.build_all_curves(ccy_list=[ccy])`, extracts zero rates for tenors, applies formula.

#### Mode B: `ticker_spread` (via DataHub arithmetic)
```json
{
  "US 10y Real Yield": {
    "type": "ticker_spread",
    "formula": "${USGG10YR Index} - ${USGGBE10 Index}",
    "asset_class": "Rates",
    "bnp_category": "Real Yields",
    "unit": "bp"
  },
  "US 2y ASW": {
    "type": "ticker_spread",
    "formula": "${USGG2YR Index} - ${USOSFR2 Curncy}",
    "asset_class": "Rates",
    "bnp_category": "ASW",
    "unit": "bp"
  }
}
```

> **Note:** ASW here is a yield-vs-swap approximation (govt yield minus swap rate). True asset swap spread involves bond price-to-par conversion. This matches BNP's reported ASW methodology, which uses the same approximation. For precise ASW, see `src/pricing/bond_rv.py:compute_asw()`.


#### Mode C: `cross_rate` (via FX spot division)
```json
{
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
  },
  "Gold/Silver Ratio": {
    "type": "cross_rate",
    "formula": "${XAU Curncy} / ${XAG Curncy}",
    "asset_class": "Commodities",
    "bnp_category": "Precious Metals"
  }
}
```

### 3.3 Resolution Logic

```python
class ComputedRegistry:
    def __init__(self, defs_path="config/data/computed_instruments.json"):
        self._defs: Dict[str, ComputedDef] = load_json(defs_path)

    def resolve(self, name: str, hub, curve_set=None) -> pd.Series:
        defn = self._defs[name]
        if defn.type in ("curve_spread", "butterfly"):
            return self._resolve_curve(defn, curve_set)
        else:
            return self._resolve_ticker(defn, hub)

    def resolve_bulk(self, names: List[str], ...) -> Dict[str, pd.Series]:
        """Batch resolve multiple computed instruments."""
```

## 4. Raw Ticker Additions

**File:** `json/instrument_master.json` — add ~60 new entries across three tiers.

### Tier 1: Non-US Government Yields & Breakevens (~21)

| Instrument | Bloomberg | Asset Class |
|-----------|-----------|-------------|
| Canada 2Y Govt | `GCAN2YR Index` | Global Sovereign Rates |
| Canada 10Y Govt | `GCAN10YR Index` | Global Sovereign Rates |
| Japan 2Y Govt | `GJGB2 Index` | Global Sovereign Rates |
| Japan 10Y Govt | `GJGB10 Index` | Global Sovereign Rates |
| Australia 2Y Govt | `GACGB2 Index` | Global Sovereign Rates |
| Australia 10Y Govt | `GACGB10 Index` | Global Sovereign Rates |
| Switzerland 10Y Govt | `GSWISS10 Index` | Global Sovereign Rates |
| UK 2Y Govt | `GUKG2 Index` | Global Sovereign Rates |
| UK 10Y Govt | `GUKG10 Index` | Global Sovereign Rates |
| Spain 10Y Govt | `GSPG10YR Index` | Global Sovereign Rates |
| France 2Y Govt | `GFRN2 Index` | Global Sovereign Rates |
| France 10Y Govt | `GFRN10 Index` | Global Sovereign Rates |
| Germany 2Y Govt | `GDBR2 Index` | Global Sovereign Rates |
| Germany 10Y Govt | `GDBR10 Index` | Global Sovereign Rates |
| Italy 10Y Govt | `GBTPGR10 Index` | Global Sovereign Rates |
| Sweden 2Y Govt | `GSGB2YR Index` | Global Sovereign Rates |
| Sweden 10Y Govt | `GSGB10YR Index` | Global Sovereign Rates |
| Germany 10Y BE | `GDBE10 Index` | US Rates & Spreads |
| UK 10Y BE | `GUKBE10 Index` | US Rates & Spreads |
| EUR 5y5y Fwd BE | `EUSYFWD Index` | US Rates & Spreads |
| GBP 5y5y Fwd BE | `GBSYFWD Index` | US Rates & Spreads |
| USD 5y5y Fwd BE | `USSYFWD Index` | US Rates & Spreads |

### Tier 2: MSCI Indices & Missing Major Indices (~28)

**MSCI Country/Regional:**
| Instrument | Bloomberg | Asset Class |
|-----------|-----------|-------------|
| MSCI World | `MXWO Index` | Asia Equities |
| MSCI USA | `MXUS Index` | US Equity Sectors |
| MSCI Japan | `MXJP Index` | Asia Equities |
| MSCI EM | `MXEF Index` | Asia Equities |
| MSCI Switzerland | `MXCH Index` | European Equities |
| MSCI Korea | `MXKR Index` | Asia Equities |
| MSCI Europe | `MXEU Index` | European Equities |
| MSCI Australia | `MXAU Index` | Asia Equities |
| MSCI Taiwan | `MXTW Index` | Asia Equities |
| MSCI Mexico | `MXMX Index` | LatAm |
| MSCI Brazil | `MXBR Index` | LatAm |
| MSCI Canada | `MXCA Index` | European Equities |
| MSCI India | `MXIN Index` | Asia Equities |
| MSCI Norway | `MXNO Index` | European Equities |
| MSCI HK | `MXHK Index` | Asia Equities |
| MSCI South Africa | `MXZA Index` | LatAm & EMEA FX |
| MSCI China | `MXCN Index` | Asia Equities |
| MSCI New Zealand | `MXNZ Index` | Asia Equities |
| MSCI Sweden | `MXSE Index` | European Equities |

**Missing Major Indices:**
| Instrument | Bloomberg | Asset Class |
|-----------|-----------|-------------|
| CSI 300 Index | `SHSZ300 Index` | Asia Equities |
| CSI 500 Index | `SHSZ500 Index` | Asia Equities |
| CSI 1000 Index | `SHSZ1000 Index` | Asia Equities |
| FTSE 250 | `MCX Index` | European Equities |
| KOSPI 200 | `KO200 Index` | Asia Equities |
| Euro Stoxx | `SXXP Index` | European Equities |
| TOPIX | `TPX Index` | Asia Equities |
| OSEBX (Norway) | `OSEBX Index` | European Equities |
| FTSE/JSE Africa Top40 | `JTOP40 Index` | LatAm & EMEA FX |

### Tier 3: Equity Sub-Sectors & Style Factors (~42)

**US S&P 500 Sub-Sectors (15):**
| Instrument | Bloomberg | Notes |
|-----------|-----------|-------|
| US Airlines | `S5AIRL Index` | |
| US Regional Banks | `S5RBAX Index` | |
| US Banks | `S5BANK Index` | |
| US Industrials | `S5INDU Index` | |
| US Homebuilders | `S5HOME Index` | |
| US Materials | `S5MATR Index` | |
| US Retail | `S5RETL Index` | |
| US Cons Staples | `S5CNST Index` | |
| US Biotech | `S5BIOT Index` | |
| US Health Care | `S5HLTH Index` | |
| US Financials | `S5FINL Index` | |
| US Utilities | `S5UTIL Index` | |
| US Semiconductors | `S5SEMI Index` | |
| US Energy | `S5ENRS Index` | |
| US Technology | `S5INFT Index` | |

For remaining US sectors (Cons Discretionary, Communication, Oil&Gas, Metals&Mining, Real Estate, Software, etc.), use equivalent S5 tickers.

**EU Stoxx 600 Sub-Sectors (10):**
| Instrument | Bloomberg | Notes |
|-----------|-----------|-------|
| EU Travel & Leisure | `SXTP Index` | |
| EU Food & Beverage | `SX3P Index` | |
| EU Real Estate | `SX86P Index` | |
| EU HealthCare | `SXDP Index` | |
| EU Banks | `SX7P Index` | |
| EU Insurance | `SXIP Index` | |
| EU Construction | `SXOP Index` | |
| EU Chemicals | `SX4P Index` | |
| EU Industrials | `SXNP Index` | |
| EU Technology | `SX8P Index` | |

**Style Factors — MSCI Factor Indices (17):**
| Instrument | Bloomberg | Notes |
|-----------|-----------|-------|
| EU Quality | `MSXXQLTY Index` | or `M7EUQL` |
| EU Value | `MSXXVALU Index` | |
| EU Momentum | `MSXXMOME Index` | |
| EU Min Vol | `MSXXMIVO Index` | |
| EU Growth | `MSXXGROW Index` | |
| US Value | `MSUSVAT Index` | |
| US Min Vol | `MSUSMIVO Index` | |
| US Momentum | `MSUSMOMT Index` | |
| US Quality | `MSUSQLTY Index` | |
| US Growth | `MSUSGRW Index` | |
| World Value | `MSWOVAL Index` | |
| World Min Vol | `MSWOMIVO Index` | |
| World Momentum | `MSWOMOME Index` | |
| World Quality | `MSWOQLTY Index` | |
| World Growth | `MSWOGRW Index` | |
| Stoxx Europe Mid Cap | `SMCP Index` | |
| Stoxx Europe Small Cap | `SCXP Index` | |

Note: MSCI style factor ticker conventions may vary by Bloomberg data subscription. Verify actual tickers during implementation.

### Credit OAS Indices (7)

| Instrument | Bloomberg | Notes |
|-----------|-----------|-------|
| UK IG OAS | `I07447US Index` | Barclays UK IG OAS |
| US HY OAS | `I38220US Index` | Barclays US HY OAS |
| EZ HY OAS | `I08476US Index` | Barclays EZ HY OAS |
| EZ IG OAS | `I08474US Index` | Barclays EZ IG OAS |
| Japan IG OAS | `I03967US Index` | Barclays Japan IG OAS |
| US IG OAS | `I05678US Index` | Barclays US IG OAS |
| EM Credit OAS | `I13871US Index` | Barclays EM OAS |

## 5. BNP MarFA Universe Config

**File:** `config/data/bnp_marfa_universe.json`

Structure follows the BNP report's table of contents sections. Each entry has:

```json
{
  "FX": {
    "_order": 1,
    "G10": {
      "_order": 1,
      "_description": "G10 FX spot rates and crosses",
      "EURNOK": { "type": "ticker", "ref": "EURNOK Curncy", "asset_class": "G10 FX" },
      "EURSEK": { "type": "ticker", "ref": "EURSEK Curncy", "asset_class": "G10 FX" },
      "EURPLN": { "type": "computed", "ref": "EURPLN" },
      "EURAUD": { "type": "computed", "ref": "EURAUD" },
      ...
    },
    "CEEMEA": { ... },
    "LATAM": { ... },
    "APAC": { ... }
  },
  "Rates": {
    "Yields": { ... },
    "Real Yields": { ... },
    "Curves": { ... },
    "Butterflies": { ... },
    "Breakevens": { ... },
    "ASW": { ... },
    "Spreads": { ... }
  },
  "Equities": {
    "Major Indices": { ... },
    "MSCI": { ... },
    "US Sectors": { ... },
    "EU Sectors": { ... },
    "Asia DM": { ... },
    "Style Factors": { ... }
  },
  "Commodities": {
    "Energy": { ... },
    "Base Metals": { ... },
    "Precious Metals": { ... }
  },
  "Credit": {
    "OAS": { ... }
  }
}
```

Three entry types:
- `type: "ticker"` — references a Bloomberg ticker in `instrument_master.json`
- `type: "computed"` — references a `ComputedDef` in the registry
- `type: "section"` — sub-header with no instrument data

## 6. BnpMarfaUniverse Class

**File:** `src/data/bnp_marfa.py`

```python
class BnpMarfaUniverse:
    def __init__(self, registry: ComputedRegistry, config_path: str = None):
        self.registry = registry
        self._config = load_json(config_path or "config/data/bnp_marfa_universe.json")

    def sections(self) -> List[str]:
        """Returns ['FX', 'Rates', 'Equities', 'Commodities', 'Credit']"""

    def categories(self, section: str) -> List[str]:
        """Returns ['G10', 'CEEMEA', ...] for section 'FX'"""

    def instruments(self, section: str, category: str) -> List[Dict]:
        """Returns all instrument defs in a category"""

    def get(self, name: str, hub, curve_set=None) -> pd.Series:
        """Resolve any instrument by BNP name, whether ticker or computed"""

    def get_section(self, section: str, hub, ...) -> pd.DataFrame:
        """Fetch all instruments in a section as a DataFrame"""

    def to_markdown(self) -> str:
        """Generate a summary table matching BNP's format for comparison"""
```

## 7. Integration with DataHub

**File:** `src/data/s_data_hub.py` — single addition:

```python
class DataHub:
    def __init__(self):
        ...
        self._registry = ComputedRegistry()
        self._marfa = None  # lazy init

    @property
    def marfa(self) -> "BnpMarfaUniverse":
        if self._marfa is None:
            from src.data.bnp_marfa import BnpMarfaUniverse
            self._marfa = BnpMarfaUniverse(self._registry)
        return self._marfa

    def get_computed(self, name: str, **kwargs) -> pd.Series:
        """Resolve a computed instrument by its registry name."""
        return self._registry.resolve(name, self, **kwargs)

    def get_computed_bulk(self, names: List[str], **kwargs) -> Dict[str, pd.Series]:
        return self._registry.resolve_bulk(names, self, **kwargs)
```

## 8. Existing Universe Updates

**File:** `json/universes.json` — add:

```json
{
  "BNP MarFA": {
    "FX": "...",
    "Rates": "...",
    ...
  }
}
```

## 9. Files Summary

| File | Action |
|------|--------|
| `src/data/computed_registry.py` | **Create** — Registry class + ComputedDef |
| `config/data/computed_instruments.json` | **Create** — ~60 computed instrument definitions |
| `config/data/bnp_marfa_universe.json` | **Create** — Full taxonomy |
| `src/data/bnp_marfa.py` | **Create** — BnpMarfaUniverse class |
| `json/instrument_master.json` | **Modify** — Add ~60 raw tickers |
| `json/universes.json` | **Modify** — Add BNP MarFA universe |
| `src/data/s_data_hub.py` | **Modify** — Add `get_computed()` and `.marfa` property |

## 10. Out of Scope (Explicitly Excluded)

- Japan sub-sector indices (21 granular Topix sectors)
- Very niche US sub-industries (Solar Energy, Silver/Gold Miners sub-sub-sectors)
- Asia EM sector indices
- Any instrument that requires new Bloomberg data subscriptions beyond what's already active
- Live BNP report ingestion/parsing (the universe is curated manually once)
- Duplication of the BNP z-score model (the signals are the report's IP; we track the instruments only)

## 11. Future Considerations

- If Bloomberg subscriptions for OAS/breakevens/etc. are unavailable, fall back to ETF-based proxies (HYG/LQD for credit spreads, TIP for real yields)
- The `bnp_marfa_universe.json` can be versioned to track BNP methodology changes over time
- Computed instruments can be cached in the riskv database for performance
