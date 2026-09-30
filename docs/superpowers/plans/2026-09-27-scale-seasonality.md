# Seasonality Universe-Scale Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 `superpower-subagent-driven-development` 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现全库范围的季节性扫描，通过后台并行计算与持久化存储实现 30s+ 的异步扫描吞吐。

**架构：**
- **Data Mart**: 在 MariaDB 中创建 `market.seasonality_metrics` 表，缓存所有资产的季节性扫描结果。
- **Parallel Engine**: 引入 `concurrent.futures.ProcessPoolExecutor` 实现多核并行扫描，支持跨资产类别的大规模数据摄入。
- **Governance**: 季节性标签页从 Data Mart 读取，若数据超期，自动调用异步刷新任务。

**技术栈：** `concurrent.futures`, `sqlalchemy`, `pandas`, `dash`

---

## 全局约束

- **Institutional Audit Compliance**: 需保持 4 门限（精度、效用、稳健性、健全性）。
- **DAO-First**: 所有数据读取必须通过 `SeasonalityMetricsStore` DAO 服务。
- **Circuit Breaker**: DAO 层使用 `.require_usable()`。
- **Portability**: 遵循 `PROJECT_ROOT` 路径约定。

---

### 任务 1：季节性数据仓储 (Seasonality Data Mart)

**文件：**
- 新建：`src/data/access/providers/seasonality_store.py`
- 修改：`src/data/access/facade.py`

**接口：**
- 输入：`SeasonalityMetricsStore` 结构定义 (Ticker, Window, Hit, Sharpe, Z, Phase, UpdatedAt)
- 产出：`dao.seasonality.get_all_metrics()` 与 `dao.seasonality.update_metrics(df)`

- [ ] **步骤 1：定义 Schema 并编写 SeasonalityMetricsStore**
  创建数据库表结构，编写 `save` 和 `load` 逻辑。

- [ ] **步骤 2：在 UnifiedDAO 注册该 store**
  修改 `facade.py` 使季节性数据成为一级 DAO 实体。

- [ ] **步骤 3：提交**

```bash
git add src/data/access/providers/seasonality_store.py src/data/access/facade.py
git commit -m "feat: implement seasonality metrics data mart"
```

### 任务 2：并行扫描引擎 (Parallel Scanner)

**文件：**
- 新建：`src/strategies/parallel_scanner.py`

**接口：**
- 输入：`tickers: list[str]`
- 产出：`ParallelScanner.run_all()` (返回合并后的 DataFrame)

- [ ] **步骤 1：实现多进程扫描逻辑**
  编写封装 `ProcessPoolExecutor` 的代码，通过将 ticker 列表分块，并行执行 `SeasonalityScanner.scan_ticker`。

- [ ] **步骤 2：编写并行测试单元**
  确保扫描过程中不出现进程竞争或数据库写入锁。

- [ ] **步骤 3：提交**

```bash
git add src/strategies/parallel_scanner.py
git commit -m "feat: implement parallel seasonality scanner engine"
```

### 任务 3：Dash 交互集成

**文件：**
- 修改：`src/dash_app/tabs/seasonality_tab.py`

**接口：**
- 输入：Data Mart metrics
- 产出：刷新按钮 -> 异步 Trigger；表格展示 -> Data Mart 内容

- [ ] **步骤 1：重构 UI 数据源**
  将 `render_seasonality_scanner` 修改为默认从 `dao.seasonality.get_all_metrics()` 读取数据。

- [ ] **步骤 2：实现异步触发逻辑**
  当“刷新全量扫描”点击时，通过 `admin.refresh` 触发后台异步扫描任务。

- [ ] **步骤 3：提交**

```bash
git add src/dash_app/tabs/seasonality_tab.py
git commit -m "feat: integrate full-universe scanner into UI"
```

---

**计划已保存。两种执行方式：**

**1. 子代理驱动（推荐）**——每个任务分发全新子代理，任务间进行评审，迭代更快

**2. 内联执行**——在当前会话中使用 executing-plans 批量执行，设置检查点

**请选择哪种方式？**
