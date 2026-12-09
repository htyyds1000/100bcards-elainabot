"""服务端发放记账（S2：存档增量校验的权威依据）。

为什么需要这本账
----------------
网页的 ``localStorage`` 是客户端说了算的，玩家可以直接改成"999 个黄金包 + 一堆
不存在的卡"。要判断一次上传里**哪些增量是服务端真发过的**，就必须有一本服务端
自己写的账：任何"给包 / 给卡"的动作（商店买、市场免费领、货架购买、礼物领取、
以后 S1 的抽卡结算）在成功之后都调 :func:`record_grant` 记一行。

两张表（与存档同库 ``data/saves.db``，不需要第二份数据）::

    grants(id INTEGER PK, openid TEXT, kind TEXT, payload TEXT, ts INTEGER)
        服务端发放过的包 / 卡。``payload`` 是 JSON：
            {'pack': 'base:1', 'n': 5}      发了 5 个 base:1
            {'card': '17252811549:329'}     发了一张卡
            {'cards': ['id:age', ...]}      发了一批卡（S1 抽卡结算用）
    baseline(openid TEXT PK, keys INTEGER, packs INTEGER, draws INTEGER, level INTEGER, ts INTEGER)
        "上一次被服务端接受的存档"的快照 + 时间点。``grants_since`` 只统计这个时间点
        之后的发放，因此**已经体现在存档里的旧发放不会被重复放宽**。

对外 API::

    record_grant(openid, kind, payload)      记一次发放（绝不抛异常）
    grants_since(openid, ts)                 -> {'packs','cards','by_pack','by_kind','rows'}
    has_kind(openid, kind)                   这个用户有没有这类发放（S1 接上抽卡后据此收紧）
    snapshot_baseline(openid, save)          写存档快照（每次存档被接受后调）
    read_baseline(openid)                    -> dict | None
    clear(openid=None)                       清账（测试 / 后台用）
    stats(openid=None)                       账目概况（排查用）
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

from .. import runtime

#: 发放类型（``kind``）。前五个是 S2 的上线范围，``draw`` 由 S1 的抽卡结算写入。
KIND_PACK = 'pack'          # 通用"给卡包"（商店买包 / 免费领包 / 货架购买）
KIND_CLAIM = 'claim'        # 市场免费领取（基础包 / 黄金包）
KIND_SHOP = 'shop'          # 金币商店买包
KIND_GIFT = 'gift'          # 礼物码领卡
KIND_CARD = 'card'          # 通用"给卡"
KIND_DRAW = 'draw'          # 抽卡结算（S1 之后接）

#: 会被当成"服务端发过这类东西"的类型（``grants_since`` 不区分，只用于排查/收紧）
KINDS = (KIND_PACK, KIND_CLAIM, KIND_SHOP, KIND_GIFT, KIND_CARD, KIND_DRAW)

#: ``payload`` 里张数的默认值（没写 ``n`` 就是 1）
DEFAULT_COUNT = 1

_TABLES = (
    'CREATE TABLE IF NOT EXISTS grants ('
    ' id INTEGER PRIMARY KEY AUTOINCREMENT,'
    ' openid TEXT NOT NULL,'
    ' kind TEXT NOT NULL,'
    ' payload TEXT,'
    ' ts INTEGER NOT NULL)',
    'CREATE INDEX IF NOT EXISTS idx_grants_openid ON grants(openid, ts)',
    'CREATE TABLE IF NOT EXISTS baseline ('
    ' openid TEXT PRIMARY KEY,'
    ' keys INTEGER NOT NULL DEFAULT 0,'
    ' packs INTEGER NOT NULL DEFAULT 0,'
    ' draws INTEGER NOT NULL DEFAULT 0,'
    ' level INTEGER NOT NULL DEFAULT 0,'
    ' ts INTEGER NOT NULL DEFAULT 0)',
)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_conn_path: str | None = None


# ---------------------------------------------------------------------------
# 连接管理（与 ``game.audit`` 一样的路数：同一个库文件、自己一条连接）
# ---------------------------------------------------------------------------


def db_path() -> str:
    """账本所在库文件（与存档库同一个 ``saves.db``）。"""
    return runtime.data_path('saves.db')


def _conn_get() -> sqlite3.Connection:
    """取连接；数据目录换了会自动重连并补建表。"""
    global _conn, _conn_path
    with _lock:
        path = db_path()
        if _conn is not None and _conn_path == path:
            return _conn
        close()
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        for statement in _TABLES:
            conn.execute(statement)
        conn.commit()
        _conn, _conn_path = conn, path
        return conn


def close() -> None:
    """关闭连接（插件卸载 / 测试收尾）。"""
    global _conn, _conn_path
    with _lock:
        conn, _conn, _conn_path = _conn, None, None
        if conn is not None:
            try:
                conn.commit()
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _uid(openid) -> str:
    """和 ``store`` / ``webstate`` 保持一致的 ID 规范化。"""
    return str(openid or '').strip() or 'unknown'


def _ts(ts=None) -> int:
    """秒级时间戳（显式传入优先，测试可以固定）。"""
    return int(ts) if ts is not None else int(time.time())


def _int(value, default: int = 0) -> int:
    """任意值 → 非负整数（转不动就用默认值）。"""
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return number if number >= 0 else default


def _payload_obj(payload) -> dict:
    """``payload`` 统一成 dict（None / 字符串 / 其它一律尽量还原）。"""
    if isinstance(payload, dict):
        return dict(payload)
    if isinstance(payload, str) and payload.strip():
        try:
            parsed = json.loads(payload)
        except Exception:
            return {'raw': payload}
        return parsed if isinstance(parsed, dict) else {'raw': payload}
    return {}


def _counts_of(payload: dict, kind: str) -> tuple[int, int]:
    """一条 ``payload`` 折算成 ``(发了几个包, 发了几张卡)``。"""
    number = _int(payload.get('n'), DEFAULT_COUNT) or DEFAULT_COUNT
    packs = number if isinstance(payload.get('pack'), str) and payload.get('pack') else 0
    cards = 0
    if isinstance(payload.get('card'), str) and payload.get('card'):
        cards += number
    many = payload.get('cards')
    if isinstance(many, (list, tuple)):
        cards += len([key for key in many if isinstance(key, str) and key])
    if kind == KIND_DRAW and not packs and not cards:
        cards = number            # 抽卡结算只写了张数
    if kind in (KIND_PACK, KIND_CLAIM, KIND_SHOP) and not packs and not cards:
        packs = 0                 # 其它情况按"没发东西"处理，宁少不多
    return packs, cards


# ---------------------------------------------------------------------------
# 记账
# ---------------------------------------------------------------------------


def record_grant(openid, kind, payload=None, *, ts=None) -> bool:
    """记一次服务端发放，返回是否写成功。

    **绝不抛异常**：记账只是旁路，写失败（库锁、磁盘满……）只记一条 warning，
    主流程照常走完 —— 少记一笔的后果是"下次上传时这笔增量被判超限"，
    而 throw 的后果是整个领包/买包流程崩掉，两害相权取轻。
    """
    key = _uid(openid)
    try:
        body = json.dumps(_payload_obj(payload), ensure_ascii=False, default=str)
        with _lock:
            conn = _conn_get()
            conn.execute(
                'INSERT INTO grants(openid, kind, payload, ts) VALUES(?, ?, ?, ?)',
                (key, str(kind or KIND_PACK)[:32], body[:4000], _ts(ts)),
            )
            conn.commit()
        return True
    except Exception as error:
        try:
            runtime.log.warning(f'写发放账本失败（不影响主流程）：{key} / {kind} / {error}')
        except Exception:      # pragma: no cover - 连日志都坏了也不能抛
            pass
        return False


def record_pack(openid, pack_key, count: int = 1, *, kind=KIND_PACK, ts=None) -> bool:
    """记"发了 N 个某种卡包"（最常用的形式）。"""
    return record_grant(openid, kind, {'pack': str(pack_key), 'n': _int(count, 1) or 1}, ts=ts)


def record_card(openid, card_key, *, kind=KIND_GIFT, ts=None) -> bool:
    """记"发了一张卡"。"""
    return record_grant(openid, kind, {'card': str(card_key)}, ts=ts)


def grants_of(openid, since: int = 0, limit: int = 5000) -> list[dict]:
    """列出该用户 ``since``（含）之后的发放记录，按时间正序。"""
    key = _uid(openid)
    try:
        with _lock:
            rows = _conn_get().execute(
                'SELECT kind, payload, ts FROM grants WHERE openid=? AND ts>=? '
                'ORDER BY id ASC LIMIT ?', (key, int(since or 0), int(limit)),
            ).fetchall()
    except Exception as error:
        runtime.log.warning(f'读取发放账本失败（{key}）：{error}')
        return []
    out = []
    for kind, payload, ts in rows:
        out.append({'kind': kind, 'payload': _payload_obj(payload), 'ts': int(ts or 0)})
    return out


def granted_since(openid, ts: int = 0) -> dict:
    """该时间点（含）之后服务端发放的东西，折算成"能被存档增量解释"的数量。

    返回::

        {'packs': 总包数, 'cards': 总卡数,
         'by_pack': {'base:1': 5, ...}, 'by_kind': {'claim': 3, ...}, 'rows': [...]}
    """
    rows = grants_of(openid, ts)
    packs = cards = 0
    by_pack: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    for row in rows:
        body = row.get('payload') or {}
        kind = str(row.get('kind') or '')
        add_packs, add_cards = _counts_of(body, kind)
        packs += add_packs
        cards += add_cards
        pack_key = body.get('pack')
        if add_packs and isinstance(pack_key, str) and pack_key:
            by_pack[pack_key] = by_pack.get(pack_key, 0) + add_packs
        by_kind[kind] = by_kind.get(kind, 0) + add_packs + add_cards
    return {'packs': packs, 'cards': cards, 'by_pack': by_pack,
            'by_kind': by_kind, 'rows': rows}


def has_kind(openid, kind) -> bool:
    """这个用户有没有某类发放（抽卡租约记账上线后据此关掉"过渡期放宽"）。"""
    key = _uid(openid)
    try:
        with _lock:
            row = _conn_get().execute(
                'SELECT 1 FROM grants WHERE openid=? AND kind=? LIMIT 1',
                (key, str(kind or '')),
            ).fetchone()
    except Exception as error:
        runtime.log.warning(f'查询发放类型失败（{key}）：{error}')
        return False
    return row is not None


# ---------------------------------------------------------------------------
# 存档快照（baseline）
# ---------------------------------------------------------------------------


def save_counts(save: dict) -> dict:
    """从一份存档里取"账本关心的四个数"。"""
    save = save if isinstance(save, dict) else {}
    keys = save.get('keys')
    key_count = len([key for key in keys if isinstance(key, str)]) \
        if isinstance(keys, (list, tuple)) else 0
    packs = save.get('packs')
    total_packs = 0
    if isinstance(packs, dict):
        for value in packs.values():
            total_packs += _int(value)
    level = save.get('level')
    level_value = _int(level.get('lv'), 1) if isinstance(level, dict) else 1
    return {'keys': key_count, 'packs': total_packs,
            'draws': _int(save.get('draws')), 'level': max(1, level_value)}


def snapshot_baseline(openid, save: dict, *, ts=None) -> dict | None:
    """把"这次被接受的存档"记成新的基线快照，返回写入的行。

    ``ts`` 是往后 ``grants_since`` 的起点：**基线之前**的发放已经体现在这份存档里，
    再算一遍会把上限放宽一次（宽松方向，但没必要，所以按基线切一刀）。
    """
    key = _uid(openid)
    counts = save_counts(save)
    moment = _ts(ts)
    try:
        with _lock:
            conn = _conn_get()
            conn.execute(
                'INSERT INTO baseline(openid, keys, packs, draws, level, ts) '
                'VALUES(?, ?, ?, ?, ?, ?) '
                'ON CONFLICT(openid) DO UPDATE SET keys=excluded.keys, packs=excluded.packs,'
                ' draws=excluded.draws, level=excluded.level, ts=excluded.ts',
                (key, counts['keys'], counts['packs'], counts['draws'],
                 counts['level'], moment),
            )
            conn.commit()
        return {'openid': key, **counts, 'ts': moment}
    except Exception as error:
        runtime.log.warning(f'写基线快照失败（不影响主流程）：{key} / {error}')
        return None


def read_baseline(openid) -> dict | None:
    """读基线快照；没有记录返回 ``None``。"""
    key = _uid(openid)
    try:
        with _lock:
            row = _conn_get().execute(
                'SELECT keys, packs, draws, level, ts FROM baseline WHERE openid=?',
                (key,),
            ).fetchone()
    except Exception as error:
        runtime.log.warning(f'读取基线快照失败（{key}）：{error}')
        return None
    if row is None:
        return None
    return {'openid': key, 'keys': int(row[0] or 0), 'packs': int(row[1] or 0),
            'draws': int(row[2] or 0), 'level': int(row[3] or 0), 'ts': int(row[4] or 0)}


def baseline_ts(openid) -> int:
    """基线时间点（没有基线就是 0 = 从最早的发放算起，宽松方向）。"""
    baseline = read_baseline(openid)
    return int(baseline.get('ts') or 0) if baseline else 0


# ---------------------------------------------------------------------------
# 维护 / 排查
# ---------------------------------------------------------------------------


def clear(openid=None) -> int:
    """清账：给 ``openid`` 就只清这个人，否则全清；返回删掉的发放条数。"""
    try:
        with _lock:
            conn = _conn_get()
            if openid is None:
                count = conn.execute('SELECT COUNT(*) FROM grants').fetchone()[0]
                conn.execute('DELETE FROM grants')
                conn.execute('DELETE FROM baseline')
            else:
                key = _uid(openid)
                count = conn.execute(
                    'SELECT COUNT(*) FROM grants WHERE openid=?', (key,)).fetchone()[0]
                conn.execute('DELETE FROM grants WHERE openid=?', (key,))
                conn.execute('DELETE FROM baseline WHERE openid=?', (key,))
            conn.commit()
        return int(count or 0)
    except Exception as error:
        runtime.log.warning(f'清理发放账本失败：{error}')
        return 0


def stats(openid=None) -> dict:
    """账目概况（排查 / 后台用）。"""
    try:
        with _lock:
            conn = _conn_get()
            if openid is None:
                grants = conn.execute('SELECT COUNT(*) FROM grants').fetchone()[0]
                users = conn.execute('SELECT COUNT(DISTINCT openid) FROM grants').fetchone()[0]
            else:
                key = _uid(openid)
                grants = conn.execute(
                    'SELECT COUNT(*) FROM grants WHERE openid=?', (key,)).fetchone()[0]
                users = 1 if grants else 0
    except Exception as error:
        runtime.log.warning(f'统计发放账本失败：{error}')
        grants = users = 0
    return {'grants': int(grants or 0), 'users': int(users or 0), 'db': db_path()}
