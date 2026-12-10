# Seasonality Fan Chart & Institutional Regime Analytics Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 `superpower-subagent-driven-development` 或 `superpower-executing-plans` 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 将 Seasonality Scanner 升级为机构级分析工具，支持 5-阶段 Fed 周期过滤、Z-Score 统计分析及多年度累计收益可视化。

**架构：**
- **CycleDetector**: 提供上下文感知（Hiking/Cutting/Plateau），集成入 Scanner Filter。
- **Z-Score Logic**: 实现基于 Lookback 的统计 significance 计算，同时支持 Global/State-Aware 模式。
- **Visualization**: 利用 `plotly.graph_objects` 构建交互式 Fan Chart，对比当前年份与季节性基准，支持历史年份切换。

**技术栈：** `pandas`, `numpy`, `plotly`, `streamlit` (UI)

**规格：** `docs/superpowers/specs/2026-09-27-seasonality-fan-chart-design.md` (已建立)

---

## 全局约束

- **Institutional Audit Compliance**: 需保持 4 门限（精度、效用、稳健性、健全性）。
- **TDD (Test-Driven Development)**: 所有新 metric 计算需附带单元测试。
- **Circuit Breaker**: DAO 层使用 `.require_usable()`。
- **Explainability**: UI 必须通过标签显示当前 Regime 与 Z-Score 的经济解释。

---

### 任务 1：计算引擎升级 (Stats & Regime)

**文件：**
- 修改：`src/strategies/seasonality_scanner.py`
- 修改：`src/strategies/cycle_detector.py`

**接口：**
- 依赖输入：`cycle_detector.get_rate_cycle_state()`
- 对外产出：`SeasonalityScanner.scan_market` 新增 `regime_filter` 参数。

- [ ] **步骤 1：在 `SeasonalityScanner` 中实现 Z-Score 计算**
  在 `_compute_window_metrics` 内部增加 `z_score = (current_ret - historical_mean) / historical_std`。

- [ ] **步骤 2：注入 Regime 过滤逻辑**
  在 `scan_ticker` 中，若 `regime_filter` 存在，则校验当前周期是否在允许列表中。

- [ ] **步骤 3：提交**

```bash
git add src/strategies/seasonality_scanner.py src/strategies/cycle_detector.py
git commit -m "feat: add Z-score and regime-based filtering to scanner"
```

### 任务 2：可视化 Fan Chart 构建

**文件：**
- 修改：`src/dashboard/seasonality_tab.py`

**接口：**
- 依赖输入：`scanner.get_chart_data()` 返回的 DataFrame。
- 对外产出：交互式 `plotly` 图表。

- [ ] **步骤 1：实现多年度覆盖逻辑**
  更新 `_plot_seasonal_chart`，使其处理多年份 `chart_data` 映射，并增加历史年份交互式 Toggle。

- [ ] **步骤 2：添加 Z-Score UI 显示**
  在 `_render_drill_chart` 中增加 Z-Score 的 metric 指标展示。

- [ ] **步骤 3：实现 RadioButton 切换全局/阶段 Z-Score**
  增加 Streamlit radio 选项以切换 Z-Score 计算上下文（Global vs State-Aware）。

- [ ] **步骤 4：提交**

```bash
git add src/dashboard/seasonality_tab.py
git commit -m "feat: implement interactive seasonality fan chart"
```

---

**计划已完成。两种执行方式：**

**1. 子代理驱动（推荐）**——每个任务分发全新子代理，任务间进行评审，迭代更快

**2. 内联执行**——在当前会话中使用 executing-plans 批量执行，设置检查点

**请选择哪种方式？**