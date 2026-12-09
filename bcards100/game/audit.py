"""操作日志 / 分享登记 / 玩家档案只读查询 —— 管理后台的数据层。

设计
----
* 与 :mod:`game.store`、:mod:`game.auction`、:mod:`game.auth` 一样，数据都落在
  插件自己的库文件 ``runtime.data_path('saves.db')``；本模块**自己持一条 sqlite
  连接**（和 ``game/auction.py`` 的做法一致），绝不碰别人的连接对象。
* 三张表（都是本模块建的，别人的存档表只读）::

      logs(id INTEGER PK, ts, kind, actor, target, detail, meta)
      share_log(code TEXT PK, ts, sharer, card, claimer, claimed_at,
                status, revoked_at, note)

* ``logs`` 是纯追加的操作流水：抽卡 / 买包 / 货架购买 / 收藏 / 分享 / 领礼物 /
  拍卖上架、出价、结算 / 管理员撤销，各打一行。
  **写日志失败只 warning、绝不抛异常** —— 打点永远不能影响主流程
  （见 :func:`log`）。
* ``share_log`` 是"分享 = 把卡送出去"之后唯一还知道这张卡原主人是谁的地方：
  礼物码 → (发起人, 卡键, 领取人, 状态)。管理后台的"分享记录"列表与
  "取消分享"都靠它（见 :func:`record_share` / :func:`claim_share` /
  :func:`revoke_share`）。
* 玩家档案（``saves`` 表）与拍卖行（``auctions`` 表）都只**读**不写：
  :func:`players` / :func:`player` / :func:`auctions` / :func:`auction_row` 给管理
  后台列数据用，卡牌列表的加工（名字/稀有度/收藏序号）在 ``handlers/web.py`` 里
  借 :mod:`game.collection` 完成 —— 这里只管"从库里把行捞出来"。
  唯一的例外是撤销拍卖时那两个"状态翻转"辅助函数（:func:`mark_auction_revoked` /
  :func:`unmark_auction_revoked`）：它们只是把 ``auctions.status`` 从 ``open``
  改成 ``revoked``（条件更新，抢到的那一方继续），不碰拍卖的任何业务规则。

状态机（``share_log.status``）
------------------------------
``open``（已分享、还没人领） → ``claimed``（已领取） → ``revoked``（管理员撤销）；
撤销是**终态**：重复撤销返回 ``already_revoked``，不会二次搬卡或二次退款。
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

from .. import runtime

#: 分享状态
SHARE_OPEN = 'open'          # 已分享，等对方领
SHARE_CLAIMED = 'claimed'    # 对方已经领走了
SHARE_REVOKED = 'revoked'    # 管理员撤销（终态）

#: 日志字段长度上限（防止一条日志把库撑大）
MAX_KIND = 32
MAX_ACTOR = 128
MAX_TARGET = 128
MAX_DETAIL = 512
MAX_META = 2000

_TABLE = (
    'CREATE TABLE IF NOT EXISTS logs ('
    ' id INTEGER PRIMARY KEY AUTOINCREMENT,'
    ' ts INTEGER NOT NULL DEFAULT 0,'
    " kind TEXT NOT NULL DEFAULT '',"
    " actor TEXT NOT NULL DEFAULT '',"
    " target TEXT NOT NULL DEFAULT '',"
    " detail TEXT NOT NULL DEFAULT '',"
    " meta TEXT NOT NULL DEFAULT '{}')",
    'CREATE INDEX IF NOT EXISTS idx_logs_kind ON logs(kind, id)',
    'CREATE INDEX IF NOT EXISTS idx_logs_actor ON logs(actor, id)',
    'CREATE TABLE IF NOT EXISTS share_log ('
    ' code TEXT PRIMARY KEY,'
    ' ts INTEGER NOT NULL DEFAULT 0,'
    " sharer TEXT NOT NULL DEFAULT '',"
    " card TEXT NOT NULL DEFAULT '',"
    " claimer TEXT NOT NULL DEFAULT '',"
    ' claimed_at INTEGER NOT NULL DEFAULT 0,'
    " status TEXT NOT NULL DEFAULT 'open',"
    ' revoked_at INTEGER NOT NULL DEFAULT 0,'
    " note TEXT NOT NULL DEFAULT '')",
    'CREATE INDEX IF NOT EXISTS idx_share_log_status ON share_log(status, ts)',
    'CREATE INDEX IF NOT EXISTS idx_share_log_sharer ON share_log(sharer, ts)',
)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_conn_path: str | None = None


# ---------------------------------------------------------------------------
# 连接管理
# ---------------------------------------------------------------------------


def db_path() -> str:
    """日志库路径（与存档库同一个文件）。"""
    return runtime.data_path('saves.db')


def _conn_get() -> sqlite3.Connection:
    """本模块自己的 sqlite 连接（数据目录换了会自动重连并补建表）。"""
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


def _text(value, limit: int) -> str:
    """任意值 → 截断后的单行文本（日志字段一律按文本存，避免类型炸库）。"""
    text = '' if value is None else str(value)
    text = text.replace('\r', ' ').replace('\n', ' ')
    return text[:limit]


def _ts(ts=None) -> int:
    """秒级时间戳（显式传入优先，测试可以用固定值）。"""
    return int(ts) if ts is not None else int(time.time())


# ---------------------------------------------------------------------------
# 操作日志
# ---------------------------------------------------------------------------


def log(kind, actor: str = '', target: str = '', detail: str = '', **meta) -> bool:
    """记一条操作日志，返回是否写成功。

    **绝不抛异常**：打点只是旁路，写日志失败（锁超时、磁盘满、库损坏……）
    只记一条 warning，主流程照常走完。
    """
    try:
        payload = '{}'
        if meta:
            try:
                payload = json.dumps({key: value for key, value in meta.items()},
                                     ensure_ascii=False, default=str)
            except Exception:      # 元数据里有不可序列化的东西：退化成字符串
                payload = json.dumps({key: str(value) for key, value in meta.items()},
                                     ensure_ascii=False)
        conn = _conn_get()
        conn.execute(
            'INSERT INTO logs(ts, kind, actor, target, detail, meta) VALUES(?, ?, ?, ?, ?, ?)',
            (_ts(), _text(kind, MAX_KIND), _text(actor, MAX_ACTOR),
             _text(target, MAX_TARGET), _text(detail, MAX_DETAIL),
             payload[:MAX_META]),
        )
        conn.commit()
        return True
    except Exception as error:
        try:
            runtime.log.warning(f'写操作日志失败（不影响主流程）：{kind} / {error}')
        except Exception:           # pragma: no cover - 连日志系统都坏了也不能抛
            pass
        return False


def _row_log(row) -> dict:
    """``logs`` 一行 → dict（``meta`` 解回对象，坏 JSON 给空字典）。"""
    log_id, ts, kind, actor, target, detail, meta = row
    try:
        parsed = json.loads(meta) if meta else {}
    except Exception:
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {'value': parsed}
    return {
        'id': int(log_id or 0), 'ts': int(ts or 0), 'kind': str(kind or ''),
        'actor': str(actor or ''), 'target': str(target or ''),
        'detail': str(detail or ''), 'meta': parsed,
        'time': _time_text(ts),
    }


def _time_text(ts) -> str:
    """秒级时间戳 → ``YYYY-MM-DD HH:MM:SS``（本地时区，给后台表格直接显示）。"""
    try:
        return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(int(ts or 0)))
    except Exception:               # pragma: no cover - 时间戳被写坏时的兜底
        return ''


def _where(kind=None, actor=None) -> tuple[str, list]:
    """拼 ``WHERE``（``kind`` / ``actor`` 都是精确匹配，None 表示不过滤）。"""
    clauses, values = [], []
    if kind:
        clauses.append('kind=?')
        values.append(_text(kind, MAX_KIND))
    if actor:
        clauses.append('actor=?')
        values.append(_text(actor, MAX_ACTOR))
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), values


def query(kind=None, actor=None, limit: int = 50, offset: int = 0) -> list[dict]:
    """按类型/操作者查日志（新的在前）。"""
    try:
        size = max(1, min(500, int(limit or 50)))
        start = max(0, int(offset or 0))
        where, values = _where(kind, actor)
        rows = _conn_get().execute(
            'SELECT id, ts, kind, actor, target, detail, meta FROM logs'
            + where + ' ORDER BY id DESC LIMIT ? OFFSET ?',
            (*values, size, start),
        ).fetchall()
    except Exception as error:
        runtime.log.warning(f'读取操作日志失败：{error}')
        return []
    return [_row_log(row) for row in rows]


def count(kind=None, actor=None) -> int:
    """日志条数（带同样的过滤条件）。"""
    try:
        where, values = _where(kind, actor)
        row = _conn_get().execute('SELECT COUNT(*) FROM logs' + where, values).fetchone()
        return int(row[0] or 0) if row else 0
    except Exception as error:
        runtime.log.warning(f'统计操作日志失败：{error}')
        return 0


def kinds() -> list[dict]:
    """所有出现过的日志类型 + 条数（后台下拉框用，条数多的在前）。"""
    try:
        rows = _conn_get().execute(
            'SELECT kind, COUNT(*) FROM logs GROUP BY kind ORDER BY COUNT(*) DESC, kind ASC'
        ).fetchall()
    except Exception as error:
        runtime.log.warning(f'读取日志类型失败：{error}')
        return []
    return [{'kind': str(row[0] or ''), 'count': int(row[1] or 0)} for row in rows]


def stats() -> dict:
    """日志概况（``/设置`` 与后台页脚展示用）。"""
    try:
        conn = _conn_get()
        total = conn.execute('SELECT COUNT(*) FROM logs').fetchone()[0]
        shares = conn.execute('SELECT COUNT(*) FROM share_log').fetchone()[0]
        latest = conn.execute('SELECT MAX(ts) FROM logs').fetchone()[0] or 0
    except Exception as error:
        runtime.log.warning(f'读取日志概况失败：{error}')
        return {'logs': 0, 'shares': 0, 'last_ts': 0, 'db': db_path()}
    return {'logs': int(total or 0), 'shares': int(shares or 0),
            'last_ts': int(latest or 0), 'db': db_path()}


# ---------------------------------------------------------------------------
# 分享登记（礼物码 → 发起人 / 卡 / 领取人 / 状态）
# ---------------------------------------------------------------------------


def _row_share(row) -> dict | None:
    """``share_log`` 一行 → dict。"""
    if row is None:
        return None
    code, ts, sharer, card, claimer, claimed_at, status, revoked_at, note = row
    return {
        'code': str(code or ''), 'ts': int(ts or 0), 'time': _time_text(ts),
        'sharer': str(sharer or ''), 'card': str(card or ''),
        'claimer': str(claimer or ''), 'claimed_at': int(claimed_at or 0),
        'claimed_time': _time_text(claimed_at) if claimed_at else '',
        'status': str(status or SHARE_OPEN),
        'revoked_at': int(revoked_at or 0),
        'revoked_time': _time_text(revoked_at) if revoked_at else '',
        'note': str(note or ''),
    }


def record_share(code, sharer, card, note: str = '', ts=None) -> dict | None:
    """登记一次分享（同一个码重复登记只更新发起人/卡，不覆盖已有的领取状态）。"""
    text = str(code or '').strip()
    if not text:
        return None
    try:
        conn = _conn_get()
        conn.execute(
            'INSERT INTO share_log(code, ts, sharer, card, claimer, claimed_at,'
            ' status, revoked_at, note) VALUES(?, ?, ?, ?, \'\', 0, ?, 0, ?) '
            'ON CONFLICT(code) DO UPDATE SET sharer=excluded.sharer, card=excluded.card,'
            ' note=CASE WHEN excluded.note<>"" THEN excluded.note ELSE share_log.note END',
            (text, _ts(ts), _text(sharer, MAX_ACTOR), _text(card, MAX_TARGET),
             SHARE_OPEN, _text(note, MAX_DETAIL)),
        )
        conn.commit()
    except Exception as error:
        # 登记失败不影响分享主流程（卡已经送出去了），只是后台少一条可撤销记录
        runtime.log.warning(f'登记分享失败（不影响分享）：{text[:12]}… / {error}')
        return None
    return get_share(text)


def claim_share(code, claimer, ts=None) -> bool:
    """把分享标记成"已领取"（只有 ``open`` 的记录会被改动）。"""
    text = str(code or '').strip()
    if not text:
        return False
    try:
        conn = _conn_get()
        cursor = conn.execute(
            'UPDATE share_log SET status=?, claimer=?, claimed_at=? WHERE code=? AND status=?',
            (SHARE_CLAIMED, _text(claimer, MAX_ACTOR), _ts(ts), text, SHARE_OPEN),
        )
        conn.commit()
        return bool(cursor.rowcount)
    except Exception as error:
        runtime.log.warning(f'标记礼物码已领取失败（不影响领取）：{text[:12]}… / {error}')
        return False


def get_share(code) -> dict | None:
    """按礼物码取一条分享登记（没有返回 ``None``）。"""
    text = str(code or '').strip()
    if not text:
        return None
    try:
        row = _conn_get().execute(
            'SELECT code, ts, sharer, card, claimer, claimed_at, status, revoked_at, note'
            ' FROM share_log WHERE code=?', (text,),
        ).fetchone()
    except Exception as error:
        runtime.log.warning(f'读取分享登记失败：{error}')
        return None
    return _row_share(row)


def revoke_share(code, ts=None) -> bool:
    """把一条分享标成"已撤销"（条件更新：只有未撤销的记录会被改）。

    返回 ``True`` 表示**这次**真的由调用方完成了状态翻转（可以继续搬卡），
    ``False`` 表示已经被撤销 / 记录不存在 —— 调用方必须按"重复撤销"处理，
    不要再动卡、也不要再动钱。
    """
    text = str(code or '').strip()
    if not text:
        return False
    try:
        conn = _conn_get()
        cursor = conn.execute(
            'UPDATE share_log SET status=?, revoked_at=? WHERE code=? AND status<>?',
            (SHARE_REVOKED, _ts(ts), text, SHARE_REVOKED),
        )
        conn.commit()
        return bool(cursor.rowcount)
    except Exception as error:
        runtime.log.warning(f'标记分享已撤销失败：{error}')
        return False


def restore_share_status(code, status: str) -> bool:
    """把状态改回去（撤销中途失败时回滚用，避免"记录已撤销但卡没退"）。"""
    text = str(code or '').strip()
    state = str(status or SHARE_OPEN)
    if not text or state not in (SHARE_OPEN, SHARE_CLAIMED):
        return False
    try:
        conn = _conn_get()
        conn.execute('UPDATE share_log SET status=?, revoked_at=0 WHERE code=?',
                     (state, text))
        conn.commit()
        return True
    except Exception as error:
        runtime.log.warning(f'回滚分享状态失败：{error}')
        return False


def _share_where(status=None) -> tuple[str, list]:
    if not status:
        return '', []
    return ' WHERE status=?', [str(status)]


def share_count(status=None) -> int:
    """分享记录条数（可按状态过滤）。"""
    try:
        where, values = _share_where(status)
        row = _conn_get().execute('SELECT COUNT(*) FROM share_log' + where, values).fetchone()
        return int(row[0] or 0) if row else 0
    except Exception as error:
        runtime.log.warning(f'统计分享记录失败：{error}')
        return 0


def list_shares(page: int = 0, size: int = 20, status=None) -> dict:
    """分享记录分页（新的在前）。返回 ``{'items','total','page','pages','size'}``。"""
    size = max(1, min(200, int(size or 20)))
    total = share_count(status)
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    try:
        where, values = _share_where(status)
        rows = _conn_get().execute(
            'SELECT code, ts, sharer, card, claimer, claimed_at, status, revoked_at, note'
            ' FROM share_log' + where + ' ORDER BY ts DESC, code ASC LIMIT ? OFFSET ?',
            (*values, size, page * size),
        ).fetchall()
    except Exception as error:
        runtime.log.warning(f'读取分享记录失败：{error}')
        rows = []
    return {'items': [item for item in (_row_share(row) for row in rows) if item],
            'total': total, 'page': page, 'pages': pages, 'size': size,
            'status': status}


# ---------------------------------------------------------------------------
# 玩家档案（**只读**：从 saves 表捞行，加工在 handlers/web.py 里做）
# ---------------------------------------------------------------------------


def _decode_save(raw) -> dict | None:
    """库里的 JSON 文本 → dict（坏档返回 ``None``，不影响整页渲染）。"""
    try:
        data = json.loads(raw or '{}')
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def players(q: str = '', page: int = 0, size: int = 20) -> dict:
    """玩家列表分页 + 搜索（``q`` 按用户 ID 子串匹配）。

    返回 ``{'items','total','page','pages','size','q'}``，每项::

        {'user_id','uid_masked','cards','level','updated_at','time'}

    金币余额要调框架经济模块（异步），由 ``handlers/web.py`` 补，这里不碰。
    """
    size = max(1, min(200, int(size or 20)))
    keyword = str(q or '').strip()
    clause, values = '', []
    if keyword:
        clause = ' WHERE user_id LIKE ?'
        values.append(f'%{keyword}%')
    conn = _conn_get()
    try:
        row = conn.execute('SELECT COUNT(*) FROM saves' + clause, values).fetchone()
        total = int(row[0] or 0) if row else 0
    except sqlite3.Error:
        # 存档表还没建（一次都没存过档）——不是错误，就是 0 个人
        return {'items': [], 'total': 0, 'page': 0, 'pages': 1, 'size': size, 'q': keyword}
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    try:
        rows = conn.execute(
            'SELECT user_id, data, updated_at FROM saves' + clause
            + ' ORDER BY updated_at DESC, user_id ASC LIMIT ? OFFSET ?',
            (*values, size, page * size),
        ).fetchall()
    except sqlite3.Error as error:
        runtime.log.warning(f'读取玩家列表失败：{error}')
        rows = []
    items = []
    for user_id, raw, updated_at in rows:
        save = _decode_save(raw)
        items.append({
            'user_id': str(user_id or ''),
            'uid_masked': mask_uid(user_id),
            'cards': card_count(save),
            'level': level_of(save),
            'updated_at': int(updated_at or 0),
            'time': _ms_text(updated_at),
        })
    return {'items': items, 'total': total, 'page': page, 'pages': pages,
            'size': size, 'q': keyword}


def player(user_id) -> dict | None:
    """单个玩家的原始存档行 ``{'user_id','save','updated_at','time'}``。"""
    text = str(user_id or '').strip()
    if not text:
        return None
    try:
        row = _conn_get().execute(
            'SELECT user_id, data, updated_at FROM saves WHERE user_id=?', (text,)
        ).fetchone()
    except sqlite3.Error as error:
        runtime.log.warning(f'读取玩家档案失败：{error}')
        return None
    if row is None:
        return None
    save = _decode_save(row[1]) or {}
    return {'user_id': str(row[0] or ''), 'save': save,
            'updated_at': int(row[2] or 0), 'time': _ms_text(row[2])}


def card_count(save) -> int:
    """卡片数（正式 schema 用 ``keys``，骨架存档用 ``cards``）。"""
    if not isinstance(save, dict):
        return 0
    keys = save.get('keys')
    if isinstance(keys, list):
        return len({key for key in keys if isinstance(key, str)})
    cards = save.get('cards')
    return len(cards) if isinstance(cards, dict) else 0


def level_of(save) -> int:
    """等级（``save['level']['lv']``，缺失按 1 级）。"""
    if not isinstance(save, dict):
        return 1
    level = save.get('level')
    if isinstance(level, dict):
        try:
            return max(1, int(level.get('lv') or 1))
        except (TypeError, ValueError):
            return 1
    return 1


def _ms_text(ms) -> str:
    """毫秒时间戳 → 本地时间文本（存档的 ``updated_at`` 是毫秒）。"""
    try:
        return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(int(ms or 0) / 1000))
    except Exception:               # pragma: no cover
        return ''


# ---------------------------------------------------------------------------
# 拍卖行（只读列表 + 撤销用的"状态翻转"）
#
# 读的是 game.auction 建的 ``auctions`` 表，用本模块自己的连接（WAL 下并发读安全），
# 因此**不需要**碰 game.auction 的私有实现；撤销时也只改 ``status`` 一个字段
# （``open`` → ``revoked``），出价/结算规则一个字都不动。
# ---------------------------------------------------------------------------


_AUCTION_COLUMNS = ('id, seller, uid, pack, start_price, top_bid, top_bidder,'
                    ' ends_at, status, created_at')


def _row_auction(row) -> dict | None:
    """``auctions`` 一行 → dict（缺列/坏值都按 0 处理）。"""
    if row is None:
        return None
    keys = ('id', 'seller', 'uid', 'pack', 'start_price', 'top_bid', 'top_bidder',
            'ends_at', 'status', 'created_at')
    data = dict(zip(keys, row))
    try:
        data['id'] = int(data['id'] or 0)
        data['start_price'] = int(data['start_price'] or 0)
        data['top_bid'] = int(data['top_bid']) if data.get('top_bid') is not None else 0
        data['ends_at'] = int(data['ends_at'] or 0)
        data['created_at'] = int(data['created_at'] or 0)
    except (TypeError, ValueError):
        return None
    data['seller'] = str(data.get('seller') or '')
    data['uid'] = str(data.get('uid') or 'unknown')
    data['uid_masked'] = mask_uid(data['uid'])
    data['pack'] = str(data.get('pack') or '')
    data['top_bidder'] = str(data.get('top_bidder') or '')
    data['top_bidder_masked'] = mask_uid(data['top_bidder']) if data['top_bidder'] else ''
    data['status'] = str(data.get('status') or 'open')
    data['time'] = _time_text(data['created_at'])
    data['ends_time'] = _time_text(data['ends_at'])
    return data


def auctions(status=None, page: int = 0, size: int = 20) -> dict:
    """拍卖列表分页（``status`` 为 ``None`` 时全部，新的在前）。"""
    size = max(1, min(200, int(size or 20)))
    clause, values = '', []
    if status:
        clause = ' WHERE status=?'
        values.append(str(status))
    conn = _conn_get()
    try:
        row = conn.execute('SELECT COUNT(*) FROM auctions' + clause, values).fetchone()
        total = int(row[0] or 0) if row else 0
    except sqlite3.Error:
        # 拍卖表还没建（一次都没用过拍卖行）
        return {'items': [], 'total': 0, 'page': 0, 'pages': 1, 'size': size,
                'status': status}
    pages = max(1, (total + size - 1) // size)
    page = max(0, min(pages - 1, int(page or 0)))
    try:
        rows = conn.execute(
            f'SELECT {_AUCTION_COLUMNS} FROM auctions' + clause
            + ' ORDER BY id DESC LIMIT ? OFFSET ?',
            (*values, size, page * size),
        ).fetchall()
    except sqlite3.Error as error:
        runtime.log.warning(f'读取拍卖列表失败：{error}')
        rows = []
    return {'items': [item for item in (_row_auction(row) for row in rows) if item],
            'total': total, 'page': page, 'pages': pages, 'size': size, 'status': status}


def auction_row(auction_id) -> dict | None:
    """按 id 取一条拍卖（不存在返回 ``None``）。"""
    try:
        key = int(auction_id)
    except (TypeError, ValueError):
        return None
    try:
        row = _conn_get().execute(
            f'SELECT {_AUCTION_COLUMNS} FROM auctions WHERE id=?', (key,)
        ).fetchone()
    except sqlite3.Error as error:
        runtime.log.warning(f'读取拍卖记录失败：{error}')
        return None
    return _row_auction(row)


def mark_auction_revoked(auction_id, now=None) -> bool:
    """把一条**未到期且仍在竞价**的拍卖标成 ``revoked``（撤销的幂等闸门）。

    条件更新（``status='open' AND ends_at>?``）：只有**抢到这次翻转**的调用方返回
    ``True``，并发/重复撤销一律 ``False`` —— 调用方据此保证"只退一次钱、只退一次卡"。
    已经到期（等后台结算）的拍卖不动：交给结算任务处理，避免和它抢同一场。
    """
    try:
        key = int(auction_id)
    except (TypeError, ValueError):
        return False
    try:
        conn = _conn_get()
        cursor = conn.execute(
            "UPDATE auctions SET status='revoked' WHERE id=? AND status='open' AND ends_at>?",
            (key, _ts(now)),
        )
        conn.commit()
        return bool(cursor.rowcount)
    except sqlite3.Error as error:
        runtime.log.warning(f'标记拍卖已撤回失败：{error}')
        return False


def unmark_auction_revoked(auction_id) -> bool:
    """把 ``revoked`` 改回 ``open``（退款失败时的回滚，避免"状态撤了但钱没退"）。"""
    try:
        key = int(auction_id)
    except (TypeError, ValueError):
        return False
    try:
        conn = _conn_get()
        conn.execute("UPDATE auctions SET status='open' WHERE id=? AND status='revoked'", (key,))
        conn.commit()
        return True
    except sqlite3.Error as error:
        runtime.log.warning(f'回滚拍卖状态失败：{error}')
        return False


def mask_uid(user_id) -> str:
    """用户 ID 掩码（后台列表只显示这个，够认人又不把完整 ID 铺满屏幕）。"""
    text = str(user_id or '').strip()
    if not text:
        return '未知玩家'
    if len(text) <= 4:
        return text[0] + '*' * (len(text) - 1)
    if len(text) <= 10:
        return f'{text[:2]}****{text[-2:]}'
    return f'{text[:4]}****{text[-4:]}'
