# Institutional Audit: Route Analysis Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 对路由 `/vision-quant`, `/demark`, `/signal-radar` 进行机构级技术与效用审计，并产出 JSON 格式的缺陷报告。

**架构：** 利用已有的测试工具与审计脚本对目标路由进行动态分析、参数扫瞄与数据质量校验。

**技术栈：** Python, pytest, Playwright, DSH 审计工具。

**规格：** 依据 `MASTER_GOAL.md` 与机构审计标准执行。

## 全局约束

- 严守 `src/data/dao` 访问原则。
- 使用 `loguru` 记录审计轨迹。
- 所有输出必须经过 `pytest` 覆盖率校验或脚本验证。

---

### 任务 1：/vision-quant 审计

**文件：**
- 审计逻辑：`scripts/deep_council_audit_runner.py`
- 核心代码：`src/vision_quant/scorer.py`
- UI 适配：`src/dash_app/tabs/vision_quant_tab.py`

**接口：**
- 对外产出：`outputs/audit/vision_quant_audit.json`

- [ ] **步骤 1：执行技术与数据质量检查**

运行 `python scripts/deep_council_audit_runner.py --route /vision-quant`
验证：确认 AI 评分逻辑是否存在数据空缺，评分组件是否返回预期 JSON。

- [ ] **步骤 2：参数扫瞄与效用校验**

使用 `pytest tests/test_dash_callbacks_execution.py` 验证回调响应。

- [ ] **步骤 3：记录缺陷**

将发现的异常记录到 `outputs/audit/vision_quant_audit.json`。

### 任务 2：/demark 审计

**文件：**
- 审计逻辑：`scripts/deep_council_audit_runner.py`
- 核心代码：`src/pricing/demark.py`
- UI 适配：`src/dash_app/tabs/demark_tab.py`

**接口：**
- 对外产出：`outputs/audit/demark_audit.json`

- [ ] **步骤 1：执行 TD Sequential 逻辑审计**

运行 `python scripts/deep_council_audit_runner.py --route /demark`

- [ ] **步骤 2：数据回溯测试**

调用 `src/pricing/demark.py` 进行 30 个品种的输入扫瞄。

- [ ] **步骤 3：记录缺陷**

记录到 `outputs/audit/demark_audit.json`。

### 任务 3：/signal-radar 审计

**文件：**
- 审计逻辑：`scripts/deep_council_audit_runner.py`
- 核心代码：`src/strategies/signal_registry.py`
- UI 适配：`src/dash_app/tabs/signal_radar_tab.py`

**接口：**
- 对外产出：`outputs/audit/signal_radar_audit.json`

- [ ] **步骤 1：验证信号联动**

验证 `/signal-radar` 是否正确摄取了来自 `/demark` 和 `/vision-quant` 的信号。

- [ ] **步骤 2：记录缺陷**

记录到 `outputs/audit/signal_radar_audit.json`。

### 任务 4：产出最终报告

- [ ] **步骤 1：汇总报告**

合并所有 JSON 缺陷为最终数组。
