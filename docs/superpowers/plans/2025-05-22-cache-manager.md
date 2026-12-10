# CacheManager 实施计划

> **面向 Agent 执行者：** 必需子技能：使用 superpower-subagent-driven-development 按任务逐项执行本计划。步骤使用复选框（`- [ ]`）语法进行跟踪。

**目标：** 标准化所有仪表盘引擎的缓存策略，使用统一的 `CacheManager` 以防止陈旧数据展示和 UI 拥堵。

**架构：**
1. 创建 `src/dashboard/utils/cache.py`，实现 `CacheManager` 类，封装缓存逻辑（支持 TTL）。
2. 在 `tests/test_cache_manager.py` 中验证 TTL 和缓存失效行为。
3. 将现有的 `st.cache_data` 调用迁移至 `CacheManager`。

**技术栈：** Streamlit, Python (pytest)

**规格：**
- 缓存窗口：5 分钟。
- 缓存管理器必须是中心化的。
- 必须包含对应的单元测试。

## 全局约束

- 所有生产代码需包含类型提示。
- 遵循 50 行函数长度限制。
- 严禁使用 hardcoded 的 TTL（需作为参数或配置）。

---

### 任务 1：创建测试文件

**文件：**
- 新建：`tests/test_cache_manager.py`

- [ ] **步骤 1：编写失败的测试**

```python
import time
import pytest
from src.dashboard.utils.cache import CacheManager

def test_cache_manager_ttl():
    cache = CacheManager(ttl_seconds=5)
    key = "test_key"
    
    # First set
    cache.set(key, "data1")
    assert cache.get(key) == "data1"
    
    # Wait for expiry
    time.sleep(6)
    assert cache.get(key) is None
```

- [ ] **步骤 2：提交**

```bash
git add tests/test_cache_manager.py
git commit -m "feat: add test for CacheManager"
```

### 任务 2：实现 CacheManager

**文件：**
- 新建：`src/dashboard/utils/cache.py`

- [ ] **步骤 1：编写最小实现**

```python
import time
from typing import Any, Dict, Optional

class CacheManager:
    def __init__(self, ttl_seconds: int = 300):
        self.ttl = ttl_seconds
        self._cache: Dict[str, Dict[str, Any]] = {}

    def get(self, key: str) -> Optional[Any]:
        if key not in self._cache:
            return None
        item = self._cache[key]
        if time.time() - item['timestamp'] > self.ttl:
            del self._cache[key]
            return None
        return item['data']

    def set(self, key: str, value: Any) -> None:
        self._cache[key] = {
            'data': value,
            'timestamp': time.time()
        }
```

- [ ] **步骤 2：运行测试并确认其通过**

运行：`pytest tests/test_cache_manager.py -v`
预期：PASS

- [ ] **步骤 3：提交**

```bash
git add src/dashboard/utils/cache.py
git commit -m "feat: implement CacheManager"
```

### 任务 3：重构现有引擎

**文件：**
- 修改：需检查 `src/dashboard/engines/` 下的相关文件。

- [ ] **步骤 1：查找并替换 `st.cache_data`**

（待定：执行时需通过 glob 扫描 `src/dashboard/engines/`，并将 `@st.cache_data` 替换为 `CacheManager` 的使用）
