# DAO 性能优化与请求聚合实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 通过增强 `QueryCoordinator` 的请求聚合（Coalescing）机制和优化锁竞争，解决高并发下的数据库写压力问题。

**架构：** 在 `QueryCoordinator` 中引入 `Future` 等待机制，当检测到已有同类 `_Flight` 时，共享其结果而非串行排队；同时优化发布过程，减小事务范围。

**技术栈：** Python, `concurrent.futures`, `threading`, SQLAlchemy.

**规格：** Pikachu 统一数据访问架构 (DAO)

## 全局约束
- 保持 `Atomic Publication` (数据治理要求) 不变。
- `QueryCoordinator` 的接口签名必须保持完全兼容。
- 必须通过单元测试验证请求聚合效果。

---

## 任务拆解

### 任务 1：编写并发 refresh 导致锁竞争的压力测试
**文件：** `tests/data/dao/test_query_contention.py`
**接口：** 使用 `ThreadPoolExecutor` 并发调用 `QueryCoordinator.refresh(force=True)`。

- [ ] **步骤 1：编写测试**
创建一个测试用例，同时启动 5 个线程调用 `refresh`，验证在高并发下 `REFRESH_WAIT_TIMEOUT` 或 `PUBLICATION_IN_PROGRESS` 警告的产生情况。
- [ ] **步骤 2：运行测试并确认失败**
运行 `pytest tests/data/dao/test_query_contention.py`，预期在高并发下出现竞争导致的写入延迟异常。

### 任务 2：实现 QueryCoordinator 的请求聚合优化
**文件：** `src/data/access/query.py`

- [ ] **步骤 1：修改 `_run_refresh` 与 `history` 逻辑**
在 `QueryCoordinator.history` 中，增强 `_Flight` 的等待逻辑。若 `flight` 已存在，后续调用不应简单挂起等待，而应能直接链接到现有的 `future` 结果，并增加 `participants` 计数以防止过早退出。
- [ ] **步骤 2：优化 `publish_version` 事务范围**
修改 `MariaDBMarketStore.publish_version`，将 staging table 的创建与实际数据搬运分开，缩短主表锁的时间。

### 任务 3：验证聚合性能
- [ ] **步骤 1：运行压力测试**
运行 `pytest tests/data/dao/test_query_contention.py`，确认在高并发下通过聚合请求，不再出现重复的 staging table 操作，且整体耗时降低。
- [ ] **步骤 2：提交**
提交所有改进。

---

**计划已完成。两种执行方式：**

**1. 子代理驱动（推荐）**——每个任务分发全新子代理，任务间进行评审，迭代更快

**2. 内联执行**——在当前会话中使用 `executing-plans` 批量执行，设置检查点

**请选择哪种方式？**