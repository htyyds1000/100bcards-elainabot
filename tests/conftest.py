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
    runtime.set_data_dir(str(tmp_path))
    store.close()
    yield tmp_path
    store.close()
    runtime.set_data_dir(None)


@pytest.fixture()
def sample_person():
    """一张固定的示例卡（伊姆霍特普，月龄 329）。"""
    from plugins.bcards100.game import identity

    return identity.load_person('17252811549:329')
