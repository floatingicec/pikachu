# Security Patching Plan - ai_command_center_tab.py

**目标：**
- 修复 `src/dashboard/ai_command_center_tab.py` 中的安全隐患（输入校验与硬编码身份）。

## 全局约束
- **输入校验：** 对 Research Prompt 和 PM Note 进行 regex 校验，防止潜在的注入攻击（建议正则：`^[a-zA-Z0-9\s.,!?-]{1,500}$` 或根据需求调整）。
- **环境变量：** 使用 `os.getenv("USER_IDENTITY", "Default User")` 替换 hardcoded 'PM Carson'。

---

### 任务 1：实现输入校验正则

**文件：**
- 修改：`src/dashboard/ai_command_center_tab.py`

**接口：**
- 新增：`VALIDATION_REGEX = re.compile(r"^[a-zA-Z0-9\s.,!?-]{1,500}$")`
- 辅助函数：`validate_input(input_str: str) -> bool`

- [ ] **步骤 1：添加 regex 模块导入及定义**
- [ ] **步骤 2：在 `_render_3pane_mission_control` 中对 prompt 进行校验**
- [ ] **步骤 3：在 PM Approval 区域对 pm_note 进行校验**

### 任务 2：移除硬编码 'PM Carson'

**文件：**
- 修改：`src/dashboard/ai_command_center_tab.py`

**接口：**
- 修改：`os.getenv("USER_IDENTITY", "PM Carson")`

- [ ] **步骤 1：在 `_render_3pane_mission_control` 中获取并使用环境变量**
- [ ] **步骤 2：确保 UI 显示正确身份**

### 任务 3：自检与最终校验

- [ ] **步骤 1：运行 OWASP 自检**
- [ ] **步骤 2：创建测试脚本验证校验逻辑**
- [ ] **步骤 3：提交最终成果**
