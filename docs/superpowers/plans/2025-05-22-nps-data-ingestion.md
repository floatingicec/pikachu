# NPS Data Ingestion Pipeline 实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 创建 `src/data/korea_flows/nps_fetcher.py`，实现 NPS 月度投资组合配置（净流出）数据的获取流水线。

**架构：** 实现符合 DAO 标准的获取器，通过 `loguru` 进行标准日志记录，确保返回包含 'trade_date' 和 'flow_krw_bn' 列的 DataFrame，并遵循数据一致性标准。

**技术栈：** Python, Pandas, loguru, pytest

**规格：** Task 1: Create NPS Data Ingestion Pipeline

## 全局约束
- Path Portability: 使用 `pathlib.Path` 和 `PROJECT_ROOT`。
- DAO-First: 所有数据读取必须通过 DAO 层接口（若有）。
- Logging: 统一使用 `loguru`。
- TDD: 每个组件必须伴随单元测试。
- Max Function Length: 50 行。

---

### 任务 1：创建 NPS 数据获取器脚手架与测试

**文件：**
- 新建：`src/data/korea_flows/nps_fetcher.py`
- 新建：`tests/data/korea_flows/test_nps_fetcher.py`

**接口：**
- 对外产出：`fetch_nps_flows() -> pd.DataFrame`

- [ ] **步骤 1：编写失败的测试**

```python
import pytest
import pandas as pd
from src.data.korea_flows.nps_fetcher import fetch_nps_flows

def test_fetch_nps_flows_returns_dataframe():
    df = fetch_nps_flows()
    assert isinstance(df, pd.DataFrame)
    assert 'trade_date' in df.columns
    assert 'flow_krw_bn' in df.columns
```

- [ ] **步骤 2：运行测试并确认其失败**

运行：`pytest tests/data/korea_flows/test_nps_fetcher.py -v`
预期：FAIL，提示 "ImportError: cannot import name 'fetch_nps_flows'"

- [ ] **步骤 3：编写最小实现**

```python
import pandas as pd
from loguru import logger

def fetch_nps_flows() -> pd.DataFrame:
    logger.info("Fetching NPS portfolio allocation data.")
    # 模拟返回，实际实现需对接DAO
    return pd.DataFrame(columns=['trade_date', 'flow_krw_bn'])
```

- [ ] **步骤 4：运行测试并确认其通过**

运行：`pytest tests/data/korea_flows/test_nps_fetcher.py -v`
预期：PASS

- [ ] **步骤 5：提交**

```bash
git add src/data/korea_flows/nps_fetcher.py tests/data/korea_flows/test_nps_fetcher.py
git commit -m "feat: add nps_fetcher base implementation"
```

### 任务 2：实现 NPS 数据获取逻辑与错误处理

**文件：**
- 修改：`src/data/korea_flows/nps_fetcher.py`
- 修改：`tests/data/korea_flows/test_nps_fetcher.py`

**接口：**
- 依赖输入：`fetch_nps_flows()`

- [ ] **步骤 1：添加错误处理测试**

```python
from unittest.mock import patch
import pytest

def test_fetch_nps_flows_handles_errors():
    with patch('src.data.korea_flows.nps_fetcher.some_dao_call', side_effect=Exception("API Error")):
        with pytest.raises(Exception):
            fetch_nps_flows()
```

- [ ] **步骤 2：更新实现以包含错误处理**

(根据项目DAO标准进行实现)

- [ ] **步骤 3：运行测试并确认其通过**

运行：`pytest tests/data/korea_flows/test_nps_fetcher.py -v`
预期：PASS

- [ ] **步骤 4：提交**

```bash
git add src/data/korea_flows/nps_fetcher.py tests/data/korea_flows/test_nps_fetcher.py
git commit -m "feat: add nps_fetcher error handling"
```
