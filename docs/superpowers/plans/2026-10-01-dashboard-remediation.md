# Pikachu Dashboard Remediation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 逐项执行本计划。

**目标：** 解决 UAT 中发现的高优先级缺陷，增强系统健壮性与可用性。

### 任务 1：实现 UnifiedDAO 数据获取 CircuitBreaker

**状态：已完成**
- 测试：`tests/data/test_circuit_breaker.py` 通过
- 实现：`UnifiedDAO` 成功集成 CircuitBreaker

### 任务 2：实现 FXVol strike 输入校验

**状态：已完成**
- 测试：`tests/pricing/test_fxvol_validation.py` 通过
- 实现：`fxvol_tab.py` UI 校验与 `option_strategy_builder.py` 逻辑校验均已上线

### 任务 3：优化 Qlib 模型路径发现

**状态：已完成**
- 测试：`tests/dashboard/test_qlib_path.py` 通过
- 实现：路径自动扫描逻辑已集成到 `equity_tab.py`
