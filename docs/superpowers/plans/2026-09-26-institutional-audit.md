# Institutional Audit: Portfolio, Monte-Carlo, XVA, Backtest, CTA-Analysis

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 或 superpower-executing-plans 按任务逐项执行本计划。

**目标：** 对指定路径执行 institutional-grade 审计（DOM/Technical, Sweeps, Data, Benchmarking, Utility, Diagnostics）。

**架构：** 对每个路径进行自动化审计扫描，并对比项目文档与代码实现。

**技术栈：** Python, Streamlit (UI), Pytest (Audit logic)

**规格：** Pikachu Project Requirements (PIKACHU.md, Code Standards)

## 全局约束
- 符合 PIKACHU.md 机构级审计标准。
- 使用 `src.data.dao` 获取数据。
- 必须记录所有审计发现为 JSON。

---

### 任务 1：审计数据与代码路径
- [ ] 1.1 扫描 `portfolio_tab.py`, `monte_carlo_tab.py`, `xva_tab.py`, `backtest_tab.py`, `cta_analysis_tab.py`
- [ ] 1.2 确认数据获取是否通过 `src.data.dao`。
- [ ] 1.3 捕获 UI 异常 symptom。

### 任务 2：执行技术与数据质量审计
- [ ] 2.1 对以上 5 个路径运行参数输入 swept（10-30次）。
- [ ] 2.2 验证 `DataStatus.UNAVAILABLE` 处理机制。

### 任务 3：审计分析与报告
- [ ] 3.1 汇总审计发现。
- [ ] 3.2 格式化 JSON 输出。
