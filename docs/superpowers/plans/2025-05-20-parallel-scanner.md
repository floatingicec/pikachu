# Parallel Execution Engine Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现 `ParallelScanner` 以支持基于 `concurrent.futures.ProcessPoolExecutor` 的多进程 universe-scale 季节性扫描。

**架构：** 使用多进程并行化 `SeasonalityScanner`，整合 `UnifiedDAO` 熔断机制，并通过性能基准测试验证。

**技术栈：** `concurrent.futures`, `pandas`, `loguru`, `UnifiedDAO` (core.dao).

**规格：** Task 2 of 'Seasonal Universe-Scale Implementation Plan'.

## 全局约束

- **DAO-First**: 必须使用 `src.data.dao` 获取数据，严禁原始 SQL。
- **Circuit Breaker**: 若 `UnifiedDAO` 连接不可用，严禁初始化工作进程。
- **TDD**: 所有代码必须先有失败测试。
- **Logging**: 使用 `loguru` 进行标准观测。
- **Performance**: 执行前必须运行基于子集的性能基准测试。

---

### 任务 1：定义 `ParallelScanner` 接口与错误处理测试

**文件：**
- 新建：`src/strategies/parallel_scanner.py`
- 新建：`tests/strategies/test_parallel_scanner.py`

**接口：**
- 对外产出：`ParallelScanner.scan(tickers: List[str]) -> pd.DataFrame`

- [ ] **步骤 1：编写测试以验证并行扫描的错误处理**

```python
import pytest
import pandas as pd
from src.strategies.parallel_scanner import ParallelScanner

def test_parallel_scanner_handles_error():
    # 模拟单个 ticker 失败
    tickers = ["AAPL", "FAIL_TICKER", "MSFT"]
    scanner = ParallelScanner()
    # 预期的行为是返回成功 ticker 的结果，并记录错误
    results = scanner.scan(tickers)
    assert "AAPL" in results.index
    assert "MSFT" in results.index
    assert "FAIL_TICKER" not in results.index
```

- [ ] **步骤 2：验证测试失败**

运行：`pytest tests/strategies/test_parallel_scanner.py`
预期：FAIL，`ImportError` 或 `AttributeError`。

- [ ] **步骤 3：最小化实现 `ParallelScanner`**

```python
import pandas as pd
from concurrent.futures import ProcessPoolExecutor
from loguru import logger
from src.core.dao.registry import UnifiedDAO

class ParallelScanner:
    def scan(self, tickers: list[str]) -> pd.DataFrame:
        if not UnifiedDAO.is_connected():
            logger.error("DAO not connected, aborting.")
            return pd.DataFrame()
        
        results = []
        with ProcessPoolExecutor() as executor:
            # 简化实现
            for ticker in tickers:
                try:
                    # 假设这里调用了 SeasonalityScanner
                    results.append(pd.Series(name=ticker)) 
                except Exception as e:
                    logger.error(f"Failed {ticker}: {e}")
        return pd.concat(results, axis=1).T
```

- [ ] **步骤 4：验证通过**

预期：PASS。

---

### 任务 2：实现性能基准测试与完整并行化

**文件：**
- 修改：`src/strategies/parallel_scanner.py`
- 修改：`tests/strategies/test_parallel_scanner.py`

**接口：**
- 对外产出：`ParallelScanner.benchmark(tickers: List[str])`

- [ ] **步骤 1：添加基准测试用例**

```python
import time
def test_parallel_scanner_performance():
    scanner = ParallelScanner()
    tickers = ["AAPL"] * 10 # 子集
    start = time.time()
    scanner.scan(tickers)
    duration = time.time() - start
    assert duration < 5.0 # 假设约束
```

- [ ] **步骤 2：运行并观察失败（或性能不达标）**

- [ ] **步骤 3：完善并行化实现与性能基准**

```python
# 在 ParallelScanner 中完善 executor 使用
def scan(self, tickers: list[str]) -> pd.DataFrame:
    # ... 熔断 ...
    futures = {executor.submit(self._run_scan, t): t for t in tickers}
    # ... 收集结果 ...
```

- [ ] **步骤 4：验证通过与提交**
