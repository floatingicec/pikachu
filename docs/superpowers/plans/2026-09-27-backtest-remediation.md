# Backtest Data Adapter Remediation Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 `superpower-subagent-driven-development` 或 `superpower-executing-plans` 按任务逐项执行本计划。

**目标：** 修复 `BacktestData` 与 `strategy.generate_signals` 之间的 NumPy/DataFrame 数据结构不匹配问题。

**架构：**
- **Adapter Layer**: 在 `src/backtest/strategy.py` 中引入显式的数据转换器，确保引擎接收到的数据列总是 `pd.DataFrame` 而非 `numpy.ndarray`。
- **Contract Enforcement**: 在 DAO 导出层添加类型检查。

**技术栈：** `pandas`, `numpy`, `pytest`

**规格：** `docs/superpowers/specs/2026-09-27-backtest-remediation.md`

---

## 全局约束

- **Type Safety**: 禁止隐式转换 NumPy 数组为 DataFrame。必须使用显式构造。
- **DAO-First**: 修正必须在 Adapter 层，不可绕过数据访问层。

---

### 任务 1：修复数据适配器 (Data Adapter Fix)

**文件：**
- 修改：`src/backtest/strategy.py`
- 修改：`src/strategies/backtest_adapters.py`

**接口：**
- 输入：`BacktestData` 输出
- 产出：统一的 `pd.DataFrame` 信号生成输入

- [ ] **步骤 1：编写重现失败测试**
  在 `tests/backtest/test_adapter_fix.py` 中模拟加载 `SPX Index` 数据并尝试触发信号生成，断言数据类型为 `DataFrame`。

- [ ] **步骤 2：在 `strategy.py` 添加防御性转换**
  在 `generate_signals` 中添加逻辑：若 `self.data` 为 `ndarray`，强制转换为带有正确列名的 `DataFrame`。

- [ ] **步骤 3：提交**

```bash
git add src/backtest/strategy.py src/strategies/backtest_adapters.py
git commit -m "fix: enforce DataFrame type in backtest adapter layer"
```

---

**计划已完成。两种执行方式：**

**1. 子代理驱动（推荐）**——每个任务分发全新子代理，任务间进行评审，迭代更快

**2. 内联执行**——在当前会话中使用 executing-plans 批量执行，设置检查点

**请选择哪种方式？**
