# Institutional UAT Audit Findings Remediation Plan

> **面向 Agent 执行者：** 必需子技能：使用 subagent-driven-development（推荐）或 executing-plans 按任务逐项实现本计划。步骤使用复选框（`- [ ]`）语法跟踪进度。

**目标：** Remediate the operational and architectural defects identified during the multi-desk Institutional UAT audit, focusing on:
1. Resolving the offline-state blocked pipeline and fallback usability for `/vol-lab` under disconnected provider regimes without violating zero-mock standards.
2. Eliminating cold-start layout assembly latencies on heavy microstructure tabs (`/fxvol` and `/cfets`).
3. Stabilizing long-running streaming/background calculations on `/quantlib` and preventing client-side network disconnects.
4. Ensuring persistent client-side state caching and responsive fallback telemetry across multi-asset modules.

**架构：** Apply deferred component evaluation (`dcc.Loading`, lazy-rendered subtab tabs), enhance UnifiedDAO cached fallback resolution with explicit institutional alerts (`dbc.Alert`), and configure background callback hooks for resource-intensive QuantLib term-structure bootstrapping.

**技术栈：** Python 3.12, Plotly Dash, Dash Bootstrap Components (`dbc`), QuantLib, Waitress WSGI, Loguru.

**规格：** `CLAUDE.md` Institutional Methodology & Zero-Mock Policy, UAT Execution Protocol.

## 全局约束

- ZERO SERVER MANAGEMENT OR RESTART COMMANDS: Do not run `pika restart`, `pika stop`, or kill server processes.
- ZERO-MOCK / SYNTHETIC DATA POLICY: Never inject random walks (`np.random.normal`) or hardcoded dummy prices when market data is unavailable. Always return `DataStatus.UNAVAILABLE` with clear actionable indicators.
- CONCURRENCY CONTROL: Pacing $\ge 500\text{ms}$ between DOM interactions.
- Defensive numerics on all division operations and option maturity inputs.

## Review Focus

1. Disconnected provider states: UI should display informative operational banners and allow cached parameter inspection without throwing errors or displaying empty canvases.
2. Background callback timeout: QuantLib yield curve bootstrapping should complete or yield progress within $15,000\text{ms}$.
3. Cold layout load time: Initial load for `/fxvol` and `/cfets` must drop under $5,000\text{ms}$ through lazy subtab layout rendering.
4. Client session isolation: Parameters in what-if scenarios must reside in `dcc.Store(storage_type='session')`.
5. Error log pollution: Avoid noisy recurring traceback logs when Bloomberg/Wind ports are closed.

---

### 任务 1：Remediate `/vol-lab` Disconnected State & Local Cache Fallback

**文件：**
- 修改：`src/dash_app/tabs/vol_lab_tab.py`
- 测试：`tests/dash_app/test_vol_lab_tab.py`

**接口：**
- 消费：`src.data.dao.UnifiedDAO`, `DataStatus`
- 产出：`vol_lab_layout()`, `render_vol_lab_content()`

- [ ] **步骤 1：编写针对 vol_lab offline-state 渲染与 fallback 提示的单元测试**
- [ ] **步骤 2：运行测试，确认其当前行为**
- [ ] **步骤 3：在 `src/dash_app/tabs/vol_lab_tab.py` 中增加 local cached dataset fallback 与明确的引导交互**
  - 当实时 Bloomberg/Wind 离线时，检查 local historical snapshot 缓存。
  - 若 snapshot 存在，以 `DataStatus.CACHED` 渲染历史 volatility surface，并在顶部呈现历史数据时间戳与离线警示；若无本地数据，渲染带有重试及配置指引的 `dbc.Alert`，避免空白图表容器。
- [ ] **步骤 4：运行测试，验证在 offline 状态下页面结构自洽且不崩溃**
- [ ] **步骤 5：提交**

---

### 任务 2：Optimize Cold-Start Layout Assembly Latencies on `/fxvol` and `/cfets`

**文件：**
- 修改：`src/dash_app/tabs/fxvol_tab.py`
- 修改：`src/dash_app/tabs/cfets_tab.py`
- 修改：`src/dash_app/router.py`

**接口：**
- 消费：Dash `dcc.Tabs`, `dbc.Tabs`, dynamic subtab callback routing
- 产出：Lazy-loaded subtab layout renderers

- [ ] **步骤 1：编写测试衡量 layout 生成时间与 subtab 按需渲染**
- [ ] **步骤 2：在 `fxvol_tab.py` 中将 10 个子 tab 的重型图表构建从全局 layout 移至各子 tab 激活时的动态 callback**
  - 仅在用户点击对应 tab（如 `RV Monitors`, `Macro Carry Model`）时触发计算与 DOM 生成。
  - 使用 `prevent_initial_call=True` 阻断非首屏子 tab 的初次无效数据拉取。
- [ ] **步骤 3：在 `cfets_tab.py` 中对 4 组 forward basket 曲线实施同样的按需加载优化**
- [ ] **步骤 4：验证路由冷启动延迟降低至 5 秒以内**
- [ ] **步骤 5：提交**

---

### 任务 3：QuantLib Asynchronous Bootstrapping & Client Timeout Shield

**文件：**
- 修改：`src/dash_app/tabs/quantlib_tab.py`
- 修改：`src/strategies/fwdscanner.py`

**接口：**
- 消费：`QuantLib` bootstrapping kernels, `background_callback_manager`
- 产出：Non-blocking curve calculation callbacks

- [ ] **步骤 1：编写 QuantLib bootstrap 超时与后台回调测试**
- [ ] **步骤 2：在 `quantlib_tab.py` 中为重型 term structure 计算及 BQL 批量拉取配置后台回调与进度提示**
  - 避免同步阻塞 Waitress WSGI worker 线程，消除 Playwright / 浏览器端的 `networkidle` 等待超时。
- [ ] **步骤 3：在 `fwdscanner.py` 中增加 Bloomberg query timeout 保护与连接断开时的降级机制**
- [ ] **步骤 4：运行完整 QuantLib 单元测试与 DOM 校验**
- [ ] **步骤 5：提交**

---

### 任务 4：Platform-Wide Fleet Regression Verification

**文件：**
- 运行：`python run_full_uat.py`
- 验证：`dash_err.log`

- [ ] **步骤 1：运行针对 Agent Alpha, Beta, Gamma, Delta, Epsilon, Zeta 的回归测试脚本**
- [ ] **步骤 2：检查 `dash_err.log` 确认无未处理的异常回溯**
- [ ] **步骤 3：更新最终 UAT 审计报告矩阵**
- [ ] **步骤 4：提交**
