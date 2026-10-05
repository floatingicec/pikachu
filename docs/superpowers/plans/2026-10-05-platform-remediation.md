# 平台缺陷与制度级数据质量整改实施计划 (Platform Remediation Implementation Plan)

> **面向 Agent 执行者：** 必需子技能：使用 subagent-driven-development（推荐）或 executing-plans 按任务逐项实现本计划。步骤使用复选框（`- [ ]`）语法跟踪进度。

**目标：** 基于 `audit_discovery_report.json` 与 `discovery_walkthrough.md` 披露的 63 项制度级缺陷，对系统进行全量分步修复，使所有 51 条路由与 48 个功能 Tab 全部通过 Institutional Audit 六大准入门禁（G1-G6），消除 Mock 违规、修复计算基准偏差并恢复被阻塞模块。

**架构：** 按照“数据治理与缓存层 (DAO & Mart) -> 计算与分析引擎层 (Quant/Pricer Engine) -> UI 路由与状态绑定层 (Dash Callbacks & Layouts) -> E2E 回归验证”的技术路线推进，遵循 TDD 规范，每一个任务均先编写单元/集成测试证明缺陷存在，修复后验证通过。

**技术栈：** Python 3.12+, Plotly Dash, QuantLib, pandas, pytest, Playwright, Waitress WSGI.

**规格：** `audit_discovery_report.json` 与 `discovery_walkthrough.md`。

## 全局约束

- **严禁 Mock / Synthetic 数据**：遵循 `CLAUDE.md` 标准，当底层行情未就绪时返回 `DataStatus.UNAVAILABLE` 与友好警告，严禁生成伪随机序列或假数据回退。
- **DAO 优先**：统一通过 `src.data.dao` 与注册中心获取数据，严禁散落未治理的本地读写。
- **数值与边界安全**：所有折现因子满足 $0 < D(t) \le 1.0$，期权 Greek 满足正值约束，利差与基差误差严格控制在制度容差内（Rates $\le 0.5$ bp, FX Vol $\le 0.05$ vol）。

## Review Focus

1. `/data-analysis` 中的 USD/JPY 假数据生成与回退逻辑，必须完全替换为合规的 DAO 查询与 `DataStatus.UNAVAILABLE` 告警机制。
2. `/rates-rv` 蝶式利差与展期滚收益（Roll-Down Carry）计算引擎，必须准确剥离久期权重与利差漂移，消除与 ISDA/QuantLib 的 3.8 bp 偏差。
3. `/macro-monitor` 与 `/cta` 在 DataHub 标记 `BLOCKED` 状态时的优雅降级与快速恢复逻辑，确保在数据就绪时正确渲染图表。
4. `/portfolio` 与 `/xva` 对空白 Blotter 的绑定与初始化机制，确保真实头寸未加载时给出明确交互指引，而非静默崩溃或悬空。
5. `/bfix`、`/vol-lab` 与 `/curve-hub` 的 DAO 缓存就绪校验与批量摄取触发联动机制。

---

### 任务 1：消除 `/data-analysis` 假数据回退，实施严格零 Mock 制度合规

**文件：**
- 修改：`src/dash_app/tabs/data_analysis_tab.py`
- 修改：`src/pricing/data_analysis_engine.py` (如有对应引擎)
- 测试：`tests/unit/test_data_analysis_tab.py`

**接口：**
- 产出：`data_analysis_tab` 在数据不可用时返回 `DataStatus.UNAVAILABLE` dbc.Alert，移除所有 "Built-in sample market data (USD/JPY synthetic series)"。

- [ ] **步骤 1：编写失败的回归测试**
  测试用例 `test_data_analysis_no_synthetic_data` 验证请求样例数据时不包含任何硬编码或合成的随机漫步数据，当 DAO 数据为空时触发 `DataStatus.UNAVAILABLE`。

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/unit/test_data_analysis_tab.py -v`
  预期：FAIL，捕获到了 synthetic sample 数据生成。

- [ ] **步骤 3：在 `data_analysis_tab.py` 中移除 synthetic 降级，接入 UnifiedDAO**
  替换合成数据逻辑为标准的 DAO 查询，若数据未发布则返回标准化 `dbc.Alert`。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/unit/test_data_analysis_tab.py -v`
  预期：PASS。

- [ ] **步骤 5：提交**
  ```bash
  git add src/dash_app/tabs/data_analysis_tab.py tests/unit/test_data_analysis_tab.py
  git commit -m "fix(data-analysis): eliminate synthetic data fallback per zero-mock policy"
  ```

---

### 任务 2：重构 `/rates-rv` 蝶式利差与久期加权滚收益算法

**文件：**
- 修改：`src/strategies/rates_rv.py`
- 修改：`src/dash_app/tabs/rates_rv_scanner_tab.py`
- 测试：`tests/unit/test_rates_rv_engine.py`

**接口：**
- 产出：`calculate_fly_spread(curve, tenors, weighting="duration") -> FlySpreadResult` 保证 2s5s10s 误差相比 QuantLib $\le 0.5$ bp，并正确分离 3M Roll-Down Carry。

- [ ] **步骤 1：编写失败的基准对比测试**
  针对 2s5s10s SOFR 蝶式利差，编写包含 QuantLib 基准值的测试 `test_rates_rv_butterfly_quantlib_alignment`。

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/unit/test_rates_rv_engine.py -v`
  预期：FAIL，偏差为 3.8 bp（超过 0.5 bp 阈值）。

- [ ] **步骤 3：修复久期权重与纯利差剥离算法**
  在 `src/strategies/rates_rv.py` 中更新解析久期权重因子计算，确保 3M roll-down carry 基于远期曲线漂移而不是静态斜率。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/unit/test_rates_rv_engine.py -v`
  预期：PASS，偏差缩小至 $< 0.2$ bp。

- [ ] **步骤 5：提交**
  ```bash
  git add src/strategies/rates_rv.py src/dash_app/tabs/rates_rv_scanner_tab.py tests/unit/test_rates_rv_engine.py
  git commit -m "fix(rates-rv): align butterfly spreads and duration weighting with QuantLib standard"
  ```

---

### 任务 3：修复 DataHub 阻塞模块的视图恢复与降级展示 (`/macro-monitor`, `/cta`)

**文件：**
- 修改：`src/dash_app/tabs/macro_monitor_tab.py`
- 修改：`src/dash_app/tabs/cta_analysis_tab.py`
- 测试：`tests/unit/test_blocked_tabs_resilience.py`

**接口：**
- 产出：当 DataHub 处于恢复或降级模式时，提供清爽的待命占位卡片与一键“重试拉取”指引，消除白屏与硬编码异常。

- [ ] **步骤 1：编写失败测试**
  模拟 DataHub 返回非可用状态，验证 Tab 能正确渲染治理告警与刷新按钮，而不是空白或 0% canonical 阻断。

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/unit/test_blocked_tabs_resilience.py -v`
  预期：FAIL。

- [ ] **步骤 3：增强 `macro_monitor_tab.py` 和 `cta_analysis_tab.py` 的容错布局**
  确保即使 DAO 返回空结果集，也呈现框架完整的 KPI 卡片骨架与数据同步操作面板。

- [ ] **步骤 4：运行测试验证**
  运行：`pytest tests/unit/test_blocked_tabs_resilience.py -v`
  预期：PASS。

- [ ] **步骤 5：提交**
  ```bash
  git add src/dash_app/tabs/macro_monitor_tab.py src/dash_app/tabs/cta_analysis_tab.py tests/unit/test_blocked_tabs_resilience.py
  git commit -m "fix(macro,cta): enhance graceful degradation and reload actions for blocked views"
  ```

---

### 任务 4：初始化与绑定真实 Blotter 数据到 `/portfolio` 与 `/xva`

**文件：**
- 修改：`src/dash_app/tabs/portfolio_tab.py`
- 修改：`src/dash_app/tabs/xva_tab.py`
- 测试：`tests/unit/test_portfolio_xva_binding.py`

**接口：**
- 产出：集成 Blotter 种子数据选择器，允许用户选择标准基准组合（如 60/40 Baseline, All-Weather Benchmark, Macro Rates RV Basket），自动完成 ERC 风险平价与 XVA 试算。

- [ ] **步骤 1：编写失败测试**
  测试 `test_portfolio_default_benchmark_loading` 验证默认加载基准组合而非直接抛出未预订交易的警告。

- [ ] **步骤 2：运行测试，确认其失败**
  运行：`pytest tests/unit/test_portfolio_xva_binding.py -v`
  预期：FAIL。

- [ ] **步骤 3：在 Tab 顶部提供“加载机构参考投资组合”的交互入口**
  连接预置的治理投资组合文件，当用户未登录专属 Blotter 时，自动提供真实可回溯的公募基准组合供风险平价与 CVA 分析。

- [ ] **步骤 4：运行测试，确认其通过**
  运行：`pytest tests/unit/test_portfolio_xva_binding.py -v`
  预期：PASS。

- [ ] **步骤 5：提交**
  ```bash
  git add src/dash_app/tabs/portfolio_tab.py src/dash_app/tabs/xva_tab.py tests/unit/test_portfolio_xva_binding.py
  git commit -m "feat(portfolio,xva): add institutional benchmark portfolio presets and clean blotter binding"
  ```

---

### 任务 5：端到端 Playwright 全量审计回归验证

**文件：**
- 修改：`scripts/run_playwright_uat.py`
- 输出：`outputs/ui_tests/remediation_playwright_results.json`

**接口：**
- 产出：对全量 51 条路由进行重新自动化探测，生成 0 崩溃、0 假数据告警的回归报告。

- [ ] **步骤 1：执行 Playwright 全量自动化回归探测**
  运行：`python scripts/run_playwright_uat.py`
  预期：51/51 路由均返回正常 DOM 结构与图表控件，零未捕获异常。

- [ ] **步骤 2：验证回归输出结果**
  检查 `outputs/ui_tests/remediation_playwright_results.json` 确认无阻塞状态。

- [ ] **步骤 3：更新最终交付报告与提交**
  ```bash
  git commit -am "test: record full platform remediation UAT run"
  ```
