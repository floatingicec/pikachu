# Currency Basket Engine & Cross Valuation Methodology

## Overview
The Currency Basket Engine (`src/analytics/engines/currency_basket_engine.py`) and Basket Hub (`/cfets`) provide an institutional-grade framework for multi-currency trade-weighted basket tracking, forward curve pricing, implied carry analysis, and synthetic cross-rate trade structuring.

The engine supports official benchmarks and custom user-defined baskets:
1. **CFETS RMB Index** (Anchor: `CNY` / `USDCNH`, 24 constituents)
2. **SGD NEER** (Anchor: `SGD` / `USDSGD`, MAS policy proxy basket)
3. **THB NEER** (Anchor: `THB` / `USDTHB`, Bank of Thailand trade-weighted proxy)
4. **TWD NEER** (Anchor: `TWD` / `USDTWD`, CBC export competitiveness proxy)
5. **Custom Baskets** (User-defined anchors and constituent weightings via `src/data/basket_manager.py`)

---

## Mathematical Foundations

### 1. Anchor-Relative FX Cross Triangulation
For a basket with anchor currency $A$ and constituent currency $j$, the synthetic cross rate $X_{A/j}(t)$ represents the value of anchor currency $A$ in terms of constituent $j$:

$$X_{A/j}(t) = \frac{S_{A/\text{USD}}(t)}{S_{j/\text{USD}}(t)}$$

Where $S_{c/\text{USD}}$ is the price of currency $c$ expressed in USD per foreign currency unit:
- **USD-Quoted Currency Pairs** (where quote is $\text{USD}/c$, such as `USDSGD`, `USDTHB`, `USDCNH`, `USDTWD`, `USDJPY`):
  $$S_{c/\text{USD}} = \frac{1}{\text{USD}c}$$
  Therefore, the cross rate $X_{A/j}$ simplifies to:
  $$X_{A/j} = A\text{USD} \times \text{USD}j$$
  *Example (THB Basket)*:
  $$\text{THB/SGD} = \text{THBUSD} \times \text{USDSGD} = \frac{\text{USDSGD}}{\text{USDTHB}}$$
- **Base-Quoted Currency Pairs** (where quote is $c/\text{USD}$, such as `EURUSD`, `GBPUSD`, `AUDUSD`, `NZDUSD`):
  $$X_{A/j} = \frac{A\text{USD}}{j\text{USD}}$$
  *Example (THB Basket)*:
  $$\text{THB/EUR} = \frac{\text{THBUSD}}{\text{EURUSD}}$$
- **USD Constituent**:
  When constituent $j = \text{USD}$, the cross is the direct anchor outright:
  $$X_{A/\text{USD}} = A\text{USD} = \frac{1}{\text{USD}A}$$

---

### 2. Exponential Trade-Weighted Currency Basket Index
The basket index level $\text{Basket}_A(t)$ is computed using the geometric exponential weighting convention:

$$\text{Basket}_A(t) = 100.0 \times \exp\left( \sum_{j=1}^{N} w_j \ln\left( \frac{X_{A/j}(t)}{X_{A/j}(t_0)} \right) \right)$$

Where:
- $w_j$ is the normalized trade weight of constituent $j$ (such that $\sum_{j=1}^N w_j = 1$).
- $t_0$ is the base normalization date (e.g., official base period or rolling horizon origin).
- $X_{A/j}(t_0)$ is the base reference cross rate.

---

### 3. Forward Term Structure & Carry Derivation
The forward valuation of the basket across tenors $T \in \{1\text{M}, 3\text{M}, 6\text{M}, 12\text{M}\}$ models the projected forward drift of each constituent cross rate under Covered Interest Parity (CIP):

$$\text{Ratio}_j(T) = \frac{F_{A/j}(T)}{S_{A/j}(0)} = \frac{F_{A/\text{USD}}(T) / F_{j/\text{USD}}(T)}{S_{A/\text{USD}}(0) / S_{j/\text{USD}}(0)} = \left( \frac{F_{A/\text{USD}}(T)}{S_{A/\text{USD}}(0)} \right) \div \left( \frac{F_{j/\text{USD}}(T)}{S_{j/\text{USD}}(0)} \right)$$

$$\text{Basket}_A(T) = \text{Basket}_A(0) \times \exp\left( \sum_{j=1}^{N} w_j \ln\left( \text{Ratio}_j(T) \right) \right)$$

Key Forward Metrics:
1. **Forward Level**: Projected basket index level at forward maturity $T$.
2. **Forward Points (pips)**:
   $$\text{Forward Points} = (\text{Basket}_A(T) - 100.0) \times 100.0$$
3. **Implied Annualized Carry**:
   $$\text{Carry p.a. (\%)} = \frac{\ln(\text{Basket}_A(T) / 100.0)}{T_{\text{years}}} \times 100.0\%$$

---

### 4. Synthetic Interbank Outright Hedging & Trade Structuring
Institutional FX desks cannot execute non-standard exotic crosses (e.g. `THB/SGD` or `TWD/KRW`) directly with deep liquidity. Therefore, the engine decomposes each constituent cross into its underlying liquid interbank outright legs:

- **Peer $j \neq \text{USD}$**:
  - Synthetic Cross: `Anchor/j` (e.g. `THB/SGD`)
  - Direct Formula: `f"{anchor}USD * USD{j}"` (e.g. `THBUSD * USDSGD`)
  - Interbank Outright Legs: Structured as two liquid legs:
    `USD/{anchor} & USD/{j} {tenor} Outrights`
- **Peer $j = \text{USD}$**:
  - Direct Outright: `USD/{anchor} {tenor} Outright`
  - Eliminates artificial `USD/USD` legs.

---

## User Interface & Dashboard Visualizations (`/cfets`)

1. **Basket Configuration & Selector**:
   - Supports switching between CFETS, SGD NEER, THB NEER, TWD NEER, and custom baskets.
   - Independent base date picker and rolling horizon lookback controls.
2. **Constituent FX Cross Performance Chart**:
   - Plots each constituent as an anchor-relative synthetic cross return ($X_{A/j}(t)$ normalized to cumulative % return over the horizon).
   - Tooltips show the exact triangulation formula (e.g. `THB/SGD | Formula: THBUSD * USDSGD`).
3. **Forward Curve & Trade Generator**:
   - Interactive forward curve plot showing forward points and annualized carry across tenors.
   - Constituent hedge table displaying **Cross Pair** (with formula subtext), **Weight**, **Hedge Action**, and **Interbank Outright Legs**.

---

## Governance, Data Access & Testing
- **DAO Policy**: Queries `unified_dao.market.history` with `policy=AccessPolicy.ANALYSIS`.
- **Zero-Mock Policy**: Rejects synthetic fallbacks; missing minor currencies are handled via dynamic weight re-normalization.
- **Unit Tests**:
  - `tests/analytics/test_currency_basket_engine.py`:
    - `test_custom_basket_weights_and_normalization`
    - `test_independent_base_dates_for_each_basket`
    - `test_fetch_basket_forward_curve_with_dynamic_tenors`
    - `test_trade_idea_hedges_synthesize_cross_pairs`
    - `test_all_baskets_forward_curve_calculation`
