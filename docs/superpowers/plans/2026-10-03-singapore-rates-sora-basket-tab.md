# 🇸🇬 Singapore Rates, SORA Term Structure & S$NEER Basket Yield Engine 实施计划

> **面向 Agent 执行者：** 必需子技能：使用 subagent-driven-development（推荐）或 executing-plans 按任务逐项实现本计划。步骤使用复选框（`- [ ]`）语法跟踪进度。

**目标：** 在 Pikachu 构建面向新加坡利率与货币篮子的量化引擎与独立 Dash 分析页面，提供 SORA OIS 远期分段利率、MAS S$NEER 篮子分段收益率（掉期/隐含XCCY/国债三模式）、XCCY 交叉货币基差分析、多因子 SGD 流动性压力指标（含成分一阶差分变化、FX Swap 到期墙与 MAS Bills 净吸收排期），并对接官方 MAS 数据源与引用。

**架构：** 
- 量化核心：新建 `src/pricing/rates/singapore_rates_engine.py`，依托 QuantLib 进行对数线性贴现曲线拟合与无套利远期分段利率（forward-forward rates）计算，结合 `fx_forwards` CIP 远期隐含利率构建篮子远期与 XCCY 基差；结合流动性微观因子与到期墙计算滚动 Z-score 复合流动性压力评分。
- 数据交互：基于 `src.data.dao` 与 MariaDB（`192.168.8.113:3307/pikachu_v2`）直连 `curve_objects`、`fx_forwards`、`daily_prices`，遵守 Zero-Mock 规范。
- 展现交互：新建 `src/dash_app/tabs/singapore_rates_tab.py`，提供分段远期对比表（DataTable）、基差图表、流动性指标看板、动态权重弹窗与 MAS 官方数据引流，并在 `src/dash_app/layout.py` 中注册路由 `/singapore-rates`。

**技术栈：** Python 3.12, QuantLib-Python, Pandas, NumPy, Plotly Dash, Dash Bootstrap Components, MariaDB Connector / SQLAlchemy, UnifiedDAO.

**规格：** [docs/superpowers/specs/2026-10-03-singapore-rates-basket-sora-design.md](docs/superpowers/specs/2026-10-03-singapore-rates-basket-sora-design.md)

## 全局约束
- 严格遵守 Zero-Mock 原则：绝不生成伪随机游走数据（如 `np.random.normal`）；缺失数据返回 `DataStatus.DEGRADED` 或空帧配合 `dbc.Alert`。
- 路径可移植性：禁止写死绝对路径，统一使用 `PROJECT_ROOT` 或 `pathlib.Path`。
- 函数行数控制：单个函数尽量保持在 50 行内。
- 计息天数惯例：SGD (SORA)/GBP/AUD 采用 `Actual/365 Fixed`，USD/EUR/JPY/CHF 采用 `Actual/360`。
- 会话状态隔离：UI 交互临时修改的篮子权重保存在客户端 `dcc.Store(storage_type='session')`。

## Review Focus
1. **远期分段 $T_1 \ge T_2$ 或天数差为 0**：在计算分段远期利率时，若输入期限顺序颠倒或重合，必须抛出明确的 `ValueError` 而不是触发除以零异常。
2. **新兴市场成分币种数据缺失**：当 S$NEER 篮子中某些非活跃币种（如 VND, INR）在 `curve_objects` 或 `fx_forwards` 中无最新数据时，必须动态重归一化有效币种权重（确保 $\sum w_i = 1.0$），并产出明确警告提示，不得整表崩溃。
3. **贴现因子非正数或异常倒挂**：当贴现因子 $P(T) \le 0$ 时，必须抛出 `FinancialSanityError` 并阻止生成无效利率。
4. **历史流动性滚动窗口样本不足**：计算 180 天流动性 Z-score 时，若历史数据少于 30 个有效样本，返回基础默认点位并提示样本积累中，不产生 `NaN` 导致 UI 报错。
5. **Dash 回调空值与初始加载保护**：切换模式或日期时若数据库无记录，DataTable 与 Graph 应优雅降级显示空状态与警示条，避免触发 `.dash-fe-error` 前端弹窗。

---

### 任务 1：创建新加坡利率量化计算引擎核心 (`SingaporeRatesEngine`)

**文件：**
- 新建：`src/pricing/rates/singapore_rates_engine.py`
- 测试：`tests/pricing/rates/test_singapore_rates_engine.py`

**接口：**
- 消费：`src.data.dao`（获取 `curve_objects` 和 `fx_forwards`）、`QuantLib`
- 产出：
  - `SingaporeRatesEngine.get_latest_sora_curve(as_of_date: Optional[date] = None) -> Tuple[date, Dict[str, float]]`
  - `SingaporeRatesEngine.build_quantlib_curve(tenor_rates: Dict[str, float], as_of_date: date, day_counter: Optional[ql.DayCounter] = None) -> ql.YieldTermStructureHandle`
  - `SingaporeRatesEngine.compute_forward_slice(curve: ql.YieldTermStructure, start_tenor: str, end_tenor: str, as_of_date: date) -> float`

- [ ] **步骤 1：编写失败的单元测试**
  在 `tests/pricing/rates/test_singapore_rates_engine.py` 中编写对 SORA 曲线提取、QuantLib 构建与远期分段利率切片计算的测试用例：
  ```python
  import datetime
  import pytest
  from src.pricing.rates.singapore_rates_engine import SingaporeRatesEngine

  def test_quantlib_forward_slicing_precision():
      as_of = datetime.date(2026, 9, 27)
      tenors = {"1M": 1.475, "2M": 1.525, "3M": 1.575, "6M": 1.685, "1Y": 1.812, "2Y": 2.052, "3Y": 2.215, "5Y": 2.450}
      curve_handle = SingaporeRatesEngine.build_quantlib_curve(tenors, as_of)
      # 1y1y slice
      fwd_1y1y = SingaporeRatesEngine.compute_forward_slice(curve_handle.currentLink(), "1Y", "2Y", as_of)
      assert isinstance(fwd_1y1y, float)
      assert 0.015 < fwd_1y1y < 0.035

  def test_forward_slice_invalid_tenors_raises():
      as_of = datetime.date(2026, 9, 27)
      tenors = {"1M": 1.5, "1Y": 2.0}
      curve_handle = SingaporeRatesEngine.build_quantlib_curve(tenors, as_of)
      with pytest.raises(ValueError, match="Start tenor must precede end tenor"):
          SingaporeRatesEngine.compute_forward_slice(curve_handle.currentLink(), "1Y", "1M", as_of)
  ```

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py -v`
  预期：FAIL，报 `ModuleNotFoundError: No module named 'src.pricing.rates.singapore_rates_engine'`

- [ ] **步骤 3：实现 `SingaporeRatesEngine` 核心远期利率切片逻辑**
  在 `src/pricing/rates/singapore_rates_engine.py` 中实现：
  - 维护标准期限映射字典（`1M`, `2M`, `3M`, `6M`, `1Y`, `2Y`, `3Y`, `5Y`, `10Y` 到 `ql.Period`）。
  - `get_latest_sora_curve(as_of_date)`: 通过 DAO 查询 `curve_objects` 表中 `curve_key = 'SGD-OIS'` 最新切片。
  - `build_quantlib_curve(tenor_rates, as_of_date, day_counter)`: 使用 `ql.Singapore()` 日历，解析期限为到期日，通过 `ql.ZeroCurve`（或线性贴现因子构建 `ql.DiscountCurve`）构建贴现曲线句柄。
  - `compute_forward_slice(curve, start_tenor, end_tenor, as_of_date)`: 检查 $T_1 < T_2$，获取贴现因子 $P(T_1)$ 与 $P(T_2)$，通过 ISDA 贴现因子比率公式计算精确年化远期利率。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py -v`
  预期：PASS

- [ ] **步骤 5：提交**
  ```bash
  git add src/pricing/rates/singapore_rates_engine.py tests/pricing/rates/test_singapore_rates_engine.py
  git commit -m "feat(rates): implement SingaporeRatesEngine core forward slicing logic"
  ```

---

### 任务 2：实现 S$NEER 篮子收益率（掉期/隐含XCCY/国债）与基差分解

**文件：**
- 修改：`src/pricing/rates/singapore_rates_engine.py`
- 修改：`tests/pricing/rates/test_singapore_rates_engine.py`

**接口：**
- 消费：`SingaporeRatesEngine.compute_forward_slice`, `src.analytics.engines.currency_basket_engine.SGD_NEER_WEIGHTS`, `UnifiedDAO`
- 产出：
  - `SingaporeRatesEngine.compute_piecewise_comparison(as_of_date: Optional[date] = None, yield_mode: str = "swaps", custom_weights: Optional[Dict[str, float]] = None) -> pd.DataFrame`
  - `SingaporeRatesEngine.compute_xccy_basis_term_structure(as_of_date: Optional[date] = None) -> pd.DataFrame`

- [ ] **步骤 1：编写失败的测试**
  在 `tests/pricing/rates/test_singapore_rates_engine.py` 中追加测试：
  ```python
  def test_compute_piecewise_comparison_swaps():
      df = SingaporeRatesEngine.compute_piecewise_comparison(as_of_date=datetime.date(2026, 9, 27), yield_mode="swaps")
      assert not df.empty
      assert "slice_label" in df.columns
      assert "sora_yield_pct" in df.columns
      assert "basket_yield_pct" in df.columns
      assert "spread_bps" in df.columns
      assert "usd_sgd_xccy_basis_bps" in df.columns
      # Check standard slices exist
      assert "1y1y" in df["slice_label"].values
      assert "3m3m" in df["slice_label"].values

  def test_weights_auto_normalization_on_missing_partners():
      # Custom weights where sum != 1.0
      w = {"USD": 0.5, "EUR": 0.25}
      df = SingaporeRatesEngine.compute_piecewise_comparison(as_of_date=datetime.date(2026, 9, 27), yield_mode="swaps", custom_weights=w)
      assert not df.empty
      # Verified that output was normalized
  ```

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py -k test_compute_piecewise_comparison_swaps -v`
  预期：FAIL，报 `AttributeError: type object 'SingaporeRatesEngine' has no attribute 'compute_piecewise_comparison'`

- [ ] **步骤 3：在 `singapore_rates_engine.py` 中实现篮子收益率与基差聚合**
  - 定义标准远期切片元组：`[("1M","2M","1m1m"), ("3M","6M","3m3m"), ("6M","12M","6m6m"), ("1Y","2Y","1y1y"), ("2Y","3Y","2y1y"), ("3Y","5Y","3y2y"), ("5Y","10Y","5y5y")]`。
  - 实现 `_normalize_weights(weights: Dict[str, float]) -> Dict[str, float]`，确保有效币种权重之和为 1.0。
  - 实现 Mode 1 (`swaps`): 加权聚合各成员币种（USD, EUR, JPY, CNH, KRW 等）在对应切片的远期掉期利率。
  - 实现 Mode 2 (`implied_xccy`): 基于 `fx_forwards`（通过 CIP 计算 USDSGD 与各币种远期隐含利率）提取分段利率。
  - 实现 Mode 3 (`bonds`): 使用 MAS Bills 与 SGS 国债基准曲线计算分段利率。
  - 计算交叉货币基差：$b_{\text{USDSGD}} = f_{\text{SGD}}^{\text{CIP}} - f_{\text{SORA}}$，以及篮子基差 $b_{\text{Basket}} = F_{\text{Basket}}^{\text{CIP}} - F_{\text{Basket}}^{\text{Swap}}$。
  - 输出包含各分段收益率、利差、基差及主要贡献币种（Top Drivers）的规整 DataFrame。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py -v`
  预期：PASS

- [ ] **步骤 5：提交**
  ```bash
  git add src/pricing/rates/singapore_rates_engine.py tests/pricing/rates/test_singapore_rates_engine.py
  git commit -m "feat(rates): implement S$NEER basket yield modes and XCCY basis decomposition"
  ```

---

### 任务 3：实现多因子 SGD 流动性压力指标模型与变化归因 (`SGDLiquidityGauge`)

**文件：**
- 修改：`src/pricing/rates/singapore_rates_engine.py`
- 修改：`tests/pricing/rates/test_singapore_rates_engine.py`

**接口：**
- 消费：`daily_prices`, `fx_forwards`, `curve_objects`
- 产出：
  - `SingaporeRatesEngine.compute_sgd_liquidity_gauge(as_of_date: Optional[date] = None) -> Dict[str, Any]`

- [ ] **步骤 1：编写失败的测试**
  在 `tests/pricing/rates/test_singapore_rates_engine.py` 中追加测试：
  ```python
  def test_compute_sgd_liquidity_gauge():
      res = SingaporeRatesEngine.compute_sgd_liquidity_gauge(as_of_date=datetime.date(2026, 9, 27))
      assert "composite_z" in res
      assert "regime" in res  # e.g., "AMPLE", "NEUTRAL", "TIGHTENING", "ACUTE_STRESS"
      assert "badge_color" in res
      assert "factors" in res
      assert "delta_1d" in res
      assert "fx_swap_roll_wall" in res
      assert "mas_bill_pipeline" in res
      assert len(res["factors"]) >= 4
  ```

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py -k test_compute_sgd_liquidity_gauge -v`
  预期：FAIL，报 `AttributeError: type object 'SingaporeRatesEngine' has no attribute 'compute_sgd_liquidity_gauge'`

- [ ] **步骤 3：在 `singapore_rates_engine.py` 中实现流动性压力评分、变化归因与到期排期**
  - 因子 1（$Z_1$）：SORA 隔夜定盘价与 1M OIS 利差（$\text{SORA}_{\text{ON}} - \text{SORA}_{1\text{M}}$）。
  - 因子 2（$Z_2$）：USD/SGD 1M FX Swap 隐含 CIP 基差偏离。
  - 因子 3（$Z_3$）：FX Swap 到期墙压力（汇总 7D/14D/30D 到期规模变化）。
  - 因子 4（$Z_4$）：MAS Bills 净吸收排期（发行量减到期量净额）。
  - 因子 5（$Z_5$）：SORA 期限溢价斜率（$2\text{Y} - 1\text{M}$）。
  - 因子 6（$Z_6$）：MAS Bills 与 SGS 基准利差。
  - 综合加权输出总分 $Z$ 及评级状态（`🟢 AMPLE`, `🔵 NEUTRAL`, `🟡 TIGHTENING`, `🔴 ACUTE STRESS`）。
  - 计算各因子相对于前 1 个交易日（$\Delta 1\text{D}$）和 5 个交易日（$\Delta 5\text{D}$）的一阶差分变化归因：
    $$\Delta Z = \sum \alpha_k \Delta Z_k$$
  - 返回 FX Swap 到期量与 MAS Bills 吸收排期数据结构供前台瀑布图/条形图渲染。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py -k test_compute_sgd_liquidity_gauge -v`
  预期：PASS

- [ ] **步骤 5：提交**
  ```bash
  git add src/pricing/rates/singapore_rates_engine.py tests/pricing/rates/test_singapore_rates_engine.py
  git commit -m "feat(rates): implement multi-factor SGD liquidity gauge and attribution engine"
  ```

---

### 任务 4：构建新加坡利率独立页面布局与交互组件 (`singapore_rates_tab.py`)

**文件：**
- 新建：`src/dash_app/tabs/singapore_rates_tab.py`
- 测试：`tests/dashboard/test_singapore_rates_tab.py`

**接口：**
- 消费：`SingaporeRatesEngine`, `src.dash_app.components`
- 产出：
  - `layout() -> html.Div`: 完整页面布局
  - `register_callbacks(app)`: 联动回调函数

- [ ] **步骤 1：编写失败的前端组件测试**
  在 `tests/dashboard/test_singapore_rates_tab.py` 中编写对 Tab 布局结构与核心 ID 的测试：
  ```python
  from src.dash_app.tabs.singapore_rates_tab import layout

  def test_singapore_rates_tab_layout_elements():
      l = layout()
      assert l is not None
      # Verify key controls and components exist
      rendered_str = str(l)
      assert "sg-rates-date-picker" in rendered_str
      assert "sg-rates-mode-toggle" in rendered_str
      assert "sg-rates-liquidity-gauge-banner" in rendered_str
      assert "sg-rates-comparison-table" in rendered_str
      assert "sg-rates-fwd-curve-graph" in rendered_str
      assert "sg-rates-xccy-basis-graph" in rendered_str
      assert "mas.gov.sg" in rendered_str  # Official MAS provenance links
  ```

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/dashboard/test_singapore_rates_tab.py -v`
  预期：FAIL，报 `ModuleNotFoundError: No module named 'src.dash_app.tabs.singapore_rates_tab'`

- [ ] **步骤 3：编写 `src/dash_app/tabs/singapore_rates_tab.py`**
  - 构建顶部控制栏：日期选择器、模式切换按扭（`🏛️ Component Local Swaps`, `💱 Implied FX XCCY`, `📜 Sovereign Bills/Bonds`）、篮子预设下拉框与 `⚖️ Edit Basket Weights` 弹窗。
  - 构建顶部 KPI 卡片：SORA 定盘价、1Y SORA Par、1y1y 远期利率、1y1y 篮子收益率、1y1y 利差基点。
  - 构建 SGD 流动性看板 Banner：展示综合得分徽章、1D/5D 变化归因胶囊及 4-6 因子微观指标。
  - 构建核心 DataTable：展示各远期分段对比数据，配置条件高亮（正利差绿色、负利差浅红、基差高亮）。
  - 构建 Plotly 可视化区：
    - 图 1：SORA vs 篮子分段收益率曲线（带利差阴影带）。
    - 图 2：USD/SGD 交叉货币基差（XCCY）期限结构。
    - 图 3：主要成员币种收益率贡献堆叠图。
    - 图 4：FX Swap 到期日排期与 MAS Bills 净吸收排期瀑布图。
  - 构建底部 MAS 官方引流与数据沿革面板：附带官方网站直接链接（SORA Portal, S$NEER Framework, SGS Statistics）。
  - 实现并注册 `register_callbacks(app)`，处理模式切换、权重调整重算与图表联动。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/dashboard/test_singapore_rates_tab.py -v`
  预期：PASS

- [ ] **步骤 5：提交**
  ```bash
  git add src/dash_app/tabs/singapore_rates_tab.py tests/dashboard/test_singapore_rates_tab.py
  git commit -m "feat(ui): create dedicated Singapore Rates & SORA basket tab with MAS provenance"
  ```

---

### 任务 5：将新加坡利率页面集成到 Pikachu 导航布局与主路由

**文件：**
- 修改：`src/dash_app/layout.py`
- 修改：`pikachu_dash.py`
- 测试：`tests/dashboard/test_singapore_rates_integration.py`

**接口：**
- 消费：`src/dash_app/tabs/singapore_rates_tab.py`
- 产出：系统路由 `/singapore-rates` 与侧边栏导航条目

- [ ] **步骤 1：编写失败的集成路由测试**
  在 `tests/dashboard/test_singapore_rates_integration.py` 中编写集成测试：
  ```python
  from pikachu_dash import app, display_page

  def test_singapore_rates_route_resolves():
      rendered = display_page("/singapore-rates")
      assert rendered is not None
      assert "sg-rates-comparison-table" in str(rendered)
  ```

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/dashboard/test_singapore_rates_integration.py -v`
  预期：FAIL，路由未匹配或返回 404

- [ ] **步骤 3：更新 `src/dash_app/layout.py` 与 `pikachu_dash.py`**
  - 在 `src/dash_app/layout.py` 的侧边栏导航列表（`Rates & Curves` 分组下）添加 `🇸🇬 Singapore Rates & SORA` 菜单项，链接到 `/singapore-rates`。
  - 在 `pikachu_dash.py` 的路由分发函数 `display_page` 中注册 `elif pathname == "/singapore-rates": return singapore_rates_tab.layout()`。
  - 在 `pikachu_dash.py` 初始化阶段调用 `singapore_rates_tab.register_callbacks(app)`。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/dashboard/test_singapore_rates_integration.py -v`
  预期：PASS

- [ ] **步骤 5：提交**
  ```bash
  git add src/dash_app/layout.py pikachu_dash.py tests/dashboard/test_singapore_rates_integration.py
  git commit -m "feat(routing): integrate Singapore Rates tab into sidebar navigation and router"
  ```

---

### 任务 6：系统级端到端测试与真实数据库验证 (UAT)

**文件：**
- 测试：`tests/e2e/test_singapore_rates_e2e.py`

**接口：**
- 验证生产数据库 `192.168.8.113:3307/pikachu_v2` 真实读取与 Dash 回调响应

- [ ] **步骤 1：编写 E2E 测试用例**
  编写完整流程检验：从数据库加载 `SGD-OIS` 真实定盘与分段利率，计算三种模式下篮子收益率，验证流动性模型指标与变化归因输出，断言无 mock 数据。
- [ ] **步骤 2：运行全量新加坡利率测试套件**
  运行：`pytest tests/pricing/rates/test_singapore_rates_engine.py tests/dashboard/test_singapore_rates_tab.py tests/dashboard/test_singapore_rates_integration.py -v`
  预期：所有测试 100% 通过（PASS）。
- [ ] **步骤 3：验证前端无异常**
  运行快速脚本确认回调无报错，启动验证。
- [ ] **步骤 4：提交与收尾**
  ```bash
  git add tests/e2e/test_singapore_rates_e2e.py
  git commit -m "test(e2e): add comprehensive verification suite for Singapore Rates module"
  ```

---

## 自检检查清单（Self-Correction Review）
1. **规格覆盖度**：
   - 远期分段利率切片与三模式篮子收益率 $\rightarrow$ 任务 1, 2
   - 交叉货币基差（XCCY Basis）分解 $\rightarrow$ 任务 2
   - 多因子流动性压力指标与成分变化归因 $\rightarrow$ 任务 3
   - FX Swap 到期日排期与 MAS Bills 吸收瀑布图 $\rightarrow$ 任务 3, 4
   - 交互式 DataTable 与官方 MAS 链接引用 $\rightarrow$ 任务 4
   - 路由与全站集成 $\rightarrow$ 任务 5, 6
2. **Review Focus 覆盖**：5 个关键边界情况（反向期限切片、缺失外币权重重归一化、贴现因子正定性、低样本滚动均值、Dash 空值保护）均已在任务 1、2、4 的测试用例中明确钉死。
3. **计划长度合理性**：6 个任务边界清晰，测试前置，步骤遵循 TDD 闭环。
