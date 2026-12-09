"""抽卡随机数租约 + 服务端回放验算（``docs/PLAN_SECURE.md`` 的 S1）。

为什么需要它
------------
原版网页的抽卡结果完全由 ``crypto.getRandomValues`` / ``Math.random`` 决定
（抽到哪个人、月龄、稀有度、天赋、drama、保底）。桥接脚本
（``assets/web/bridge.js``）在开包**之前**先向服务端领一个随机数种子，把这两个
随机源临时换成 ``mulberry32(seed)`` 的确定性流；开完包再把存档传上来。

服务端拿同一个 seed，在**自己的存档**上回放同一包
（:func:`game.packs.open_pack`，与 Node 端同 seed 逐张一致的 1:1 移植），
然后把回放结果和客户端上传的存档做关键字段比对：

* 完全一致 → 这次抽卡是真的，接受（``revision + 1``）；
* 不一致   → 拒绝并把**服务端权威存档**退回去（客户端被纠正，作弊无效）。

作弊路径由此封死：改 ``localStorage`` 加卡/加包、拿到 seed 后跳过几次随机数
想抽到 UR、重放旧租约、并发多端同时抽 —— 全部在回放比对这一步露馅。

数据表（与存档库同一个 sqlite 文件 ``data/saves.db``）
-----------------------------------------------------
``draw_leases(id TEXT PRIMARY KEY, openid TEXT, seed TEXT, pack TEXT,
revision INTEGER, created_at INTEGER, used INTEGER DEFAULT 0)``

对外 API::

    issue(openid, pack, revision) -> {'lease_id', 'seed', 'ttl'}
    consume(lease_id, openid) -> dict | None        # 归属 / TTL / 未使用，取用即 used=1
    peek(lease_id) -> dict | None                   # 只读（测试 / 排查）
    verify(openid, lease, uploaded, server_save) -> dict   # 回放 + 逐字段比对

安全约定：``consume`` 用一条 ``UPDATE ... WHERE used=0`` 的原子语句保证**一次性**，
并发两端只有一个能拿到真值；同一用户再领新租约时，旧租约立刻作废。
"""

from __future__ import annotations

import copy
import secrets
import sqlite3
import threading
import time

from .. import runtime
from . import packs

#: 默认租约有效期（秒）；可由配置 ``security.lease_ttl`` 覆盖
LEASE_TTL = 300
#: seed 的字节数（``secrets.token_hex(16)`` → 32 个十六进制字符）
SEED_BYTES = 16
#: 租约 id 的字节数（24 个十六进制字符，够长且比 UUID 短）
ID_BYTES = 12
#: 过期多久之后的租约行可以被物理清理（秒）：留一段时间给排查 / 审计
PURGE_AFTER = 7 * 24 * 3600

_TABLE = (
    'CREATE TABLE IF NOT EXISTS draw_leases('
    ' id TEXT PRIMARY KEY,'
    ' openid TEXT NOT NULL,'
    ' seed TEXT NOT NULL,'
    ' pack TEXT,'
    ' revision INTEGER DEFAULT 0,'
    ' created_at INTEGER NOT NULL,'
    ' used INTEGER DEFAULT 0)',
    'CREATE INDEX IF NOT EXISTS idx_draw_leases_user ON draw_leases(openid, used)',
    'CREATE INDEX IF NOT EXISTS idx_draw_leases_time ON draw_leases(created_at)',
)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_conn_path: str | None = None

#: 无法 1:1 回放的卡包档位（前世 / 同名包在客户端会走 ``drawId()`` 的
#: ``crypto.getRandomValues(Uint32Array(2))`` 循环，Python 侧没有逐位移植这两个
#: 分支）：遇到它们只记账、不判罪（见 :func:`verify` 的 ``unverifiable``）。
UNVERIFIABLE_KINDS = ('past', 'namesake')


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def ttl() -> int:
    """租约有效期（秒）：``security.lease_ttl``，非法值退回 :data:`LEASE_TTL`。"""
    try:
        value = int(runtime.config_get('security.lease_ttl', LEASE_TTL))
    except (TypeError, ValueError):
        return LEASE_TTL
    return max(30, min(3600, value))


def strict() -> bool:
    """严格模式（``security.strict``）：无法判定 / 增量可疑时是否直接拒绝。"""
    return bool(runtime.config_get('security.strict', False))


def _threshold(path: str, default: int = 0) -> int:
    try:
        return int(runtime.config_get(path, default))
    except (TypeError, ValueError):
        return default


def suspicious_packs() -> int:
    """无租约写回时"卡包净增"的可疑阈值（``security.suspicious_packs``）。"""
    return _threshold('security.suspicious_packs', 0)


def suspicious_keys() -> int:
    """无租约写回时"收藏净增"的可疑阈值（``security.suspicious_keys``）。"""
    return _threshold('security.suspicious_keys', 0)


# ---------------------------------------------------------------------------
# 连接管理（与 audit / ledger 同一套做法：各自一条连接，同库同文件）
# ---------------------------------------------------------------------------


def db_path() -> str:
    """租约表所在的库（与存档库同一个文件）。"""
    return runtime.data_path('saves.db')


def _conn_get() -> sqlite3.Connection:
    global _conn, _conn_path
    with _lock:
        path = db_path()
        if _conn is not None and _conn_path == path:
            return _conn
        close()
        parent = path.rsplit('/', 1)[0] if '/' in path else ''
        if parent:
            import os

            os.makedirs(parent, exist_ok=True)
        conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        for statement in _TABLE:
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


def _uid(openid) -> str:
    """和 ``store`` / ``webstate`` 保持一致的 ID 规范化。"""
    return str(openid or '').strip() or 'unknown'


def _now() -> int:
    return int(time.time())


# ---------------------------------------------------------------------------
# 签发 / 取用
# ---------------------------------------------------------------------------


def issue(openid, pack: str = '', revision=0) -> dict:
    """签发一个抽卡租约：返回 ``{'lease_id', 'seed', 'ttl'}``。

    * ``seed`` 是 ``secrets.token_hex(16)``（32 个十六进制字符 = 128 位）；
    * 同一用户**未使用的旧租约立刻作废**（一个玩家同一时刻只有一次抽卡"骰子"，
      免得旧种子被攒着用来挑结果）；
    * ``pack`` 为空表示"客户端开包时还不知道是哪个包"（桥接脚本在用户按下的
      那一刻领租约，页面里没有现成的卡包名）；验算时由服务端按存档差量反推。
    """
    key = _uid(openid)
    seed = secrets.token_hex(SEED_BYTES)
    lease_id = secrets.token_hex(ID_BYTES)
    try:
        want = int(revision)
    except (TypeError, ValueError):
        want = 0
    now = _now()
    with _lock:
        conn = _conn_get()
        # 旧租约作废（含过期的）：同一用户同一时刻只留一个可用租约
        conn.execute(
            'UPDATE draw_leases SET used=1 WHERE openid=? AND used=0', (key,))
        conn.execute(
            'INSERT INTO draw_leases(id, openid, seed, pack, revision, created_at, used)'
            ' VALUES(?, ?, ?, ?, ?, ?, 0)',
            (lease_id, key, seed, str(pack or '')[:64], want, now))
        conn.execute('DELETE FROM draw_leases WHERE created_at < ?', (now - PURGE_AFTER,))
        conn.commit()
    return {'lease_id': lease_id, 'seed': seed, 'ttl': ttl()}


def consume(lease_id, openid) -> dict | None:
    """取用一个租约；归属不符 / 过期 / 已用过都返回 ``None``。

    取用即 ``used=1``：同一条租约第二次来拿时必然拿不到（原子的
    ``UPDATE ... WHERE used=0`` 保证并发下也只有一个赢家）。
    """
    lid = str(lease_id or '').strip()
    if not lid:
        return None
    key = _uid(openid)
    now = _now()
    with _lock:
        conn = _conn_get()
        row = conn.execute(
            'SELECT id, openid, seed, pack, revision, created_at, used'
            ' FROM draw_leases WHERE id=?', (lid,)).fetchone()
        if row is None:
            return None
        row_id, row_openid, seed, pack, revision, created_at, used = row
        if str(row_openid or '') != key or int(used or 0):
            return None
        if int(created_at or 0) + ttl() < now:
            return None
        changed = conn.execute(
            'UPDATE draw_leases SET used=1 WHERE id=? AND used=0', (lid,)).rowcount
        conn.commit()
        if not changed:
            return None
    return {
        'lease_id': str(row_id), 'seed': str(seed), 'pack': str(pack or ''),
        'revision': int(revision or 0), 'created_at': int(created_at or 0),
    }


def peek(lease_id) -> dict | None:
    """只读一个租约（不置 ``used``；测试与排查用）。"""
    lid = str(lease_id or '').strip()
    if not lid:
        return None
    with _lock:
        row = _conn_get().execute(
            'SELECT id, openid, seed, pack, revision, created_at, used'
            ' FROM draw_leases WHERE id=?', (lid,)).fetchone()
    if row is None:
        return None
    return {
        'lease_id': str(row[0]), 'openid': str(row[1] or ''), 'seed': str(row[2]),
        'pack': str(row[3] or ''), 'revision': int(row[4] or 0),
        'created_at': int(row[5] or 0), 'used': int(row[6] or 0),
        'expires_at': int(row[5] or 0) + ttl(),
    }


def unused_count(openid) -> int:
    """该用户当前还有几个可用租约（正常情况是 0 或 1）。"""
    key = _uid(openid)
    with _lock:
        row = _conn_get().execute(
            'SELECT COUNT(1) FROM draw_leases WHERE openid=? AND used=0 AND created_at>=?',
            (key, _now() - ttl())).fetchone()
    return int(row[0] or 0) if row else 0


def purge() -> int:
    """物理清理早就过期、再也用不到的租约行（返回清理条数）。"""
    with _lock:
        conn = _conn_get()
        removed = conn.execute(
            'DELETE FROM draw_leases WHERE created_at < ?', (_now() - PURGE_AFTER,)).rowcount
        conn.commit()
    return int(removed or 0)


# ---------------------------------------------------------------------------
# 回放 + 比对
# ---------------------------------------------------------------------------


def seed_value(seed) -> int:
    """seed（32 位十六进制文本或整数）→ mulberry32 的 32 位状态初值。

    ``mulberry32`` 只看低 32 位（``state = seed & 0xFFFFFFFF``），所以这里取
    十六进制串的**最后 8 位**，与 Python/Node 两端完全一致。
    """
    if isinstance(seed, int):
        return seed & 0xFFFFFFFF
    text = str(seed or '').strip().lower()
    if not text:
        return 0
    try:
        return int(text, 16) & 0xFFFFFFFF
    except ValueError:
        return 0


def replay(server_save: dict, pack: str, seed) -> dict:
    """在服务端存档上回放一次开包，返回回放后的存档（不改传入的存档）。"""
    state = copy.deepcopy(server_save if isinstance(server_save, dict) else {})
    # 先把"老存档缺字段"补齐（尤其 drama）：这一步用不到租约的随机流，
    # 必须在创建 seeded rng **之前**做，否则会多消耗一次随机数让序列错位。
    packs.normalize_save(state)
    return packs.open_pack(pack, state, rng=packs.mulberry32(seed_value(seed)))['state']


def infer_pack(server_save: dict, uploaded: dict) -> str | None:
    """从"服务端存档 → 上传存档"的卡包差量反推这次开的是哪个包。

    只在客户端领租约时还不知道包名（``pack`` 为空）时使用；恰好一个包减少才算
    认定成功，其它情况一律返回 ``None``（判不了就不判罪）。
    """
    before = _packs(server_save)
    after = _packs(uploaded)
    changed = [key for key in before if after.get(key, 0) < before.get(key, 0)]
    if len(changed) == 1:
        return changed[0]
    return None


def unverifiable_pack(pack: str) -> bool:
    """这个包能不能被 1:1 回放（前世 / 同名包不能，见 ``UNVERIFIABLE_KINDS``）。"""
    kind = str(pack or '').split(':')[0]
    return kind in UNVERIFIABLE_KINDS


def _keys(save) -> list[str]:
    result = []
    for item in (save or {}).get('keys') or []:
        if isinstance(item, str) and item:
            result.append(item)
    return result


def _packs(save) -> dict:
    result = {}
    for key, value in ((save or {}).get('packs') or {}).items():
        try:
            count = int(value)
        except (TypeError, ValueError):
            continue
        if count:
            result[str(key)] = count
    return result


def _pity(save, field: str) -> tuple:
    value = (save or {}).get(field)
    if not isinstance(value, dict):
        return (False, 0.0)
    try:
        boost = round(float(value.get('boost') or 0), 6)
    except (TypeError, ValueError):
        boost = 0.0
    return (bool(value.get('off')), boost)


def _drama(save) -> dict:
    value = (save or {}).get('drama')
    if not isinstance(value, dict):
        return {'left': [], 'targets': [], 'queue': []}
    return {
        'left': [item for item in (value.get('left') or [])],
        'targets': [item for item in (value.get('targets') or [])],
        'queue': [item for item in (value.get('queue') or [])],
    }


def _wishes(save) -> list:
    return [item for item in ((save or {}).get('wishHistory') or [])]


def compare(server_save: dict, replayed: dict, uploaded: dict) -> list[str]:
    """比对"回放结果"与"客户端上传"，返回不一致的字段名列表（空 = 一致）。

    只比**这次抽卡本该改变的字段**（方案里点名的那些），其它字段（元数据、
    收藏、奖杯、卡面备注……）完全不参与判定，避免误伤正常玩法。
    """
    bad: list[str] = []
    before = set(_keys(server_save))
    uploaded_keys = _keys(uploaded)
    replayed_keys = _keys(replayed)
    # ① 卡：不许凭空多、也不许被"抽走"
    if before - set(uploaded_keys):
        bad.append('keys_removed')
    if (set(uploaded_keys) - before) != (set(replayed_keys) - before):
        bad.append('keys')
    # ② 卡包：开掉几个、还剩几个必须对上
    if _packs(uploaded) != _packs(replayed):
        bad.append('packs')
    # ③ 开包次数
    try:
        if int((uploaded or {}).get('draws') or 0) != int((replayed or {}).get('draws') or 0):
            bad.append('draws')
    except (TypeError, ValueError):
        bad.append('draws')
    # ④ 保底与剧情保底：这是"跳过几次随机数抽 UR"最先露馅的地方
    for field in ('pity', 'pitySR'):
        if _pity(uploaded, field) != _pity(replayed, field):
            bad.append(field)
    try:
        if int((uploaded or {}).get('urPity') or 0) != int((replayed or {}).get('urPity') or 0):
            bad.append('urPity')
    except (TypeError, ValueError):
        bad.append('urPity')
    if _wishes(uploaded) != _wishes(replayed):
        bad.append('wishHistory')
    # drama 只在"服务端存档本来就有"时比：全新存档的 drama 是客户端第一次
    # 打开页面时现抽的（那次用的是真随机），跟服务端重算的值天然可能不同。
    if isinstance((server_save or {}).get('drama'), dict) and _drama(uploaded) != _drama(replayed):
        bad.append('drama')
    return bad


def verify(openid, lease: dict, uploaded: dict, server_save: dict) -> dict:
    """回放 + 比对，返回判定结果（**不写库**，调用方决定接受还是 409）。

    返回 ``{'ok', 'reason', 'pack', 'fields', 'cards'}``：

    * ``ok=True``：回放与上传完全一致，``cards`` 是这次新增的卡（记入发放账本用）；
    * ``ok=False, reason='unverifiable'``：这个包服务端没法 1:1 回放
      （前世 / 同名包），由调用方按 ``security.strict`` 决定放行还是拒绝；
    * ``ok=False, reason='no_pack'``：连开的是哪个包都判不出来（不给种子判罪）；
    * ``ok=False, reason='mismatch'``：露馅了，``fields`` 是被改动的字段。
    """
    pack = str(lease.get('pack') or '')
    if not pack:
        pack = infer_pack(server_save, uploaded) or ''
    if not pack:
        return {'ok': False, 'reason': 'no_pack', 'pack': '', 'fields': [], 'cards': []}
    if unverifiable_pack(pack):
        return {'ok': False, 'reason': 'unverifiable', 'pack': pack,
                'fields': [], 'cards': []}
    replayed = replay(server_save, pack, lease.get('seed'))
    fields = compare(server_save, replayed, uploaded)
    before = set(_keys(server_save))
    cards = [key for key in _keys(replayed) if key not in before]
    return {'ok': not fields, 'reason': 'ok' if not fields else 'mismatch',
            'pack': pack, 'fields': fields, 'cards': cards}


def degraded_check(server_save: dict, uploaded: dict) -> dict:
    """无租约写回的降级校验（S1 只记录，``strict`` 时才拒绝）。

    只看两件事：卡包总数净增、收藏净增。超过阈值就返回 ``{'suspicious': True}``
    并给出各种增量，调用方负责写 ``suspicious`` 日志。
    """
    before_packs = sum(_packs(server_save).values())
    after_packs = sum(_packs(uploaded).values())
    before_keys = len(_keys(server_save))
    after_keys = len(_keys(uploaded))
    gained_packs = after_packs - before_packs
    gained_keys = after_keys - before_keys
    return {
        'suspicious': gained_packs > suspicious_packs() or gained_keys > suspicious_keys(),
        'gained_packs': gained_packs,
        'gained_keys': gained_keys,
        'packs_before': before_packs,
        'packs_after': after_packs,
        'keys_before': before_keys,
        'keys_after': after_keys,
    }
