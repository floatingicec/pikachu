# UI 渲染优化实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 优化 dashboard 渲染，将 `st.plotly_chart` 的弃用参数替换为 `use_container_width=True`，并为大数据集实现分页或数据子集逻辑，标准化 Plotly 交互与渲染。

**架构：** 通过 `sed` 或批量正则替换修复 UI 参数；并在数据密集型 Tab 中引入简单的 Pandas 数据截断逻辑（如 `df.head(500)`），保持布局稳定性。

**技术栈：** Streamlit, Plotly, Pandas.

**规格：**
- 全局：所有 `st.plotly_chart` 必须使用 `use_container_width=True`。
- 数据：数据集超过 500 行时，必须使用 `st.dataframe(..., use_container_width=True)` 且仅展示前 500 行或实现分页。
- 稳定性：替换操作不得破坏 Tab 的布局结构（如 `st.columns`）。

## 全局约束

- 所有 `st.plotly_chart(fig, width='stretch')` 必须替换为 `st.plotly_chart(fig, use_container_width=True)`。
- 数据集超过 500 行时，必须添加 `if len(df) > 500: ...` 逻辑截断并展示提示。

---

### 任务 1：初始化与验证环境
- [ ] 确认所有 Python 文件中 `st.plotly_chart` 的引用情况。

### 任务 2：批量替换参数
- [ ] 使用工具将所有 `st.plotly_chart(..., width='stretch')` 替换为 `st.plotly_chart(..., use_container_width=True)`。
- [ ] 验证 `width="stretch"` 的双引号与单引号版本。

### 任务 3：处理大数据集
- [ ] 检查 `trade_scanner_tab.py` 和 `equity_tab.py` 以及其他数据 Tab。
- [ ] 实现针对 DataFrame 显示的通用截断逻辑。

### 任务 4：验证与收尾
- [ ] 运行 `st` 的各个页面逻辑检查（模拟）。
- [ ] 确认布局稳定性。
