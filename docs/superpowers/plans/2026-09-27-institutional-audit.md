# Institutional Audit Plan for Macro and Data Routes

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 对 /macro-monitor, /macro-surprise, /macro-alert, /data-analysis 路由进行机构级审计。

**架构：**
- 每个路由对应一个 Streamlit Tab (`src/dashboard/macro_monitor_tab.py`, `src/dashboard/macro_surprise_tab.py`, `src/dashboard/macro_alert_tab.py`, `src/dashboard/data_analysis_tab.py`)。
- 审计包含：DOM/技术审计、参数敏感性测试、数据质量检查、基准测试、工具可用性评估、诊断记录。

**技术栈：** Python, Streamlit, Pytest, Pandas, Numpy

**规格：** 需遵循 PIKACHU 项目 V2.0.0 规范，DAO-First 原则，Circuit Breaker 模式。

## 全局约束

- 严禁硬编码路径。
- 所有数据请求必须通过 `src.data.dao`。
- 所有审计日志必须通过 `loguru`。
- 零模拟/合成数据，缺失数据必须返回 `DataStatus.UNAVAILABLE`。

---

### 任务 1：/macro-monitor 路由审计

**文件：**
- 审计：`src/dashboard/macro_monitor_tab.py`
- 支撑：`src/risk/global_liquidity_monitor.py` (假设为数据源)

- [ ] **步骤 1：DOM/技术审计**
    检查 Streamlit 组件布局逻辑，确保 Circuit Breaker 覆盖数据获取。
- [ ] **步骤 2：参数敏感性测试 (10-30 次)**
    使用 `pytest` 编写测试，模拟不同时间窗口参数。
- [ ] **步骤 3：数据质量检查**
    运行数据读取验证，确保未触发异常。
- [ ] **步骤 4：基准测试**
    对比内部数据与外部公开宏观指标。
- [ ] **步骤 5：可用性 Audit**
    验证 UI 响应度与数据加载时长。
- [ ] **步骤 6：记录缺陷**
    写入 JSON 报告。

### 任务 2：/macro-surprise 路由审计

**文件：**
- 审计：`src/dashboard/macro_surprise_tab.py`
- 支撑：`src/risk/macro_surprise_monitor.py`

- [ ] **步骤 1-6：参照任务 1 的执行逻辑**

### 任务 3：/macro-alert 路由审计

**文件：**
- 审计：`src/dashboard/macro_alert_tab.py`
- 支撑：`src/risk/macro_alert_logic.py`

- [ ] **步骤 1-6：参照任务 1 的执行逻辑**

### 任务 4：/data-analysis 路由审计

**文件：**
- 审计：`src/dashboard/data_analysis_tab.py`
- 支撑：`src/risk/vol_analyzer.py`

- [ ] **步骤 1-6：参照任务 1 的执行逻辑**

### 任务 5：汇总审计报告

**文件：**
- 产出：`outputs/audit_report_2026-09-27.json`

- [ ] **步骤 1：聚合所有子任务的缺陷 JSON**
- [ ] **步骤 2：输出最终 JSON 数组**
