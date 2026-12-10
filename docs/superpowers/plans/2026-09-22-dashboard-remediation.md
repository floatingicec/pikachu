# Dashboard Remediation Implementation Plan

**目标：** 修复 Macro Surprise、Trade Expression Optimizer、FX Trade Scanner 和 RiskV RV Scanner 中的关键缺陷。

**架构与规范：**
1. **统一数据访问与零原生SQL**：所有引擎与UI组件统一通过 `src.data.dao` (`dao.market.history`, `dao.datasets.load`, `dao.reference.instruments`) 获取数据，严格应用规范化符号（Canonical Symbology）及 ISO 货币过滤。
2. **FX Scanner 架构与计算标准 (`src/dashboard/engines/fx_scanner_engine.py`)**：
   - **PBOC / CFETS 定盘对齐**：使用官方中间价基准代码 (`CNY F043 Curncy`) 及离岸即期/远期点数 (`USDCNHH1M Curncy`)、NDF (`CCN+1M Curncy`) 计算定盘基差 `fixing_diff_bps = (spot - fixing) / fixing * 10,000`。
   - **工具去重**：通过 `dao.reference.instruments()` 过滤并在多重别名 (`USD/JPY`, `USDJPY`, `USDJPY Curncy`) 间完成规范化唯一映射。
   - **高斯 Z-Score 分布验证与数值安全**：
     - 使用误差函数 `math.erf` 计算 $N(0, 1)$ 正态累计概率。
     - 滚动计算采用矢量化条件过滤 (`std.isna() | (std == 0.0)`)，零方差安全置 NaN，严格杜绝 `pd.Series` 布尔歧义崩溃，保证 `min_periods` 约束。
     - 5-sigma 边界检验与异常值截断 (`[-4.0, 4.0]`)。
   - **亚日级（Sub-Daily）数据时效性机制**：以 `pd.Timestamp.now()` 对齐，精确计算 `(ref_ts - latest_ts).total_seconds() / 3600.0`，严格阻断超过 `max_staleness_hours` 的过期缓存数据。
   - **模块化规范**：遵循函数最大 50 行的工程规范，核心流程拆解为 `_resolve_symbols_for_rates`, `_load_latest_rates_series`, `_compute_pair_rate_row`, `_check_freshness`, `_build_trade_candidate`, `_fetch_fixing_diff_map`, `_create_summary_dataframe`。
3. **Rates RV Engine 架构与计算标准 (`src/dashboard/engines/rates_rv_engine.py`)**：
   - 基于 QuantLib ISDA 折现曲线与工作日日历推进，移除线性拟合与人工阻尼截断 (`df * 0.9999`)，误差严格控制在 0.5bp 内。
4. **严格的输入与边界校验**：防止数据源缺失导致的界面崩溃。

**规格：** [基于已识别的 audit_discovery_report 缺陷]

## 任务列表

### 任务 1：诊断与修复数据缺失（Macro Surprise / Optimizer）
- **步骤：** 
    - [x] 在 /macro-surprise 执行测试，记录 DOM 控制台错误。
    - [x] 检查 src/data/dao 是否存在数据源为空的拦截逻辑并实施修复。

### 任务 2：修复 Rates RV 数据引擎
- **步骤：**
    - [x] 编写测试用例，对比 Dashboard 输出与独立计算器结果。
    - [x] 在 src/dashboard/engines/rates_rv_engine.py 应用 QuantLib 曲线及利差计算数学修正。
    - [x] 移除 0.9999 截断，引入工作日日历推进，精度收敛在 0.5bp 以内。

### 任务 3：修复 FX Trade Scanner 数据引擎
- **步骤：**
    - [x] 编写 `tests/test_fx_scanner_engine.py` 覆盖 PBOC 对齐、去重、Z-score 分布与时效性。
    - [x] 重构 `compute_validated_zscore` 解决 `pd.Series` 滚动方差真值判断 bug。
    - [x] 模块化重构 `fetch_fx_rates` 与 `run_fx_scan`，确保所有函数 $\le 50$ 行。
    - [x] 升级时效性检查逻辑，支持基于 `pd.Timestamp` 的亚日级（Sub-Daily）精确监控。

### 任务 4：最终验证与 council 评审
- [ ] 运行全路由扫描，确保所有 gates 状态为 PASS。
