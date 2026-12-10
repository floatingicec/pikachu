# Seasonality Scanner Implementation Plan

> **面向 Agent 执行者：** 本计划完成 seasonality 扫描器的 Fan Chart 更新与机构制度过滤集成。

**目标：**
1. 在 `_render_drill_chart` 中实现 Fan Chart（历史灰色、橙色季节性均值、青色当年）。
2. 在 `render_seasonality_scanner` 的 briefing 面板添加多选 Regime 过滤器。
3. 在 `_render_drill_chart` 中增加 Z-Score 显示。
4. 确保 `SeasonalityScanner` 处理新的 regime_filter 参数。

**架构：**
- 修改 `src/dashboard/seasonality_tab.py` UI 逻辑。
- 更新 `src/strategies/seasonality_scanner.py` 以支持 `regime_filter`。

**技术栈：** Plotly, Pandas, Streamlit

## 全局约束
- 遵循 Institutional Audit Compliance (Mathematical Precision, Economic Utility, Parametric Robustness, Financial Sanity)。
- UI 错误使用 Circuit Breaker (DataStatus.UNAVAILABLE 检查)。
- 使用 `loguru` 记录日志。

---

### 任务 1：更新 `SeasonalityScanner` 后端接口

**文件：**
- 修改：`src/strategies/seasonality_scanner.py`

**接口：**
- 修改 `scan_ticker` 和 `scan_market` 方法接受可选的 `regime_filter: list[str] = None` 参数。
- 实现 regime 过滤逻辑（假设 `dao.market` 或后续数据查询会整合）。*注：由于任务描述提到Scanner支持，需在此处完成接口扩充*。

- [ ] **步骤 1：修改 `scan_market` 方法签名与实现**

```python
    def scan_market(
        self,
        tickers: list[str],
        windows: list[int],
        min_hit_rate: float = 0.65,
        min_years: int = 3,
        regime_filter: Optional[list[str]] = None,
    ) -> pd.DataFrame:
        # 逻辑：整合过滤条件，如果传入 regime_filter 且非空，则根据当前 cycle state 进行过滤
        # 注意：此处需要调用 get_rate_cycle_state() 进行过滤对比
```

### 任务 2：实现 UI 修改与 Z-Score 计算

**文件：**
- 修改：`src/dashboard/seasonality_tab.py`

**接口：**
- 更新 `render_seasonality_scanner` UI：读取 `regime_filter` 传递给 `scanner.scan_market`。
- 更新 `_render_drill_chart`：增加 Z-Score 显示。

- [ ] **步骤 1：修改 UI 增加 Regime Filter 组件**
- [ ] **步骤 2：更新 `_render_drill_chart` 添加 Z-Score**

### 任务 3：完成 Fan Chart 与验证

**文件：**
- 修改：`src/dashboard/seasonality_tab.py`

**接口：**
- 完善 `_plot_seasonal_chart` 绘图函数，实现要求的配色方案。

- [ ] **步骤 1：实现 Fan Chart 逻辑**
- [ ] **步骤 2：运行 streamlit 验证 UI 与逻辑**
