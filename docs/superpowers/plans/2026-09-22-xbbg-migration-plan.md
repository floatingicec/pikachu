# Bloomberg Integration: Migration from pdblp to xbbg Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 将 Bloomberg API 基础架构从 `pdblp` 迁移至 `xbbg`，确保 `RatesCurveEngine` 和策略引擎能够通过 facade 正常调用。

**架构：** 在 `src.core.api_bloomberg` 中创建一个标准化 facade，处理 `pdblp` 到 `xbbg` 的调用转换，对外部（DAOs/Engines）隐藏库变更细节。

**技术栈：** `xbbg` (blp), `pandas`

**规格：** [2026-09-22-xbbg-migration-plan.md](docs/superpowers/plans/2026-09-22-xbbg-migration-plan.md)

## 全局约束
- 保持 `src.core.api_bloomberg` 外部接口签名不变。
- 必须确保 `ql_rates.py` 使用标准化的 bulkref 语义。
- 每一项实现任务必须伴随 `pytest` 覆盖测试。

---

### 任务 1：接口规范化 facade 的实现

**文件：**
- 修改：`src/core/api_bloomberg.py`

**接口：**
- 产出：`bdp(tickers, fields)`, `bdh(tickers, fields, start, end)`, `bds(tickers, field)`

- [ ] **步骤 1：重构 `api_bloomberg.py` 以引入 `xbbg.blp`**

```python
from xbbg import blp
# ...
def bdp(tickers, fields):
    return blp.bdp(tickers, fields)
# ...
```

- [ ] **步骤 2：提交更改**

```bash
git add src/core/api_bloomberg.py
git commit -m "feat: migrate api_bloomberg to xbbg"
```

### 任务 2：更新 Rates Analysis 引擎兼容性

**文件：**
- 修改：`src/pricing/ql_rates.py`

**接口：**
- 依赖：任务 1
- 产出：功能完备的 `ql_rates` 调用逻辑

- [ ] **步骤 1：适配 `ql_rates` 以正确处理 `xbbg` 返回的数据结构**

```python
# In src/pricing/ql_rates.py, ensure df mapping is compliant with xbbg output format
# xbbg's bdp/bds return DataFrames that may require renaming to 'Mid Yield'
```

- [ ] **步骤 2：提交更改**

```bash
git add src/pricing/ql_rates.py
git commit -m "feat: update ql_rates for xbbg compatibility"
```

### 任务 3：回归测试与验证

**文件：**
- 新建：`tests/core/test_bloomberg_migration.py`

- [ ] **步骤 1：编写针对 facade 的集成测试**

```python
def test_bdp_call():
    # Test that bdp returns DataFrame and maps standard symbols
    pass
```

- [ ] **步骤 2：运行回归测试**

运行：`pytest tests/core/test_bloomberg_migration.py -v`
预期：PASS

- [ ] **步骤 3：最终集成提交**

```bash
git commit -m "test: add migration regression suite"
```
