# Kronos Tab 审计实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 对 `src/dashboard/kronos_tab.py` 进行技术健康审计、压力测试及合规性评估，并输出符合 `audit_discovery_report.json` 模式的审计报告。

**架构：** 使用动态脚本进行界面模拟与参数扫描，通过 `streamlit` 的页面上下文评估其健康度，对异常进行分类整理。

**技术栈：** Python, Streamlit, Pytest, JSON Schema 验证

**规格：** 基于项目编码标准与机构财务审计基准（如数据校验、硬编码限制、错误处理）。

## 全局约束

- 严禁硬编码市场数据逻辑；必须通过 `src.data.dao` 获取。
- 必须包含详细的异常处理与回退机制。
- 参数化 SQL 查询与数据访问必须符合 `src.data` 接口。
- 所有 UI 组件必须支持有效输入验证。
- 最终审计报告必须匹配 `audit_discovery_report.json` 架构。

---

### 任务 1：技术健康审计（DOM/UI）

**文件：**
- 审计脚本：`scripts/audit_ui.py`
- 目标文件：`src/dashboard/kronos_tab.py`

**步骤：**
- [ ] **步骤 1：创建 UI 审计器，模拟 Streamlit 会话并检查页面布局与控件**
- [ ] **步骤 2：执行并检查是否存在 layout 异常或非预期的竞态条件**
- [ ] **步骤 3：提交审计结果作为 JSON 的一部分**

### 任务 2：Parametric Stress Tests

**文件：**
- 测试脚本：`scripts/stress_test_kronos.py`
- 目标文件：`src/dashboard/kronos_tab.py`

**步骤：**
- [ ] **步骤 1：定义 10-30 组输入集合（ticker, engine, lookback, horizon, temp, samples）**
- [ ] **步骤 2：使用模拟环境调用 `render_kronos_tab` 逻辑**
- [ ] **步骤 3：捕获并记录所有 Exception 或 DataStatus.UNAVAILABLE 警告**

### 任务 3：财务 sanity 与合规性审计

**文件：**
- 校验脚本：`scripts/audit_compliance.py`

**步骤：**
- [ ] **步骤 1：针对 forecast 逻辑进行边界校验（负价格、极端波动率、无效时间跨度）**
- [ ] **步骤 2：核实 DAO 数据访问模式是否符合 canonical symbology**
- [ ] **步骤 3：验证是否违反了“Zero Hardcoded Policy Rates”或其它约束**

### 任务 4：生成最终报告

**文件：**
- 产出文件：`outputs/audit_discovery_report.json`

**步骤：**
- [ ] **步骤 1：聚合所有任务中的发现，分类缺陷**
- [ ] **步骤 2：验证 JSON 格式是否符合审计报告 Schema**
- [ ] **步骤 3：发出完成信号**
