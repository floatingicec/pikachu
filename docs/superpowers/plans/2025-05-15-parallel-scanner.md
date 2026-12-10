# 并行扫描引擎实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现并测试 `ParallelScanner` 类，利用 `concurrent.futures.ProcessPoolExecutor` 并行化季节性扫描任务，提高处理效率并确保鲁棒性。

**架构：**
1.  `ParallelScanner` 将负责 ticker 分区与进程池管理。
2.  每个 worker 进程实例化 `SeasonalityScanner` 并处理子集。
3.  通过 `UnifiedDAO` 检查状态，并在异常时记录日志并跳过。

**技术栈：** `python`, `concurrent.futures`, `pandas`, `loguru`, `pytest`。

**规格：** 需遵循 "Institutional Audit Compliance"，使用 `loguru` 记录日志，接入 `UnifiedDAO`。

## 全局约束
- 必须使用 `src.data.dao` 进行所有数据访问。
- 必须使用 `loguru` 记录日志（trace-id 传播）。
- 所有功能均需包含 `pytest` 覆盖。
- 严格遵循 50 行函数长度限制。

---

### 任务 1：创建 ParallelScanner 基础实现

**文件：**
- 新建：`src/strategies/parallel_scanner.py`
- 修改：`src/core/dao/registry.py` (确保 ticker 可解析)

**接口：**
- 对外产出：`ParallelScanner.scan(tickers: List[str]) -> pd.DataFrame`

- [ ] **步骤 1：编写测试 (TDD)**
在 `tests/strategies/test_parallel_scanner.py` 中编写针对 `ParallelScanner.scan` 的测试用例，传入少量 ticker 并断言返回类型为 `pd.DataFrame`。

- [ ] **步骤 2：运行测试并确认其失败**
运行：`pytest tests/strategies/test_parallel_scanner.py`
预期：ImportError 或 AttributeError (类不存在)。

- [ ] **步骤 3：编写最小实现**
在 `src/strategies/parallel_scanner.py` 中实现 `ParallelScanner`，使用 `ProcessPoolExecutor` 处理简单的映射函数。

- [ ] **步骤 4：运行测试并确认其通过**
预期：PASS。

- [ ] **步骤 5：提交**

### 任务 2：实现健壮的错误处理与 Circuit Breaker

**文件：**
- 修改：`src/strategies/parallel_scanner.py`

**接口：**
- 依赖输入：`UnifiedDAO` 状态检查。

- [ ] **步骤 1：添加测试用例 (TDD)**
添加测试以验证当某个 ticker 处理失败时，扫描过程是否会继续而非崩溃，并记录了日志。

- [ ] **步骤 2：运行测试并确认其失败**
预期：测试失败，任务因 ticker 异常崩溃。

- [ ] **步骤 3：实现错误处理逻辑**
在 worker 函数中添加 `try-except`，集成 `loguru` 记录错误，并在扫描前调用 `UnifiedDAO` 检查。

- [ ] **步骤 4：运行测试并确认其通过**
预期：PASS。

- [ ] **步骤 5：提交**

### 任务 3：性能基准测试

**文件：**
- 新增：`tests/benchmarks/benchmark_parallel_scanner.py`

- [ ] **步骤 1：创建性能测试脚本**
编写一个脚本，使用约 50 个 ticker 执行全扫描，并记录执行时间。

- [ ] **步骤 2：运行性能测试**
记录基准数据，验证并行化带来的性能提升（与单进程比较）。

- [ ] **步骤 3：提交**

---

**计划已完成并保存至 `docs/superpowers/plans/2025-05-15-parallel-scanner.md`。两种执行方式：**

**1. 子代理驱动（推荐）**——每个任务分发全新子代理，任务间进行评审，迭代更快

**2. 内联执行**——在当前会话中使用 executing-plans 批量执行，设置检查点

**请选择哪种方式？**
