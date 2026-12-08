"""测试夹具：把插件的数据目录指向临时目录，避免污染真实存档。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests -q
"""

from __future__ import annotations

import os
import sys

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from plugins.bcards100 import runtime  # noqa: E402
from plugins.bcards100.game import store  # noqa: E402


@pytest.fixture()
def data_dir(tmp_path):
    """每个测试一个独立的数据目录（含 sqlite、缓存、config.yaml）。"""
    runtime.set_data_dir(str(tmp_path))  # 每个用例独立数据目录
    store.close()
    yield tmp_path
    store.close()
    runtime.set_data_dir(None)


@pytest.fixture()
def sample_person():
    """一张固定的示例卡（伊姆霍特普，月龄 329）。"""
    from plugins.bcards100.game import identity

    return identity.load_person('17252811549:329')


@pytest.fixture(autouse=True)
def _isolate_plugin_state(tmp_path, monkeypatch):
    """每个用例都从干净的插件状态开始。

    ``main.py`` 在导入时会清掉自己的子模块缓存（用于热重载正确重注册 handler），
    若多个用例先后导入，容易出现"新旧两批 handler / 两个 store"的串扰。这里统一：
    每次用例前切到独立数据目录，并清掉插件模块缓存，保证只有一个真实实例。
    """
    import importlib
    import sys as _sys

    try:
        store.close()          # 先关掉旧单例，再切数据目录，否则 store 仍指向旧路径
    except Exception:
        pass
    runtime.set_data_dir(str(tmp_path))  # 每个用例独立数据目录
    prefix = 'plugins.bcards100'
    for name in [m for m in list(_sys.modules) if m.startswith(prefix)]:
        if name == prefix or name == prefix + '.main':
            continue
        del _sys.modules[name]
    parent = _sys.modules.get(prefix)
    if parent is not None:
        for attr in ('handlers', 'game', 'render', 'runtime', 'store'):
            if hasattr(parent, attr):
                delattr(parent, attr)
    yield
    try:
        store.close()
    except Exception:
        pass
