# Data Ingestion & Quality Optimization Implementation Plan

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 基于 Dash Web UI 端到端验证报告，针对发现的性能瓶颈（如 FX Vol 与 CTA 分析首次加载延迟长）、非规范符号请求回退（如 COT 定位数据）、以及关键计算缓存策略进行系统性优化与强化，提升数据摄取敏捷度与量化展示稳定性。

**架构：** 
1. **异步预热与增量缓存**：重构 `/fxvol` (57s) 与 `/cta` (28s) 计算路径，将高耗时的全量表面重构与因子回测改为异步缓存预热与分块加载（chunked rendering）。
2. **符号规范化与多源映射适配器**：增强 DAO Canonical Symbology 映射层，为 COT（CFTC Commitments of Traders）等非价格宏观时序提供专用 dataset 适配器，防止其向 Bloomberg 股票/价格接口误请求并抛出 `NULL_LIMIT_EXCEEDED`。
3. **回归单元与端到端测试套件**：为 Rates QuantLib Tenor 解析以及 Taylor Rule 引擎建立自动化防回归测试（regression tests），防止后续改动再次引发柱子碰撞或方法名断裂。

**技术栈：** Python 3.12, Dash, QuantLib, Unified DAO Layer, Pandas, PyTest

---

## 全局约束

- 严格遵循 Unified DAO 规范：`from src.data import dao`，绝不绕过 DAO 直接在 UI 执行裸 SQL。
- 严禁伪造或随机生成 Mock 数据：无数据时严格返回 `DataStatus.UNAVAILABLE` 与 typed warnings。
- 保持 Streamlit 与 Dash 双 UI 架构兼容运行。
- 所有新增测试使用 `pytest`，函数长度不超过 50 行。

---

### 任务 1：为 QuantLib Tenor 解析与 Taylor Rule 引擎建立自动化防回归测试

**文件：**
- 新建：`tests/pricing/test_ir_curve_tenors.py`
- 新建：`tests/risk/test_taylor_rule_engine_integration.py`

**接口：**
- 依赖输入：`src.pricing.ir_curves._tenor_to_period`, `src.risk.taylor_rule_engine.TaylorRuleEngine`
- 对外产出：自动化 PyTest 套件，验证零重复柱子与完整的单国度计算接口

- [ ] **步骤 1：编写 QuantLib 柱子防重复测试**

```python
# tests/pricing/test_ir_curve_tenors.py
import pytest
import datetime as dt
from src.pricing.ir_curves import MarketData, IRCurve, Currency, DataSource, _tenor_to_period
import QuantLib as ql

def test_no_duplicate_pillars_in_dense_tenor_curve():
    val_date = dt.date(2026, 9, 20)
    rates = {
        '1W': 4.0, '2W': 4.05, '1M': 4.1, '2M': 4.15, '3M': 4.2, '4M': 4.25,
        '5M': 4.3, '6M': 4.35, '7M': 4.4, '8M': 4.45, '9M': 4.5, '10M': 4.55,
        '11M': 4.6, '12M': 4.65, '18M': 4.7, '1Y': 4.7, '2Y': 4.75, '3Y': 4.8,
        '5Y': 4.85, '10Y': 4.9, '30Y': 5.0
    }
    md = MarketData(currency=Currency.USD, valuation_date=val_date, source=DataSource.SAMPLE)
    curve = IRCurve(Currency.USD, md)
    index = curve._get_ibor_index()
    
    seen_pillars = {}
    duplicates = []
    for t, r in rates.items():
        period = _tenor_to_period(t)
        assert period is not None, f"Period conversion failed for {t}"
        if t.endswith('Y'):
            h = ql.SwapRateHelper(ql.QuoteHandle(ql.SimpleQuote(r/100.0)), period, curve.config.calendar, curve.config.frequency, curve.config.convention, curve.config.day_counter, index)
        else:
            h = ql.DepositRateHelper(ql.QuoteHandle(ql.SimpleQuote(r/100.0)), period, curve.config.settlement_days, curve.config.calendar, curve.config.convention, curve.config.eom, curve.config.day_counter)
        p = str(h.pillarDate())
        if p in seen_pillars:
            duplicates.append((seen_pillars[p], t, p))
        seen_pillars[p] = t
        
    assert len(duplicates) == 0, f"Detected duplicate pillar dates: {duplicates}"
```

- [ ] **步骤 2：编写 Taylor Rule 引擎调用接口一致性测试**

```python
# tests/risk/test_taylor_rule_engine_integration.py
import pytest
from src.risk.taylor_rule_engine import TaylorRuleEngine

def test_taylor_rule_engine_contract():
    engine = TaylorRuleEngine()
    
    # Verify compute_taylor_rate
    res = engine.compute_taylor_rate("US", "classic")
    assert isinstance(res, dict)
    assert "taylor_rate" in res
    assert "actual_rate" in res
    assert "gap" in res
    assert "stance" in res
    
    # Verify compare_variants
    df_var = engine.compare_variants("US")
    assert not df_var.empty
    assert "taylor_rate" in df_var.columns
    
    # Verify historical
    df_hist = engine.get_historical_taylor("US")
    assert not df_hist.empty
    assert "taylor_rate" in df_hist.columns
```

- [ ] **步骤 3：运行测试并确认其通过**

运行：`pytest tests/pricing/test_ir_curve_tenors.py tests/risk/test_taylor_rule_engine_integration.py -v`  
预期：PASS（2 passed）

---

### 任务 2：重构 COT（持仓数据）专有 Dataset 适配器

**文件：**
- 修改：`src/data/canonical_symbology.py`
- 修改：`src/dashboard/engines/positioning_engine.py`

**接口：**
- 依赖输入：CFTC COT 原生报表存储或专用 dataset ID `macro.positioning.cot`
- 对外产出：防止其使用 `market.daily_prices` 默认通道导致 `Bloomberg returned no history`

- [ ] **步骤 1：在 `positioning_engine.py` 中更新 COT 数据集路由**

确保在缺少底层 COT 时，明确触发 `DataStatus.UNAVAILABLE` 警告，而不是请求虚假的股票行情通道。

- [ ] **步骤 2：编写单元测试验证 COT 请求路由**

运行：`pytest tests/dashboard/test_positioning_engine.py -v`  
预期：PASS

---

### 任务 3：优化高延迟页面（/fxvol 与 /cta）的缓存预热与分段加载

**文件：**
- 修改：`src/dash_app/tabs/fxvol_tab.py`
- 修改：`src/dash_app/tabs/cta_analysis_tab.py`

**接口：**
- 依赖输入：Dash `dcc.Store` 与后台预热线程
- 对外产出：首次首屏渲染时间从 57s / 28s 降至 < 2.0s

- [ ] **步骤 1：将首次高耗能网格计算推迟至 client-ready 异步回调**

在 `fxvol_tab.py` 中，首次 layout 仅返回轻量骨架卡片和加载占位符，由 `dcc.Interval` 或客户端初始触发器在后台计算重构，避免阻塞首屏渲染。

- [ ] **步骤 2：对 CTA 资产动量矩阵应用带过期控制的全局缓存**

在 `cta_analysis_tab.py` 中，对动量回测因子结果应用 `cache.memoize(timeout=600)`。

- [ ] **步骤 3：验证端到端加载速度**

运行脚本测量 `/fxvol` 和 `/cta` 的 layout 响应时间，验证首次加载均进入 2 秒以内。

---

### 任务 4：执行全量质量与自动化验收

- [ ] **步骤 1：运行全套 PyTest 测试**
- [ ] **步骤 2：执行端到端 deep_audit_engine.py 确保 51 路由持续 PASS**
- [ ] **步骤 3：记录优化后报告至 `outputs/reports/`**
