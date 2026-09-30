# Institutional Audit: Rates and Curve UI Components - Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 对 /rates-rv, /curve-hub, /curve-monitor, /curve-browser 路由对应的 UI 组件进行制度化审计，识别缺陷并报告。

**架构：** 基于项目架构，对各 `_tab.py` 及其关联的 `_engine.py` 进行技术扫描、参数覆盖测试、数据质量校验及逻辑审计。

**技术栈：** Streamlit, Python, Pytest, src.data.dao

**规格：** src/dashboard/*.py, src/dashboard/engines/*.py

## 全局约束

- 必须使用 `src.data.dao` 进行所有数据访问。
- 遵循 `loguru` 标准化日志记录。
- 必须包含重现测试用例。
- 所有的错误 fallback 必须通过 `DataStatus.UNAVAILABLE` 处理。

---

### 任务 1：/rates-rv 审计

**文件：**
- 扫描：`src/dashboard/rates_rv_scanner_tab.py`
- 扫描：`src/dashboard/engines/rates_rv_engine.py`

- [ ] **步骤 1：DOM/Technical 审计**
  - 检查组件生命周期管理，确保 `src.dashboard.utils.cache` 使用正确。
- [ ] **步骤 2：参数扫掠**
  - 编写参数扫描脚本，调用 `rates_rv_engine` 中的公共接口，测试 10-30 个不同输入组合。
- [ ] **步骤 3：数据质量与审计**
  - 验证数据是否通过 `src.data.dao` 获取。
- [ ] **步骤 4：报告缺陷**
  - 记录任何逻辑错误、数据缺失或 UI 故障。

### 任务 2：/curve-hub 审计

**文件：**
- 扫描：`src/dashboard/curve_hub_tab.py`
- 扫描：`src/dashboard/curve_hub_rates_adapter.py`

- [ ] **步骤 1：DOM/Technical 审计**
- [ ] **步骤 2：参数扫掠**
- [ ] **步骤 3：数据质量与审计**
- [ ] **步骤 4：报告缺陷**

### 任务 3：/curve-monitor 审计

**文件：**
- 扫描：`src/dashboard/curve_monitor_tab.py`
- 扫描：`src/dashboard/engines/rates_curve_engine.py`

- [ ] **步骤 1：DOM/Technical 审计**
- [ ] **步骤 2：参数扫掠**
- [ ] **步骤 3：数据质量与审计**
- [ ] **步骤 4：报告缺陷**

### 任务 4：/curve-browser 审计

**文件：**
- 扫描：`src/dashboard/curve_browser_tab.py`
- 扫描：`src/dashboard/engines/curve_browser_engine.py`

- [ ] **步骤 1：DOM/Technical 审计**
- [ ] **步骤 2：参数扫掠**
- [ ] **步骤 3：数据质量与审计**
- [ ] **步骤 4：报告缺陷**
