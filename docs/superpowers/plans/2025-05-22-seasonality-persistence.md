# Seasonality Persistence Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现 `SeasonalityMetricsStore` DAO 服务，管理 `market.seasonality_metrics` 表，并暴露在 `dao.seasonality` 下。

**架构：**
- 使用 `sqlalchemy` 定义 `SeasonalityMetrics` 模型。
- 实现 `SeasonalityMetricsStore` DAO 封装，包含线程安全的写入方法。
- 集成 `require_usable()` 机制作为读取层断路器。
- 在 `UnifiedDAO` 门面中挂载。

**技术栈：** `sqlalchemy`, `pytest`, `loguru`

**规格：** 
- 表名: `market.seasonality_metrics`
- 列: `ticker` (str), `window` (int), `hit_rate` (float), `sharpe` (float), `z_score` (float), `phase` (str), `updated_at` (datetime)
- DAO-First 原则：不进行原始 SQL 操作。

## 全局约束

- 所有路径使用 `PROJECT_ROOT`。
- DAO 必须进行 circuit breaker 封装。
- 必须包含 `pytest` 单元测试。
- 使用 `loguru` 进行日志记录。

---

### 任务 1：定义模型与测试框架

**文件：**
- 新建：`src/data/access/providers/seasonality_store.py`
- 新建：`tests/data/access/test_seasonality_store.py`

**接口：**
- 输出：`SeasonalityMetrics` SQLAlchemy 模型定义。

- [ ] **步骤 1：编写测试模型定义（红色阶段）**

```python
# tests/data/access/test_seasonality_store.py
import pytest
from src.data.access.providers.seasonality_store import SeasonalityMetrics

def test_model_fields():
    model = SeasonalityMetrics(ticker="AAPL", window=30, hit_rate=0.6, sharpe=1.2, z_score=0.5, phase="Hiking")
    assert model.ticker == "AAPL"
    assert model.window == 30
```

- [ ] **步骤 2：运行测试并确认失败**

运行：`pytest tests/data/access/test_seasonality_store.py`
预期：`ImportError` 或 `AttributeError`。

- [ ] **步骤 3：编写最小实现**

```python
# src/data/access/providers/seasonality_store.py
from sqlalchemy import Column, String, Integer, Float, DateTime
from sqlalchemy.ext.declarative import declarative_base
import datetime

Base = declarative_base()

class SeasonalityMetrics(Base):
    __tablename__ = 'market.seasonality_metrics'
    ticker = Column(String, primary_key=True)
    window = Column(Integer, primary_key=True)
    hit_rate = Column(Float)
    sharpe = Column(Float)
    z_score = Column(Float)
    phase = Column(String)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow)
```

- [ ] **步骤 4：运行测试确认通过**

---

### 任务 2：实现 DAO 与断路器封装

**文件：**
- 修改：`src/data/access/providers/seasonality_store.py`

**接口：**
- 输入：`SeasonalityMetrics` 模型
- 输出：`SeasonalityMetricsStore` 类，包含 `get` 和 `upsert` 方法。

- [ ] **步骤 1：编写测试 DAO 写入能力**

```python
# tests/data/access/test_seasonality_store.py (追加)
from src.data.access.providers.seasonality_store import SeasonalityMetricsStore

def test_store_upsert():
    store = SeasonalityMetricsStore()
    store.upsert("AAPL", 30, 0.6, 1.2, 0.5, "Hiking")
    data = store.get("AAPL", 30)
    assert data.hit_rate == 0.6
```

- [ ] **步骤 2：运行测试确认失败**

- [ ] **步骤 3：编写 DAO 实现**

(包含 `require_usable()` 装饰器，线程安全写入)

---

### 任务 3：Facade 挂载

**文件：**
- 修改：`src/data/access/facade.py`

**接口：**
- 输出：`dao.seasonality` 属性。

- [ ] **步骤 1：修改 Facade 挂载**

(将 `SeasonalityMetricsStore` 实例化并挂载到 `UnifiedDAO` 属性中)

---

### 验证交接

计划已创建。

**1. 子代理驱动（推荐）**

**2. 内联执行**

请选择？
