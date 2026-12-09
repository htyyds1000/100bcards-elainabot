"""测试夹具：把插件的数据目录指向临时目录，避免污染真实存档。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests -q
"""

from __future__ import annotations

import importlib
import os
import sys

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

#: 插件包前缀（``conftest`` 每次用例前会把这批子模块清掉重导）
PREFIX = 'plugins.bcards100'

#: 自带 sqlite / 后台资源的模块：换数据目录前后都要显式关闭，否则连接会跨用例泄漏
#: （每个用例都是新模块对象，旧连接没人关，临时目录也删不掉）。
CLOSEABLE = ('runtime', 'game.store', 'game.ledger', 'game.audit', 'game.lease',
             'game.auction', 'game.auth', 'render.service')


def _close_modules() -> None:
    """关掉当前这一批模块里所有自带连接（顺序无关，出错一律吞掉）。"""
    for suffix in CLOSEABLE:
        module = sys.modules.get(f'{PREFIX}.{suffix}')
        closer = getattr(module, 'close', None) if module is not None else None
        if callable(closer):
            try:
                closer()
            except Exception:
                pass


def _purge_modules() -> None:
    """清掉插件子模块缓存（``main`` 与包本身保留，避免重复注册 handler）。"""
    for name in [item for item in list(sys.modules) if item.startswith(PREFIX)]:
        if name in (PREFIX, PREFIX + '.main'):
            continue
        sys.modules.pop(name, None)
    parent = sys.modules.get(PREFIX)
    if parent is not None:
        for attr in ('handlers', 'game', 'render', 'runtime', 'store',
                     'auction', 'audit', 'lease'):
            if hasattr(parent, attr):
                delattr(parent, attr)


def _apply_data_dir(path: str) -> None:
    """给**重新导入后**的 ``runtime`` 设数据目录。

    关键点：``runtime._data_dir_override`` 是模块级变量，清掉子模块缓存后新建的
    ``runtime`` 会忘掉之前设过的目录 —— 必须在清缓存之后再设一次，否则整个用例
    都会读写插件目录下真实的 ``data/``（sqlite 账本跨用例串味）。
    """
    fresh = importlib.import_module(PREFIX + '.runtime')
    fresh.set_data_dir(path)


@pytest.fixture()
def data_dir(tmp_path):
    """每个测试一个独立的数据目录（含 sqlite、缓存、config.yaml）。

    实际切换由 autouse 的 :func:`_isolate_plugin_state` 完成；这里只把同一个
    ``tmp_path`` 交出去给用例引用（显式依赖一下，读起来更清楚）。
    """
    yield tmp_path


@pytest.fixture()
def sample_person():
    """一张固定的示例卡（伊姆霍特普，月龄 329）。"""
    from plugins.bcards100.game import identity

    return identity.load_person('17252811549:329')


@pytest.fixture(autouse=True)
def _isolate_plugin_state(tmp_path):
    """每个用例都从干净的插件状态开始。

    ``main.py`` 在导入时会清掉自己的子模块缓存（用于热重载正确重注册 handler），
    若多个用例先后导入，容易出现"新旧两批 handler / 两个 store"的串扰。这里统一：

    1. 关掉上一轮所有自带 sqlite 连接的模块（store / ledger / audit / lease …）；
    2. 清掉插件模块缓存，保证只有一个真实实例；
    3. **给重新导入的 runtime 设独立数据目录**（清缓存会丢掉之前的覆盖）；
    4. 用例结束后再关一遍连接（临时目录才能干净回收）。
    """
    _close_modules()
    _purge_modules()
    _apply_data_dir(str(tmp_path))
    yield
    _close_modules()
    fresh = sys.modules.get(PREFIX + '.runtime')
    if fresh is not None:
        try:
            fresh.set_data_dir(None)
        except Exception:
            pass
