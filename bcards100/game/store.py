"""按用户存档：纯标准库 sqlite3（``data/saves.db``）。

设计要点
--------
* 一个用户一行：``saves(user_id TEXT PRIMARY KEY, data TEXT, updated_at INTEGER)``，
  ``data`` 是整份存档 JSON 文本（与原版 localStorage 的存档字段同名）。
* ``meta`` 表记录 schema 版本，方便以后迁移。
* :func:`with_lock` 提供**同一用户串行**的上下文管理器：抽卡/领取/导入这类
  "读—改—写"必须在同一把锁里完成，否则并发点击会互相覆盖。
* :mod:`game.save`（存档 schema、迁移、导入导出）由其他人并行开发，
  因此这里的导入一律 ``try/except ImportError``：模块缺失时退化成
  "原样存取 + 最小骨架存档"，并记一条 warning；模块就绪后自动接管。

对外 API（handler / api 只应该用这些）：:

    get_save(user_id) -> dict
    put_save(user_id, data) -> dict
    reset_save(user_id) -> dict
    export_text(user_id) -> str
    import_text(user_id, text) -> dict
    with_lock(user_id)            # 上下文管理器
    close()                      # 插件卸载时关闭连接
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import threading
import time

from .. import runtime

SCHEMA_VERSION = 1

try:  # 存档 schema 模块（别人并行写）
    from . import save as save_module  # type: ignore
except ImportError:  # pragma: no cover - 视并行开发进度而定
    save_module = None

_warned: set[str] = set()


def _warn_once(key: str, message: str) -> None:
    if key in _warned:
        return
    _warned.add(key)
    runtime.log.warning(message)


def _fresh_save() -> dict:
    """新存档。优先用 ``game.save.fresh_save()``；模块缺失时用最小骨架。"""
    if save_module is not None and hasattr(save_module, 'fresh_save'):
        try:
            data = save_module.fresh_save()
            if isinstance(data, dict):
                return data
        except Exception as error:  # 别人的模块有 bug 也不能把存档打挂
            _warn_once('fresh_save', f'game.save.fresh_save() 失败，改用最小骨架存档: {error}')
    else:
        _warn_once('save_missing', 'game.save 尚未就绪：存档暂用最小骨架（字段可能与最终版不同）')
    return {
        'version': 1,
        'cards': {},          # {"id:age": {...}}
        'collection': {},     # 图鉴归档
        'packs': {},          # 卡包拥有情况
        'level': {},          # 等级/经验
        'trophies': {},       # 奖杯
        'stats': {},          # 统计
        'pity': {},           # 保底计数
        'wishes': [],         # 近期愿望（原版 99 条去重）
        'gift': {},           # 礼物领取记录
        'createdAt': int(time.time() * 1000),
        'updatedAt': int(time.time() * 1000),
    }


def _normalize(data) -> dict:
    """把任意来源的数据整理成合法存档（缺失字段补默认）。

    ``game.save`` 就绪时**不掺入**本插件的最小骨架键，避免污染正式存档格式。
    """
    if save_module is not None:
        if hasattr(save_module, 'normalize'):
            try:
                result = save_module.normalize(data)
                if isinstance(result, dict):
                    return result
            except Exception as error:
                _warn_once('normalize', f'game.save.normalize() 失败，改用原样数据: {error}')
        return data if isinstance(data, dict) else _fresh_save()
    if not isinstance(data, dict):
        return _fresh_save()
    merged = _fresh_save()
    merged.update(data)
    return merged


def _to_text(data: dict) -> str:
    """存档 → 导出文本。优先 ``game.save.export_save``。"""
    if save_module is not None and hasattr(save_module, 'export_save'):
        try:
            text = save_module.export_save(data)
            if isinstance(text, str) and text.strip():
                return text
        except Exception as error:
            _warn_once('export', f'game.save.export_save() 失败，改用 JSON 直出: {error}')
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _from_text(text: str) -> dict:
    """导出文本 → 存档。优先 ``game.save.import_save``，否则按 JSON 解析。"""
    if not isinstance(text, str):
        raise ValueError('存档文本无效')
    raw = text.strip()
    if not raw:
        raise ValueError('存档文本为空')
    parsed = None
    try:
        parsed = json.loads(raw)
    except Exception:
        parsed = None
    if parsed is not None and not isinstance(parsed, dict):
        raise ValueError('存档文本不是 JSON 对象')
    if save_module is not None and hasattr(save_module, 'import_save'):
        try:
            data = save_module.import_save(raw)
            if isinstance(data, dict):
                # 非 JSON 的文本被 import_save 兜成空档时，要当成"认不出来"报错，
                # 否则用户会以为导入成功、结果存档被清空。
                if parsed is None and _looks_empty(data):
                    raise ValueError('存档文本无法识别（不是 JSON，也没解析出任何卡）')
                return _normalize(data)
        except ValueError:
            raise
        except Exception as error:
            _warn_once('import', f'game.save.import_save() 失败，改用 JSON 解析: {error}')
    if parsed is None:
        raise ValueError('存档文本不是合法 JSON')
    return _normalize(parsed)


def _looks_empty(data: dict) -> bool:
    """判断一份存档是不是"全新空档"（没有卡、没有消耗、没有额外卡包）。"""
    keys = data.get('keys')
    if isinstance(keys, list) and keys:
        return False
    cards = data.get('cards')
    if isinstance(cards, dict) and cards:
        return False
    if int(data.get('draws') or 0) > 0:
        return False
    packs = data.get('packs')
    if isinstance(packs, dict) and len(packs) > 1:
        return False
    return True


class SaveStore:
    """sqlite 存档仓库。连接惰性创建，全部操作加锁，可跨线程使用。"""

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._user_locks: dict[str, threading.RLock] = {}

    # -- 连接管理 ---------------------------------------------------------

    def _db(self) -> sqlite3.Connection:
        conn = self._conn
        if conn is not None:
            return conn
        parent = os.path.dirname(self.path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(self.path, check_same_thread=False, timeout=15)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        conn.execute(
            'CREATE TABLE IF NOT EXISTS saves ('
            ' user_id TEXT PRIMARY KEY,'
            ' data TEXT NOT NULL,'
            ' updated_at INTEGER NOT NULL DEFAULT 0)'
        )
        conn.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)')
        row = conn.execute('SELECT value FROM meta WHERE key=?', ('schema_version',)).fetchone()
        if row is None:
            conn.execute(
                'INSERT INTO meta(key, value) VALUES(?, ?)', ('schema_version', str(SCHEMA_VERSION))
            )
        conn.commit()
        self._conn = conn
        return conn

    def close(self) -> None:
        """关闭连接（插件卸载 / 测试收尾）。"""
        with self._lock:
            conn, self._conn = self._conn, None
            if conn is not None:
                try:
                    conn.commit()
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass

    # -- 用户级串行锁 -----------------------------------------------------

    def user_lock(self, user_id) -> threading.RLock:
        """取某个用户的锁对象（同一用户始终是同一把锁）。"""
        key = _uid(user_id)
        with self._lock:
            lock = self._user_locks.get(key)
            if lock is None:
                lock = self._user_locks[key] = threading.RLock()
            return lock

    @contextlib.contextmanager
    def lock(self, user_id):
        """``with store.lock(uid):`` 读改写串行，防并发写坏档。"""
        lock = self.user_lock(user_id)
        with lock:
            yield

    # -- 基本读写 ---------------------------------------------------------

    def _read(self, user_id: str):
        conn = self._db()
        return conn.execute(
            'SELECT data, updated_at FROM saves WHERE user_id=?', (user_id,)
        ).fetchone()

    def _decode(self, user_id: str, raw) -> dict | None:
        """数据库里的 JSON 文本 → dict；损坏时返回 None 并告警。"""
        try:
            data = json.loads(raw)
        except Exception as error:
            _warn_once(
                f'corrupt:{user_id}',
                f'用户 {user_id} 的存档已损坏，将被重置（{error}）',
            )
            return None
        if not isinstance(data, dict):
            _warn_once(f'corrupt:{user_id}', f'用户 {user_id} 的存档类型异常，将被重置')
            return None
        return data

    def get(self, user_id) -> dict:
        """读存档；不存在或损坏时写入并返回新存档。"""
        key = _uid(user_id)
        with self._lock:
            row = self._read(key)
            if row is not None:
                data = self._decode(key, row[0])
                if data is not None:
                    return _normalize(data)
            data = _normalize(_fresh_save())
            self._write(key, data)
            return data

    def _write(self, user_id: str, data: dict) -> None:
        conn = self._db()
        payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
        now = int(time.time() * 1000)
        conn.execute(
            'INSERT INTO saves(user_id, data, updated_at) VALUES(?, ?, ?) '
            'ON CONFLICT(user_id) DO UPDATE SET data=excluded.data, updated_at=excluded.updated_at',
            (user_id, payload, now),
        )
        conn.commit()

    def put(self, user_id, data) -> dict:
        """整份覆盖写回；返回落库后的存档（已 normalize）。"""
        key = _uid(user_id)
        normalized = _normalize(data)
        with self._lock:
            self._write(key, normalized)
        return normalized

    def reset(self, user_id) -> dict:
        """重置存档，返回全新的空存档。"""
        key = _uid(user_id)
        data = _fresh_save()
        with self._lock:
            self._write(key, data)
        return data

    # -- 导入导出 ---------------------------------------------------------

    def export_text(self, user_id) -> str:
        """导出为可粘贴的文本（优先走 game.save.export_save）。"""
        return _to_text(self.get(user_id))

    def import_text(self, user_id, text: str) -> dict:
        """从文本导入存档；格式不合法时抛 ``ValueError``（消息给用户看）。"""
        key = _uid(user_id)
        data = _from_text(text)
        with self.user_lock(key):
            return self.put(key, data)

    # -- 诊断 -------------------------------------------------------------

    def stats(self) -> dict:
        """存档库概况（``/设置`` 面板显示用）。"""
        with self._lock:
            conn = self._db()
            count = conn.execute('SELECT COUNT(*) FROM saves').fetchone()[0]
            updated = conn.execute('SELECT MAX(updated_at) FROM saves').fetchone()[0] or 0
            size = 0
            try:
                size = os.path.getsize(self.path)
            except OSError:
                pass
        return {
            'users': int(count),
            'last_update': int(updated),
            'db_bytes': int(size),
            'schema_version': SCHEMA_VERSION,
            'save_module': save_module is not None,
        }


def _uid(user_id) -> str:
    """用户 ID 规范化：空值统一成 ``unknown``，避免写出空主键。"""
    text = str(user_id or '').strip()
    return text or 'unknown'


# ---------------------------------------------------------------------------
# 模块级默认仓库（handler 直接用这些函数）
# ---------------------------------------------------------------------------

_store: SaveStore | None = None
_store_lock = threading.RLock()


def get_store() -> SaveStore:
    """取默认仓库（数据库路径 = ``data/saves.db``）。"""
    global _store
    with _store_lock:
        if _store is None:
            _store = SaveStore(runtime.data_path('saves.db'))
        return _store


def use_store(store: SaveStore | None) -> None:
    """替换默认仓库（测试 / 工具用；传 None 表示下次重新创建）。"""
    global _store
    with _store_lock:
        if _store is not None and _store is not store:
            _store.close()
        _store = store


def close() -> None:
    """关闭默认仓库连接。"""
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
            _store = None


def get_save(user_id) -> dict:
    """读用户存档（不存在则创建）。"""
    return get_store().get(user_id)


def put_save(user_id, data: dict) -> dict:
    """整份覆盖写回用户存档。"""
    return get_store().put(user_id, data)


def reset_save(user_id) -> dict:
    """重置用户存档。"""
    return get_store().reset(user_id)


def export_text(user_id) -> str:
    """导出用户存档文本。"""
    return get_store().export_text(user_id)


def import_text(user_id, text: str) -> dict:
    """导入用户存档文本。"""
    return get_store().import_text(user_id, text)


def with_lock(user_id):
    """同一用户串行锁：``with store.with_lock(uid): ...``。"""
    return get_store().lock(user_id)


def stats() -> dict:
    """存档库概况。"""
    return get_store().stats()


def save_module_ready() -> bool:
    """``game.save`` 是否已就绪（降级提示用）。"""
    return save_module is not None
