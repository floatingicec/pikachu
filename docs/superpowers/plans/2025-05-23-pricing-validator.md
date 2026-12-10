# PricingValidator 实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现一个 `PricingValidator` 类，用于在 FX/Equity 期权定价中执行无套利边界校验。

**架构：**
- 新增 `src/pricing/validation.py` 定义 `PricingValidator`。
- 新增 `tests/test_pricing_validation.py` 进行单元测试。
- 修改 `src/dashboard/engines/fxvol_engine.py` 和 `src/pricing/option_pricing_engine.py` 以集成校验逻辑。
- 采用异常处理机制，引擎层捕获校验失败并转化为 UI 可读的 institution-level 错误信息。

**技术栈：** Python, Pytest.

**规格：** 严格遵循无套利原则校验输入，必须 raise `ValueError` 供上层处理。

## 全局约束

- 所有公共函数必须包含类型提示。
- 异常信息必须描述具体的不合理参数。
- 遵循 50 行函数长度限制。
- 使用 `pytest` 进行测试。

---

### 任务 1：创建 PricingValidator 并编写测试

**文件：**
- 新建：`src/pricing/validation.py`
- 新建：`tests/test_pricing_validation.py`

**接口：**
- `PricingValidator.validate(vol: float, skew: float, price: float)` -> `None` (Raises ValueError)

- [ ] **步骤 1：编写失败的测试**
- [ ] **步骤 2：实现 PricingValidator 类**
- [ ] **步骤 3：验证测试通过**

### 任务 2：集成到引擎层

**文件：**
- 修改：`src/dashboard/engines/fxvol_engine.py`
- 修改：`src/pricing/option_pricing_engine.py`

**接口：**
- 引擎方法在输入参数时调用 `PricingValidator.validate()`。

- [ ] **步骤 1：在 `fxvol_engine.py` 中引入校验**
- [ ] **步骤 2：在 `option_pricing_engine.py` 中引入校验**
- [ ] **步骤 3：完善错误拦截逻辑**

---

**计划已完成并保存至 `docs/superpowers/plans/2025-05-23-pricing-validator.md`。两种执行方式：**

**1. 子代理驱动（推荐）**——每个任务分发全新子代理，任务间进行评审，迭代更快

**2. 内联执行**——在当前会话中使用 executing-plans 批量执行，设置检查点

**请选择哪方式？**
