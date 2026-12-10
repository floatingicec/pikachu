# 实施计划：标准化日志记录中间件

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现 `loguru` 标准化日志记录，为所有 DAO 和 engine 操作提供 institutional-grade 可追溯性。

**架构：**
1. 定义核心日志配置（`src/core/logging_setup.py`）。
2. 利用 `contextvars` 在请求级别注入 `trace_id`。
3. 改造 DAO 基类 (`src/data/dao/base.py`) 和核心引擎 (`rates_rv_engine.py`, `fxvol_engine.py`) 以使用该日志记录器。

**技术栈：** `loguru`, `contextvars`, `pytest`

## 全局约束
- 必须遵循 `loguru` 标准接口。
- 必须通过 `contextvars` 传播 `trace_id`。
- DAO 和 Engine 操作日志必须包含 `trace_id`。
- 所有功能代码编写前必须先编写测试。

---

### 任务 1：创建测试套件并定义预期行为

**文件：**
- 新建：`tests/test_logging.py`

**内容：**
- [ ] **步骤 1：编写失败的测试**
定义测试，检查 log 输出中是否包含 `trace_id` 以及 log level。

### 任务 2：实现标准化日志记录器

**文件：**
- 新建：`src/core/logging_setup.py`

**内容：**
- [ ] **步骤 1：编写核心代码**
使用 `loguru` 和 `contextvars` 设置带有 `trace_id` 过滤器的 Logger。

- [ ] **步骤 2：验证测试通过**
运行 `pytest tests/test_logging.py` 确保其通过。

### 任务 3：重构 DAO 和 Engines

**文件：**
- 修改：`src/data/dao/base.py`
- 修改：`src/pricing/rates_rv_engine.py` (假设路径)
- 修改：`src/pricing/fxvol_engine.py` (假设路径)

**内容：**
- [ ] **步骤 1：将现有 logger 替换为标准 logger**
- [ ] **步骤 2：验证所有组件的日志记录功能**
运行相关引擎测试，确保日志中携带 `trace_id`。
