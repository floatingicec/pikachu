import pytest
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock
from src.data.access.query import QueryCoordinator
from src.data.access.storage.mariadb import MariaDBMarketStore

# 模拟一个数据库引擎，通过延迟模拟锁竞争
class SlowEngine:
    def begin(self):
        return self
    def __enter__(self):
        time.sleep(0.5)  # 模拟数据库事务锁耗时
        return MagicMock()
    def __exit__(self, exc_type, exc_val, exc_tb):
        pass
    def connect(self):
        return self

def test_refresh_contention():
    engine = SlowEngine()
    store = MariaDBMarketStore(engine=engine)
    coordinator = QueryCoordinator(store=store)

    def trigger_refresh():
        # 调用接口，预期在高并发下触发锁竞争
        try:
            coordinator.refresh(force=True)
        except Exception:
            pass

    threads = []
    for _ in range(5):
        t = threading.Thread(target=trigger_refresh)
        threads.append(t)

    start_time = time.time()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    end_time = time.time()

    # 如果存在锁竞争/排队，且优化成功，预计总时间不会显著超过单次刷新耗时太久
    # 而目前串行的情况下是 5 * 0.5 = 2.5s，优化后应显著降低
    assert (end_time - start_time) < 2.0 
