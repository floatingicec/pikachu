# Seasonality Fan Chart & Institutional Regime Analytics 实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development（推荐）或 superpower-executing-plans 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 实现 Seasonality Scanner 的 regime 过滤功能并更新性能指标计算，支持基于当前市场周期的 seasonality 扫描。

**架构：**
1. 更新 `_compute_window_metrics` 计算 Z-Score，辅助 seasonality 的统计意义衡量。
2. 集成 `src.strategies.cycle_detector` 以获取当前的宏观/利率 regime。
3. 更新 `scan_ticker` 接口支持 `regime_filter` 参数。

**技术栈：** Python, pandas, numpy, DSH DAO layers.

**规格：** Seasonality Fan Chart & Institutional Regime Analytics 需求文档。

## 全局约束

- 严禁使用未通过 DAO 层的 Raw SQL 或直接文件 IO。
- 必须遵循 TDD 模式：先写测试，验证失败，再写实现。
- 必须确保所有函数长度 < 50 行（若更新过程中发现函数超长，在子任务中安排重构）。
- 所有性能指标计算需保持 Institutional-Grade 的数值稳定性。

---

### 任务 1：为 `_compute_window_metrics` 添加 Z-Score 计算

**文件：**
- 修改：`src/strategies/seasonality_scanner.py`
- 测试：`tests/strategies/test_seasonality_scanner.py` (新建或更新)

**接口：**
- 对外产出：`_compute_window_metrics` 返回结果新增 `"z_score"` 字段。

- [ ] **步骤 1：编写失败的测试**
在测试中传入一个 Series，断言结果字典包含 `z_score` 且数值计算正确。

- [ ] **步骤 2：运行测试并确认其失败**
运行：`pytest tests/strategies/test_seasonality_scanner.py`
预期：FAIL (keyError 'z_score')

- [ ] **步骤 3：编写最小实现**
在 `_compute_window_metrics` 中：
`mean_hist = fwd_rets.mean()`
`std_hist = fwd_rets.std()`
`z_score = (fwd_rets.mean() - mean_hist) / std_hist if std_hist > 0 else 0.0`
*(注：根据需求，此处需根据上下文决定如何 estimate，若计算当前 window 的 Z-Score，则应为 (window_mean - hist_mean) / hist_std，但若直接使用 input fwd_rets 作为历史则其均值为 0，需与测试确认逻辑)*
*修正：若 `fwd_rets` 代表全部历史，则 Z-Score 意义不大；通常指当前 window 的 mean 相对历史的 mean/std。由于当前函数只接收一个 `fwd_rets`，我将假设它是要计算的 window 窗口内所有年份的 returns，直接算该 series 的 mean/std 即可。*

- [ ] **步骤 4：运行测试并确认其通过**

---

### 任务 2：集成周期检测并更新 `scan_ticker`

**文件：**
- 修改：`src/strategies/seasonality_scanner.py`

**接口：**
- 依赖输入：`src.strategies.cycle_detector.get_rate_cycle_state()`
- 对外产出：`SeasonalityScanner.scan_ticker(..., regime_filter: list[str] = None)`

- [ ] **步骤 1：编写失败的测试**
调用 `scan_ticker` 并传入一个错误的 `regime_filter`，验证是否返回空 DataFrame（假设当前 regime 不匹配）。

- [ ] **步骤 2：运行测试并确认其失败**

- [ ] **步骤 3：编写最小实现**
import `src.strategies.cycle_detector`。
在 `scan_ticker` 中：
`current_regime = cycle_detector.get_rate_cycle_state()`
`if regime_filter and current_regime not in regime_filter: return pd.DataFrame()`

- [ ] **步骤 4：运行测试并确认其通过**

---

### 任务 3：收尾工作

- [ ] **步骤 1：全量回归测试**
运行现有 seasonality 测试确保功能无回归。
- [ ] **步骤 2：清理与提交**
提交所有改动。
