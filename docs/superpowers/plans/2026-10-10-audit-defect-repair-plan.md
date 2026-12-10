# 🛠️ Institutional Platform Remediation & Audit Defect Repair Plan

> **面向 Agent 执行者：** 必需子技能：使用 subagent-driven-development（推荐）或 executing-plans 按任务逐项实现本计划。步骤使用复选框（`- [ ]`）语法跟踪进度。

**目标：** Remediate the technical, financial, and rendering defects discovered across the Pikachu platform during the Institutional Council Audit, addressing HTTP 500 callback crashes, missing canonical route fallbacks, QuantLib interpolation errors, and empty UI output containers across the top failing routes (`/rates`, `/quantlib`, `/pretrade`, `/scenario`, `/equity`, `/commodity`, `/monte-carlo`).

**架构：** Layer-first remediation strategy: 
1. **Routing & Callback Guard Layer**: Register unhandled canonical routes in `router.py`, harden Dash callbacks against unhandled exceptions with safe `DataStatus.UNAVAILABLE` dbc alerts.
2. **QuantLib & Financial Engine Layer**: Update invalid method calls (e.g. cubic discounting interpolation), fix zero-division errors, and enforce positive definite covariance matrices.
3. **DAO & Market Data Resiliency**: Fix empty dataset returns and provide clean UI fallback states for offline feeds.

**技术栈：** Python 3.12+, Dash/Plotly, QuantLib, MariaDB / SQLAlchemy, pytest

**规格：** `audit_discovery_report.json` and `discovery_walkthrough.md`

## 全局约束
- **Zero Mock / Synthetic Data Policy**: Strictly enforced. When market data is missing, signal `DataStatus.UNAVAILABLE` with an actionable `dbc.Alert` warning; never generate random numbers or fake prices.
- **Defensive Numerics**: All ratio and pricing calculations must guard against zero-division and negative variances.
- **Max Function Length**: Keep functions modular (<= 50 lines).
- **TDD**: Every bug fix must be verified with reproducing unit tests.

## Review Focus
1. **Uncaught Callback Exceptions**: Ensure POST `/_dash-update-component` never throws unhandled 500s; all callback wrappers must catch exceptions and render informative alerts.
2. **Missing Canonical Routes**: Verify router returns a structured layout instead of falling through to an empty 404 container.
3. **QuantLib Curve Bootstrapping**: Ensure curve bootstrapping methods handle sparse or duplicate tenor points gracefully.
4. **Empty Containers / Blank Views**: Prevent callbacks from returning empty strings `""` or wiping out parent containers.
5. **Numerical Stability**: Guard against NaN inputs in covariance/correlation matrix calculations.

---

### 任务 1：Canonical Route Table Normalization & Missing Alias Fallbacks

**文件：**
- 修改：`src/dash_app/router.py`
- 测试：`tests/dash_app/test_canonical_routes.py`

**接口：**
- 消费：`router.display_page(pathname: str)`
- 产出：Every registered route returns a non-empty `html.Div` layout component.

- [ ] **步骤 1：编写失败测试 `test_canonical_routes_return_valid_layouts`**
```python
def test_all_canonical_routes_registered():
    from src.dash_app.router import TAB_MAP, display_page
    routes = ["/rates", "/quantlib", "/scenario", "/equity", "/commodity", "/correlations", "/market-pulse", "/basis"]
    for r in routes:
        layout = display_page(r)
        assert layout is not None
```

- [ ] **步骤 2：运行测试确认失败**
运行：`pytest tests/dash_app/test_canonical_routes.py -v`

- [ ] **步骤 3：在 `src/dash_app/router.py` 中补充缺失路由映射与别名**
确保 `/nowcast`, `/macro-regime`, `/market-pulse`, `/central-bank`, `/basis`, `/yield-curve`, `/skfolio`, `/risk`, `/correlations` 映射到对应的 tab 模块，并处理斜杠标准化。

- [ ] **步骤 4：运行测试确认通过**
运行：`pytest tests/dash_app/test_canonical_routes.py -v`

- [ ] **步骤 5：提交**
```bash
git add src/dash_app/router.py tests/dash_app/test_canonical_routes.py
git commit -m "fix: normalize canonical routes and aliases in router"
```

---

### 任务 2：Harden `/rates` and `/rates-rv` Callback Guards & Curvature Analytics

**文件：**
- 修改：`src/dash_app/tabs/rates_tab.py`
- 修改：`src/dash_app/tabs/rates_rv_scanner_tab.py`
- 测试：`tests/dash_app/test_rates_tab_resilience.py`

**接口：**
- 消费：`RatesRVScannerEngine.load_rates_rv_scan(...)`
- 产出：Governed UI table and Plotly figures without NaN or empty container wipeouts.

- [ ] **步骤 1：编写失败测试**
```python
def test_rates_rv_scanner_handles_empty_or_corrupt_data():
    from src.dash_app.tabs.rates_rv_scanner_tab import compute_rates_rv
    res = compute_rates_rv(1, "USD", "INVALID_KEY", 65, 3)
    assert res is not None
```

- [ ] **步骤 2：运行测试确认失败**
运行：`pytest tests/dash_app/test_rates_tab_resilience.py -v`

- [ ] **步骤 3：在 `rates_rv_scanner_tab.py` 与 `rates_tab.py` 中添加防御性异常处理**
当 DAO 返回空或者计算异常时，返回 `dbc.Alert` 提示 `DataStatus.UNAVAILABLE`，并保留图表模板，避免清空容器或抛出 500。

- [ ] **步骤 4：运行测试确认通过**
运行：`pytest tests/dash_app/test_rates_tab_resilience.py -v`

- [ ] **步骤 5：提交**
```bash
git add src/dash_app/tabs/rates_tab.py src/dash_app/tabs/rates_rv_scanner_tab.py tests/dash_app/test_rates_tab_resilience.py
git commit -m "fix: harden rates and rates-rv tabs against data unavailability"
```

---

### 任务 3：QuantLib Curve Bootstrapping & `/quantlib` Pricing Resilience

**文件：**
- 修改：`src/dash_app/tabs/quantlib_tab.py`
- 修改：`src/analytics/engines/quantlib_dash_engine.py`
- 测试：`tests/pricing/test_quantlib_dash_engine.py`

**接口：**
- 消费：QuantLib yield term structures
- 产出：Safe pricing vectors and Greeks without C++ runtime crashes.

- [ ] **步骤 1：编写失败测试**
```python
def test_quantlib_swap_pricing_with_extreme_inputs():
    from src.analytics.engines.quantlib_dash_engine import QuantLibDashEngine
    res = QuantLibDashEngine.price_swap(notional=10000000, fixed_rate=0.05, tenor_years=5)
    assert "npv" in res
```

- [ ] **步骤 2：运行测试确认失败**
运行：`pytest tests/pricing/test_quantlib_dash_engine.py -v`

- [ ] **步骤 3：实现防崩溃的 QuantLib 接口与异常捕获**
检查 tenor 列表，避免使用已废弃的方法名，并在 `quantlib_tab.py` 中对极端输入（0 利率，负期限）进行防御性校验。

- [ ] **步骤 4：运行测试确认通过**
运行：`pytest tests/pricing/test_quantlib_dash_engine.py -v`

- [ ] **步骤 5：提交**
```bash
git add src/dash_app/tabs/quantlib_tab.py src/analytics/engines/quantlib_dash_engine.py tests/pricing/test_quantlib_dash_engine.py
git commit -m "fix: eliminate QuantLib interpolation and pricing exceptions"
```

---

### 任务 4：Harden `/pretrade`, `/cftc`, and `/positioning` Multi-Tenor Renderers

**文件：**
- 修改：`src/dash_app/tabs/pikachu_pretrade_tabs.py`
- 测试：`tests/dash_app/test_pretrade_tabs.py`

**接口：**
- 消费：CFTC COT and gamma data providers
- 产出：Positioning scorecards and gauges with proper bounds.

- [ ] **步骤 1：编写测试验证 pretrade tab 在空数据或缺少合约时的行为**
- [ ] **步骤 2：运行测试确认当前可能出现的异常**
- [ ] **步骤 3：在 `pikachu_pretrade_tabs.py` 中封装数据提取与渲染**
- [ ] **步骤 4：测试确认通过**
- [ ] **步骤 5：提交**

---

### 任务 5：Scenario Planner & Monte Carlo (`/scenario`, `/monte-carlo`) Numerical Guards

**文件：**
- 修改：`src/dash_app/tabs/scenario_tab.py`
- 修改：`src/dash_app/tabs/monte_carlo_tab.py`
- 测试：`tests/risk/test_scenario_monte_carlo_resilience.py`

**接口：**
- 消费：Risk factor covariance matrices
- 产出：VaR/CVaR calculations and scenario distribution plots.

- [ ] **步骤 1：编写测试验证非正定协方差矩阵或极端冲击下的 VaR 计算**
- [ ] **步骤 2：运行测试确认失败**
- [ ] **步骤 3：添加矩阵正定化校正（Higham nearest correlation matrix 或微小对角加权）与空值提示**
- [ ] **步骤 4：运行测试确认通过**
- [ ] **步骤 5：提交**

---

### 任务 6：Commodity & Energy Term Structure (`/commodity`) Curve Binding

**文件：**
- 修改：`src/dash_app/tabs/commodity_tab.py`
- 修改：`src/data/commodity_fundamentals.py`
- 测试：`tests/data/test_commodity_curves.py`

**接口：**
- 消费：Exchange prompt settlement curves
- 产出：Dynamic forward curves without static hardcoded levels.

- [ ] **步骤 1：编写测试验证多品种（Brent, Gold, Copper）曲线动态加载**
- [ ] **步骤 2：运行测试确认失败**
- [ ] **步骤 3：修复合约代码映射并移除静态价格回退**
- [ ] **步骤 4：运行测试确认通过**
- [ ] **步骤 5：提交**

---

### 任务 7：End-to-End Callback Health & Discovery Report Re-Verification

**文件：**
- 修改：`scripts/audit_tabs_playwright.py` 或 `tests/dash_app/test_callback_health.py`
- 输出：Updated clean `audit_discovery_report.json`

- [ ] **步骤 1：编写全量路由健康巡检测试**
- [ ] **步骤 2：执行回归扫描，验证 0 个 HTTP 500 与 0 个未处理异常**
- [ ] **步骤 3：重新生成健康度打分与审计报告**
- [ ] **步骤 4：提交最终修复产物**
