"""网页存档托管：服务端 sqlite 是唯一权威来源，网页的 localStorage 只是镜像。

为什么需要 revision
-------------------
同一份存档会被两个客户端读写：网页（原版 JS 每 500ms 回写一次）和机器人
（``/抽卡`` 等指令直接写 :mod:`game.store`）。为了不让"网页上开着旧页面"的
一次回写悄悄盖掉机器人刚抽到的卡，``POST /state`` 必须带上**上次读到的
revision**，服务端做乐观锁：

* 带对了 → 写回并 ``revision + 1``；
* 带错了 → 返回 ``(False, 最新存档)``，由 ``handlers/web.py`` 变成 409，
  bridge 收到 409 就用服务端的最新存档覆盖本地并刷新页面。

revision 存在存档库自己的 ``meta`` 表里（键 = ``web_revision:<openid>``），
因此和存档同库同事务域，不需要第二份数据。

对外 API::

    get_state(openid) -> {'save': dict, 'revision': int}
    put_state(openid, save, revision) -> (ok, 冲突时的最新存档 or None)
"""

from __future__ import annotations

import contextlib
import time

from .. import runtime
from . import store

try:  # 存档 schema 模块（与 store 共用同一份规则）
    from . import save as save_schema  # type: ignore
except ImportError:  # pragma: no cover - 视并行开发进度而定
    save_schema = None

#: meta 表里 revision 的键前缀
REVISION_KEY = 'web_revision:'
#: 没有记录时的起始 revision
FIRST_REVISION = 0


def _now_ms() -> int:
    return int(time.time() * 1000)


def _uid(openid) -> str:
    """和 ``store`` 保持一致的 ID 规范化，避免写出两行"同一个人"。"""
    return str(openid or '').strip() or 'unknown'


@contextlib.contextmanager
def _locked_conn():
    """拿存档库连接并串行化（复用 store 的连接与锁，保持同库同事务域）。

    ``store`` 没有公开 meta 读写接口，但它的连接对象本身是"同库入口"，
    这里只在锁内做单条 SELECT/UPDATE，不改 store 的任何行为。
    """
    holder = store.get_store()
    lock = getattr(holder, '_lock', None)
    getter = getattr(holder, '_db', None)
    if getter is None:  # 极端情况：store 实现变了，退化到重新取一次仓库
        raise RuntimeError('存档库不可用：store 缺少连接入口')
    if lock is None:
        yield getter()
        return
    with lock:
        yield getter()


def _read_revision(openid: str) -> int:
    try:
        with _locked_conn() as conn:
            row = conn.execute(
                'SELECT value FROM meta WHERE key=?', (REVISION_KEY + openid,)
            ).fetchone()
    except Exception as error:  # 存档库异常也不能让网页端直接 500 裸栈
        runtime.log.warning(f'读取 revision 失败（{openid}）: {error}')
        return FIRST_REVISION
    if row is None:
        return FIRST_REVISION
    try:
        return max(FIRST_REVISION, int(row[0]))
    except (TypeError, ValueError):
        return FIRST_REVISION


def _write_revision(openid: str, revision: int) -> None:
    with _locked_conn() as conn:
        conn.execute(
            'INSERT INTO meta(key, value) VALUES(?, ?) '
            'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            (REVISION_KEY + openid, str(int(revision))),
        )
        conn.commit()


def _normalize(save) -> dict:
    """按存档 schema 清洗提交上来的存档（非法字段一律丢弃，永不抛错）。"""
    if save_schema is not None and hasattr(save_schema, 'normalize'):
        try:
            result = save_schema.normalize(save)
            if isinstance(result, dict):
                return result
        except Exception as error:
            runtime.log.warning(f'game.save.normalize() 失败，改用 store 的规则: {error}')
    return save if isinstance(save, dict) else {}


def get_state(openid) -> dict:
    """取某人的存档 + 当前 revision（存档不存在时 store 会建一份新档）。"""
    key = _uid(openid)
    with store.with_lock(key):
        save = store.get_save(key)
        return {'save': save, 'revision': _read_revision(key)}


def put_state(openid, save, revision) -> tuple[bool, dict | None]:
    """带乐观锁地写回存档。

    返回 ``(True, None)`` 表示写成功（revision 已 +1）；
    返回 ``(False, 最新存档)`` 表示 revision 对不上，调用方应回 409。
    """
    key = _uid(openid)
    try:
        want = int(revision)
    except (TypeError, ValueError):
        raise ValueError('revision 必须是整数')
    with store.with_lock(key):
        current = _read_revision(key)
        if want != current:
            return False, store.get_save(key)
        normalized = _normalize(save)
        if isinstance(normalized, dict):
            normalized['updatedAt'] = _now_ms()  # 落库时间以服务端为准
        store.put_save(key, normalized)
        _write_revision(key, current + 1)
        return True, None


def peek_revision(openid) -> int:
    """只读当前 revision（测试/排查用）。"""
    return _read_revision(_uid(openid))
