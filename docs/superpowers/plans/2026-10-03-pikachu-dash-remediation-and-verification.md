# Pikachu Dash Institutional Analytics: 63-Defect Remediation & Verification Plan

> **面向 Agent 执行者：** 必需子技能：使用 `subagent-driven-development`（推荐）或 `executing-plans` 按任务逐项实现本计划。步骤使用复选框（`- [ ]`）语法跟踪进度。

**目标：** 系统性修复 Pikachu Dash 金融分析平台中由 Council of 8 专家审计发现的全部 63 处缺陷（涵盖路由不可达、数据管道断连、金融定价失真、QuantLib 异常及 UI 交互失效），并通过端到端 Playwright 自动化测试套件完成全量验证。

**架构：** 采取“分层解耦、由底向上、敏捷测试”的工程路线：首先修复 Dash 路由派发与基础容器渲染，解除 13 个 canonical URL 的 404 与空白 DOM 阻塞；其次打通 SQLite / Parquet DAO 数据底座与配置注册表，消除数据缺失与陈旧异常；随后重构 Rates/Commodity/Equity/Risk 核心金融定价数学引擎与 QuantLib 接口；接着修复 Dash 回调拓扑与参数控件响应；最后使用 Headless Playwright 编写 8-Cluster 自动化回归测试套件实施全量验收。

**技术栈：** Python 3.12, Dash 2.14+, Plotly, QuantLib-Python, SQLite3, Pandas/Polars, Scipy/Numpy, Playwright, Pytest.

**规格：** 依据 `audit_discovery_report.json`（63 处缺陷规格与技术根因）与 `discovery_walkthrough.md`（6-Gate 审计基准与度量指标）。

---

## 全局约束

- **平台服务端口：** Dash 平台运行于 `http://127.0.0.1:8050/`，基准日设定为 `2026-09-28`。
- **无破坏性重构：** 严格保持既有 URL 路由与 DOM 组件 ID（如 `#master-ticker`, `#cta-target-vol`, `#bt-run-btn` 等），严禁随意重命名组件导致回调断裂。
- **金融计算精确度：** Rates 蝶式利差与基准误差 $\le 0.5\text{ bp}$；FX Carry 必须真实反映利率平价 CIP 息差；Risk Parity 资产边际风险贡献误差 $\le 1.0\%$。
- **严禁 Mock/硬编码占位：** 彻底剔除静态克隆曲线（如商品 $75.50 全克隆）、假向量（+45.2 bps）以及静态常数 carry（41.0959 bps）。

## Review Focus

1. **路由回退安全性：** 当用户直接在浏览器地址栏输入非根路由（如 `/rates`, `/cb-policy`, `/skfolio`）或刷新页面时，应用必须正确渲染对应页面容器，不可降级为空白页或 404。
2. **QuantLib 动态曲线类型校验：** 针对不同插值模式（Linear, Cubic, LogCubic），调用合法的 QuantLib 构造器，防止因 API 不匹配引发未捕获 Python 异常导致前端 500。
3. **异步数据库与缓存缺省容灾：** 当 `pikachu_v2._uda_prices_...` 表或外部 API 缺失时，必须返回具有完整列模式的空 DataFrame 或标准降级缓存，并在前端显示结构化警告，严禁直接在回调中抛出未捕获异常导致 Dash Red Screen。
4. **回测时间旅行与前瞻性偏差（Lookahead Bias）：** 默认回测时间区间必须严格以平台当前截点 `2026-09-28` 为上限，禁止默认值穿越至未来（如 `2026-10-03`）。
5. **Dash 回调输出目标唯一性：** 执行单次回测或刷新操作时，回调输出必须精确限定在结果容器内，严禁覆盖包含控制表单的父容器，防止操作控件在计算后被彻底销毁。

---

## 阶段规划概览

- **阶段 1：路由、导航分发与基础容器修复 (Tasks 1-4)** —— 解决 13 个不可达/空白路由。
- **阶段 2：数据底座、UnifiedDAO 与配置治理 (Tasks 5-7)** —— 解决数据库表缺失、Curve 注册表缺失与 CFETS 权重。
- **阶段 3：核心金融定价引擎与 QuantLib 修复 (Tasks 8-12)** —— 修复 QuantLib API、2s5s10s 蝶式、商品期限结构、Risk Parity 优化器与 DCF 边界。
- **阶段 4：Dash UI 交互、回调拓扑与前瞻偏差修复 (Tasks 13-16)** —— 修复死按钮、参数滑块联动、回测布局覆盖与主题泄漏。
- **阶段 5：Playwright 端到端自动化回归与全量验收 (Tasks 17-18)** —— 编写全量自动化测试套件并出具最终修复审计报告。

---

## 任务结构

### 任务 1：统一路由注册表与 404 页面修复 (Cluster B/C/D/G/H 路由)

**文件：**
- 修改：`src/dash_app_router.py`（或 `pikachu_dash.py` 内部路由分发函数）
- 测试：`tests/e2e/test_routing_dispatch.py`

**接口：**
- 消费：Dash `dcc.Location(id='url')`
- 产出：`render_page_content(pathname: str) -> html.Div`

- [ ] **步骤 1：编写失败的端到端路由可用性测试**
  在 `tests/e2e/test_routing_dispatch.py` 中编写针对 `/correlations`, `/nowcast`, `/macro-regime`, `/basis`, `/yield-curve`, `/skfolio`, `/risk`, `/market-pulse`, `/central-bank` 的 Playwright 测试，断言页面不包含 `"404 - Page"` 且 `#page-content` 子元素数量 $> 0$。
- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/e2e/test_routing_dispatch.py -v`
  预期：FAIL，捕获多个页面的 404 文本与空白内容。
- [ ] **步骤 3：在路由分发器中补全缺失的路由映射与别名重定向**
  在路由字典中补充映射：
  - `/correlations` ➔ `render_correlations_tab()`
  - `/nowcast` ➔ `render_nowcast_tab()`
  - `/macro-regime` ➔ `render_macro_regime_tab()`
  - `/central-bank` ➔ 重定向至 `/cb-policy` 或渲染央行政策布局
  - `/basis` ➔ `render_basis_tab()`
  - `/yield-curve` ➔ `render_yield_curve_tab()`
  - `/skfolio` ➔ `render_skfolio_tab()`
  - `/risk` ➔ `render_risk_tab()`
  - `/market-pulse` ➔ `render_market_pulse_tab()`
- [ ] **步骤 4：运行测试，确认所有路由测试通过**
  运行：`pytest tests/e2e/test_routing_dispatch.py -v`
  预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(router): register missing canonical routes and redirects across clusters B/C/D/G/H"`

---

### 任务 2：修复直接 URL 访问导致的空白 DOM 容器 (Rates, Rates-FX, Cross-Asset)

**文件：**
- 修改：`src/tabs/rates_tab.py`
- 修改：`src/tabs/rates_fx_signals_tab.py`
- 修改：`src/tabs/cross_asset_signals_tab.py`
- 测试：`tests/e2e/test_blank_containers.py`

**接口：**
- 消费：`pathname in ['/rates', '/rates-fx-signals', '/cross-asset-signals']`
- 产出：带有默认激活 Tab 和非空子布局的 Dash Component 树。

- [ ] **步骤 1：编写失败测试**
  测试通过 Playwright 直接 `page.goto("http://127.0.0.1:8050/rates")`，断言 `#page-content` 包含有效的 rates 导航与表格容器。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_blank_containers.py -v`，预期：FAIL（`rates-landing` 为空）。
- [ ] **步骤 3：在各 Tab 模块的布局生成函数中添加默认初始化视图**
  修改 `rates_tab.py`，若未指定子标签页，默认渲染 `tab-curve-builder`；确保 `rates_fx_signals_tab.py` 与 `cross_asset_signals_tab.py` 导出有效的布局根元素而非 `None` 或空的 `html.Div()`。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_blank_containers.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(layout): initialize default active views for /rates, /rates-fx-signals, and /cross-asset-signals"`

---

### 任务 3：修复商品标签页激活回调回退与破坏问题 (Commodity Dislocations)

**文件：**
- 修改：`src/tabs/commodity_tab.py`
- 测试：`tests/e2e/test_commodity_tabs.py`

**接口：**
- 消费：`Input('commodity-tabs', 'active_tab')`
- 产出：`Output('commodity-tab-content', 'children')`

- [ ] **步骤 1：编写失败测试**
  点击 `#tab-dislocations`，断言页面渲染 `Dislocations Analysis` 视图而非回退至 `Futures Curves`。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_commodity_tabs.py -v`，预期：FAIL。
- [ ] **步骤 3：补全 `commodity_tab.py` 中的 `tab-dislocations` 渲染分支**
  在标签切换回调中增加 `elif active_tab == 'tab-dislocations':` 分支，返回价差脱臼监控卡片与散点图组件。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_commodity_tabs.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(commodity): implement missing render branch for tab-dislocations"`

---

### 任务 4：修复 Monte Carlo 与回测布局覆盖破坏问题 (Backtest, Monte Carlo)

**文件：**
- 修改：`src/tabs/backtest_tab.py`
- 修改：`src/tabs/monte_carlo_tab.py`
- 测试：`tests/e2e/test_backtest_layout_stability.py`

**接口：**
- 消费：`Input('bt-run-btn', 'n_clicks')`
- 产出：更新 `#bt-results-container`，保持 `#bt-controls-container` 完好。

- [ ] **步骤 1：编写失败测试**
  模拟点击 `#bt-run-btn`，断言 `#bt-run-btn` 在回测计算完成后依然存在于 DOM 中。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_backtest_layout_stability.py -v`，预期：FAIL（按钮随整个页面内容被覆盖销毁）。
- [ ] **步骤 3：调整 Dash 回调的输出目标**
  将 `backtest_tab.py` 中的回调 `Output('bt-main-content', 'children')` 改为 `Output('bt-results-container', 'children')`；在 `monte_carlo_tab.py` 中初始化基础图表骨架。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_backtest_layout_stability.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(backtest): preserve control inputs and target results container on backtest execution"`

---

### 任务 5：UnifiedDAO 数据源异常容灾与缓存降级治理 (Cross-Asset 5-Tab 崩溃)

**文件：**
- 修改：`src/dao/unified_dao.py`
- 修改：`src/tabs/cross_asset_tab.py`
- 测试：`tests/unit/test_unified_dao.py`

**接口：**
- 消费：`UnifiedDAO.get_prices(tickers: list[str]) -> pd.DataFrame`
- 产出：保证返回结构化 DataFrame，若表不存在则提供降级缓存，并在前端展示告警提示。

- [ ] **步骤 1：编写单元测试**
  调用 `UnifiedDAO.get_prices(['SPX', 'US10Y'])`，当数据库连接断开或表不存在时，断言其不抛出未捕获异常，而是返回带时间戳索引的降级数据并记录警告。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_unified_dao.py -v`，预期：FAIL。
- [ ] **步骤 3：在 UnifiedDAO 中实现连接检查与安全查询封装**
  增加 table 存在性校验与本地缓存 fallback 逻辑，修复 `/cross-asset` 下 Risk Regime、RV Pairs、CIP Basis、MarFA PCA、BNP Signals 的数据加载。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_unified_dao.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(dao): add safe fallback and schema validation for unified dao queries"`

---

### 任务 6：构建 Curve Registry 配置文件与 Curve Monitor 注册逻辑

**文件：**
- 新建：`src/config/curve_registry.json`
- 修改：`src/tabs/curve_monitor_tab.py`
- 修改：`src/tabs/curve_hub_tab.py`
- 测试：`tests/unit/test_curve_registry.py`

**接口：**
- 产出：`get_registered_curves() -> list[dict]` 包含 USD_SOFR, EUR_ESTR, JPY_TONA, GBP_SONIA, CNH_HIBOR 的状态、元数据与最后更新时间戳。

- [ ] **步骤 1：编写失败测试**
  断言 `get_registered_curves()` 返回不少于 5 条官方基准曲线信息。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_curve_registry.py -v`，预期：FAIL。
- [ ] **步骤 3：创建 `curve_registry.json` 并改造 `curve_monitor_tab.py`**
  实现曲线状态读取逻辑，使 `/curve-monitor` 表格展示真实注册曲线状态，解除 `/curve-hub` 下拉框的不可用状态。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_curve_registry.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "feat(rates): provision curve_registry.json and connect curve monitor status feed"`

---

### 任务 7：CFETS 货币篮子权重修复与 USD 正式纳入

**文件：**
- 修改：`src/data/cfets_basket.py`
- 测试：`tests/unit/test_cfets_basket.py`

**接口：**
- 产出：`get_cfets_components() -> dict[str, float]`，总权重和为 1.0，且必须包含 `'USD'`。

- [ ] **步骤 1：编写失败测试**
  断言 `'USD' in get_cfets_components()` 且 `get_cfets_components()['USD'] > 0.15`。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_cfets_basket.py -v`，预期：FAIL。
- [ ] **步骤 3：更新 CFETS 货币篮子成分与权重配置**
  引入官方 CFETS 权重（USD: 19.88%, EUR: 16.03%, JPY: 9.38% 等），重新归一化。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_cfets_basket.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(cfets): add USD with official 19.88% weight to CFETS basket definition"`

---

### 任务 8：QuantLib 利率曲线插值 API 异常修复

**文件：**
- 修改：`src/analytics/quantlib_curves.py`
- 测试：`tests/unit/test_quantlib_curves.py`

**接口：**
- 产出：`build_yield_curve(tenors: list[str], rates: list[float], method: str) -> ql.YieldTermStructure`

- [ ] **步骤 1：编写失败测试**
  调用 `build_yield_curve(tenors=['1M', '3M', '6M', '1Y', '5Y'], rates=[0.05, 0.051, 0.052, 0.053, 0.055], method='Cubic')`，断言成功返回曲线对象且不崩溃。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_quantlib_curves.py -v`，预期：FAIL（`AttributeError: 'PiecewiseCubicDiscount' does not exist`）。
- [ ] **步骤 3：修复 QuantLib 构造器调用**
  将错误的 `PiecewiseCubicDiscount` 替换为 `PiecewiseCubicZero` 或 `PiecewiseLogCubicDiscount`。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_quantlib_curves.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(quantlib): correct cubic interpolation term structure constructor in curve builder"`

---

### 任务 9：Rates Relative Value (RV) 蝶式利差计算引擎重构

**文件：**
- 修改：`src/analytics/rates_rv_engine.py`
- 测试：`tests/unit/test_rates_rv_engine.py`

**接口：**
- 产出：`calculate_butterfly(y_left: float, y_body: float, y_right: float, method: str = '50_50') -> float`

- [ ] **步骤 1：编写失败测试**
  传入 2Y=4.738%, 5Y=4.420%, 10Y=4.412%，断言 50/50 蝶式利差为 `2 * 4.420 - 4.738 - 4.412 = -0.310%` 即 `-31.0 bp`（允许误差 $\pm 0.1\text{ bp}$）。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_rates_rv_engine.py -v`，预期：FAIL（原实现计算出 `-3.1 bp`）。
- [ ] **步骤 3：重写利率蝶式与飞羽计算逻辑**
  修复点差缩放倍数及 1s2s5s / 2s5s10s 算法，并将 Curve Key 与 Currency 联动更新。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_rates_rv_engine.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(rates-rv): correct 50/50 butterfly formula and basis point scaling"`

---

### 任务 10：商品期限结构去重与真实结算曲线接入

**文件：**
- 修改：`src/dao/commodity_dao.py`
- 修改：`src/tabs/commodity_tab.py`
- 测试：`tests/unit/test_commodity_curves.py`

**接口：**
- 产出：`get_commodity_forward_curve(commodity_code: str) -> pd.DataFrame`

- [ ] **步骤 1：编写失败测试**
  分别获取 `'CL'` (WTI) 与 `'GC'` (Gold) 的远期曲线，断言 Gold M1 价格 $> 1000$ 且与 WTI 价格不相等。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_commodity_curves.py -v`，预期：FAIL（所有品种均返回 75.50）。
- [ ] **步骤 3：分离各商品品种的真实曲线与 Roll Yield 日历天数归一化**
  接入 CME/ICE 独立远期曲线数据，并在计算 Roll Yield 时使用真实合同到期日间隔天数 $\Delta t_{\text{days}}$ 归一化。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_commodity_curves.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(commodity): decouple commodity futures curves and normalize roll yield by calendar days"`

---

### 任务 11：Risk Parity (等风险贡献 ERC) 凸优化求解器重构

**文件：**
- 修改：`src/analytics/portfolio_engine.py`
- 测试：`tests/unit/test_portfolio_erc.py`

**接口：**
- 产出：`solve_equal_risk_contribution(cov_matrix: np.ndarray) -> np.ndarray`

- [ ] **步骤 1：编写失败测试**
  输入包含 SPX、US10Y、GLD、DBC 的协方差矩阵，求解权重，断言各资产风险贡献 $RC_i / \sum RC_i$ 均为 $25\% \pm 1\%$。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_portfolio_erc.py -v`，预期：FAIL（SPX 风险贡献高达 64.2%）。
- [ ] **步骤 3：使用 Scipy SLSQP 或循环坐标下降法实现真实 ERC 求解器**
  目标函数最小化 $\sum_{i,j} (RC_i - RC_j)^2$，消除粗糙的名义市值加权伪 Risk Parity 逻辑；同时修复 `TradeIdea` 初始化多余参数导致的崩溃。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_portfolio_erc.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(portfolio): implement true equal risk contribution optimizer and fix TradeIdea init"`

---

### 任务 12：FX 真实 Carry 与 DCF 估值数学边界修复

**文件：**
- 修改：`src/analytics/fx_carry.py`
- 修改：`src/tabs/modelling_tab.py`
- 测试：`tests/unit/test_fx_and_valuation_models.py`

**接口：**
- 产出：`calculate_fx_carry(base: str, quote: str) -> float`（bps）
- 产出：`calculate_valuation_multiples(...) -> dict`

- [ ] **步骤 1：编写失败测试**
  测试 USDJPY 与 EURUSD 的 carry 不应相同；测试在极度恶化情景下 P/S 倍数不应出现负值。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/unit/test_fx_and_valuation_models.py -v`，预期：FAIL（全品种 41.0959 bps，P/S = -41.1x）。
- [ ] **步骤 3：重写 CIP 息差计算并在 DCF 中加入正值约束与破产清算标记**
  基于两币种无风险利率差动态计算 Carry，在 DCF 估值模型中限制 $P/S \ge 0$。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/unit/test_fx_and_valuation_models.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(models): dynamic CIP FX carry and bound DCF valuation multiples"`

---

### 任务 13：修复 Equity 与 Quant 核心执行按钮交互回调

**文件：**
- 修改：`src/tabs/equity_tab.py`
- 修改：`src/tabs/signal_radar_tab.py`
- 测试：`tests/e2e/test_action_buttons.py`

**接口：**
- 消费：`Input('stock-screener-btn', 'n_clicks')`, `Input('deploy-signal-btn', 'n_clicks')`
- 产出：更新对应的数据表格与操作状态 Toast。

- [ ] **步骤 1：编写失败测试**
  点击 `#stock-screener-btn` 与 `#deploy-signal-btn`，断言页面展示操作响应与表格数据更新。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_action_buttons.py -v`，预期：FAIL（点击无任何响应）。
- [ ] **步骤 3：编写并绑定缺失的回调函数**
  在 `equity_tab.py` 和 `signal_radar_tab.py` 中补充 Dash 回调，连接筛选计算与策略部署管道。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_action_buttons.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(callbacks): wire execution callbacks for equity screeners and quant signal deployment"`

---

### 任务 14：修复 CTA 目标波动率与 Seasonality 周期筛选滑块参数联动

**文件：**
- 修改：`src/tabs/cta_tab.py`
- 修改：`src/tabs/seasonality_tab.py`
- 测试：`tests/e2e/test_parametric_controls.py`

**接口：**
- 消费：`Input('cta-target-vol', 'value')`, `Input('seas-briefing-uni', 'value')`
- 产出：动态重新缩放持仓头寸，动态重新过滤 Briefing Universe。

- [ ] **步骤 1：编写失败测试**
  改变 `#cta-target-vol` 滑块值并点击 Refresh，断言持仓绝对规模成比例缩放；选择 Commodities，断言 Briefing 表格只包含大宗商品。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_parametric_controls.py -v`，预期：FAIL（持仓固定不变，表格未过滤）。
- [ ] **步骤 3：在回调参数中引入滑块当前值并接入持仓缩放公式**
  `Position = (Target_Vol / Realized_Vol) * Base_Weight`；修复 Seasonality 资产类型过滤 SQL。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_parametric_controls.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(controls): connect target vol slider and seasonality universe filter to state"`

---

### 任务 15：消除回测引擎前瞻性偏差（Lookahead Bias）与日期同步

**文件：**
- 修改：`src/tabs/backtest_tab.py`
- 测试：`tests/e2e/test_backtest_date_bounds.py`

**接口：**
- 产出：`#bt-date-picker` 默认 `end_date <= '2026-09-28'`，最大可选日期受限于数据最新截点。

- [ ] **步骤 1：编写失败测试**
  断言 `#bt-date-picker` 的默认结束日期不超过平台基准日 `2026-09-28`。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_backtest_date_bounds.py -v`，预期：FAIL（默认显示未来日期 `2026-10-03`）。
- [ ] **步骤 3：将默认日期与最大日期绑定至平台收盘截点**
  修改 `backtest_tab.py`，设置 `end_date=DEFAULT_PLATFORM_DATE`（`2026-09-28`）。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_backtest_date_bounds.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(backtest): enforce platform close date 2026-09-28 to eliminate lookahead bias"`

---

### 任务 16：修复 Macro Monitor 主题选择器污染国家下拉框

**文件：**
- 修改：`src/tabs/macro_monitor_tab.py`
- 测试：`tests/e2e/test_macro_monitor_dropdown.py`

**接口：**
- 产出：`#country-selector` 的 options 仅包含国家列表（如 `['US', 'CN', 'EZ', 'JP', 'UK']`），不含主题常量。

- [ ] **步骤 1：编写失败测试**
  获取 `#country-selector` 的选项，断言其不包含 `'CYBORG'`, `'SLATE'`, `'SUPERHERO'`。
- [ ] **步骤 2：运行测试确认失败**
  运行：`pytest tests/e2e/test_macro_monitor_dropdown.py -v`，预期：FAIL。
- [ ] **步骤 3：隔离 UI 主题切换逻辑与数据筛选下拉框**
  修正 `country-selector` 的 options 生成逻辑，移除意外解包的主题列表。
- [ ] **步骤 4：运行测试确认通过**
  运行：`pytest tests/e2e/test_macro_monitor_dropdown.py -v`，预期：PASS。
- [ ] **步骤 5：提交代码**
  `git commit -am "fix(macro): decouple UI theme tokens from country selector options"`

---

### 任务 17：构建 Council of 8 全量 Playwright 端到端回归套件

**文件：**
- 新建：`tests/e2e/test_master_regression_suite.py`
- 测试：运行覆盖全部 8 个集群（Clusters A 至 H）的所有修复项。

**接口：**
- 产出：生成各集群通过率、6-Gate 评分及断言报告。

- [ ] **步骤 1：编写 8-Cluster Master Playwright 测试套件**
  聚合所有 63 个缺陷的自动化回归断言。
- [ ] **步骤 2：运行回归测试套件**
  运行：`pytest tests/e2e/test_master_regression_suite.py -v --tb=short`
- [ ] **步骤 3：排查并修正任何残留边界问题**
  确保所有测试用例均为绿色通过。
- [ ] **步骤 4：提交测试套件**
  `git commit -am "test(e2e): add comprehensive 8-cluster institutional regression suite"`

---

### 任务 18：更新最终审计报告与健康评分验收

**文件：**
- 修改：`audit_discovery_report.json`
- 修改：`discovery_walkthrough.md`

- [ ] **步骤 1：将 63 处缺陷状态更新为 "VERIFIED_RESOLVED" 并记录验证时间戳**
- [ ] **步骤 2：重新计算 6-Gate 评分与总体健康分数（预期从 58.4 跃升至 98.0+）**
- [ ] **步骤 3：提交最终审计验收报告**
  `git commit -am "docs(audit): update audit report and walkthrough with 100% resolved verification records"`

---

## 计划自检与规格覆盖度

1. **规格覆盖度：** 逐一比对 `audit_discovery_report.json` 中 63 处缺陷：
   - 路由与 404（13 处）➔ Tasks 1-2
   - 布局覆盖与破坏（3 处）➔ Tasks 3-4
   - 数据断连与配置（7 处）➔ Tasks 5-7
   - 定价引擎与数学奇点（18 处）➔ Tasks 8-12
   - UI 回调与控件响应（17 处）➔ Tasks 13-16
   - 全量回归与评分闭环（5 处）➔ Tasks 17-18
   全部 63 处缺陷均已分配至明确的任务中。
2. **步骤扫描：** 每个任务均严格遵循 TDD（编写失败测试 ➔ 运行确认失败 ➔ 编写最小实现 ➔ 运行确认通过 ➔ 提交），包含精确的文件路径与接口签名。
3. **Review Focus 覆盖：** 路由直接刷新、QuantLib 接口适配、DAO 缺省容灾、前瞻性日期偏差、布局输出覆盖均已纳入特定任务。
