"""拍卖行：玩家之间用金币买卖自己收藏的卡。

规则（与 ``docs/PLAN_ECONOMY.md`` 一致）
--------------------------------------
* **上架**：``/拍卖 <编号> <起拍价>`` → 卡**立即从收藏里摘掉**（锁进拍卖行），
  同时在存档里记一笔 ``save['auctionLocked'][uid] = auction_id``；
* **时长**：默认 86400 秒（``config.auction.hours``，1~168 小时可改）；
* **出价**：必须 ≥ 起拍价，且 ≥ 当前最高价 + ``config.auction.min_step``（默认 1）；
  **出价即冻结金币**（``economy.deduct``，理由 ``auction_bid``），余额不足直接拒绝；
  被后来者超价时，前一位的冻结金币**当场退回**（``auction_refund``）；
* **结算**：后台任务每 60 秒扫一次到期拍卖 —— 价高者得（卡进买家收藏、
  金币（扣掉 ``config.auction.fee_rate`` 的成交税后）进卖家口袋）；没人出价则
  卡退回卖家；
* **禁令**：不能给自己的拍卖出价；不能出低于当前价的价。

依赖经济模块
------------
金币只能走框架 ``modules/economy``（:mod:`game.economy`）。**没有经济模块时拍卖
整体不可用**：:func:`create` / :func:`bid` 直接返回 ``reason='no_economy'``，
不会锁卡、不会冻结金币；:func:`settle` 遇到"有出价、需要转移金币"的场次时
**不动卡也不动钱**，把该场次标成 ``error`` 保留下来，等管理员处理
（``error`` 的场次**不会自动重试**，避免重复付款；要补结由人工改库或后续版本处理）。
没有任何出价的流拍场次不涉及金币，照常把卡退回卖家。

落库
----
表 ``auctions`` 建在与存档同一个 ``data/saves.db`` 里（本模块自己持有一条
sqlite 连接，不碰 ``game.store`` 的连接），字段与需求一致::

    auctions(id INTEGER PK, seller TEXT, uid TEXT, pack, start_price INTEGER,
             top_bid INTEGER, top_bidder TEXT, ends_at INTEGER, status TEXT,
             created_at INTEGER)

``seller`` 是上架者昵称（展示用），``uid`` 是真正的用户 ID（钱与卡都按它算），
``pack`` 存的是卡键 ``'id:age'``。

关于 ``save['auctionLocked']``：正式存档的 ``normalize`` 只保留原版字段，所以这个
mirror 可能在下一次读写存档时被丢掉 —— **锁的唯一真相是这张表**，
:func:`locked_of` 会把存档里的 mirror 和表里的记录合并起来。
"""

from __future__ import annotations

import asyncio
import math
import sqlite3
import threading
import time

from .. import runtime
from . import economy, store

STATUS_OPEN = 'open'          # 竞价中
STATUS_SOLD = 'sold'          # 成交
STATUS_UNSOLD = 'unsold'      # 流拍（卡退回卖家）
STATUS_ERROR = 'error'        # 结算异常（已记日志，保留待人工处理，不会自动重试）

#: 拍卖时长默认值/范围（小时）
DEFAULT_HOURS = 24
MIN_HOURS = 1
MAX_HOURS = 168
#: 起拍价/出价上限（防止手滑打出天文数字）
MAX_AMOUNT = 100_000_000

_TABLE = (
    'CREATE TABLE IF NOT EXISTS auctions ('
    ' id INTEGER PRIMARY KEY AUTOINCREMENT,'
    " seller TEXT NOT NULL DEFAULT '',"
    " uid TEXT NOT NULL DEFAULT '',"
    " pack TEXT NOT NULL DEFAULT '',"
    ' start_price INTEGER NOT NULL DEFAULT 0,'
    ' top_bid INTEGER,'
    ' top_bidder TEXT,'
    ' ends_at INTEGER NOT NULL DEFAULT 0,'
    " status TEXT NOT NULL DEFAULT 'open',"
    ' created_at INTEGER NOT NULL DEFAULT 0)',
    'CREATE INDEX IF NOT EXISTS idx_auctions_status ON auctions(status, ends_at)',
    'CREATE INDEX IF NOT EXISTS idx_auctions_uid ON auctions(uid)',
)

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None
_conn_path: str | None = None


# ---------------------------------------------------------------------------
# 基础设施
# ---------------------------------------------------------------------------


def _conn_get() -> sqlite3.Connection:
    """拍卖行自己的 sqlite 连接（数据目录换了会自动重连并补建表）。"""
    global _conn, _conn_path
    with _lock:
        path = runtime.data_path('saves.db')
        if _conn is not None and _conn_path == path:
            return _conn
        close()
        conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA synchronous=NORMAL')
        for statement in _TABLE:
            conn.execute(statement)
        conn.commit()
        _conn, _conn_path = conn, path
        return conn


def close() -> None:
    """关闭拍卖行连接（插件卸载 / 测试收尾）。"""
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


def _uid(user_id) -> str:
    text = str(user_id or '').strip()
    return text or 'unknown'


def _now(now=None) -> int:
    """时间入参：显式（秒级时间戳，测试用固定值）优先，``None`` 取当前时间。"""
    return int(now) if now is not None else int(time.time())


def _as_int(value, default=None):
    """尽量转成整数；转不了返回 ``default``。"""
    if isinstance(value, bool) or value is None:
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _amount(value):
    """金额 → 正整数；非法返回 ``None``。"""
    number = _as_int(value)
    if number is None:
        return None
    if not 1 <= number <= MAX_AMOUNT:
        return None
    return number


def config_hours() -> float:
    """默认拍卖时长（小时，配置 ``auction.hours``，夹到 1~168）。"""
    value = runtime.config_get('auction.hours', DEFAULT_HOURS)
    try:
        hours = float(value)
    except (TypeError, ValueError):
        hours = float(DEFAULT_HOURS)
    if not math.isfinite(hours):
        hours = float(DEFAULT_HOURS)
    return max(float(MIN_HOURS), min(float(MAX_HOURS), hours))


def min_step() -> int:
    """每次加价的最小幅度（``config.auction.min_step``，至少 1）。"""
    value = _as_int(runtime.config_get('auction.min_step', 1), 1) or 1
    return max(1, int(value))


def fee_rate() -> float:
    """成交税比例（``config.auction.fee_rate``，0~1）。"""
    value = runtime.config_get('auction.fee_rate', 0.0)
    try:
        rate = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(rate):
        return 0.0
    return max(0.0, min(1.0, rate))


def fee_of(amount, rate=None) -> int:
    """成交税金额（四舍五入到整数金币）。"""
    price = _as_int(amount, 0) or 0
    if price <= 0:
        return 0
    ratio = fee_rate() if rate is None else max(0.0, min(1.0, float(rate)))
    return max(0, min(price, int(round(price * ratio))))


def available() -> bool:
    """拍卖行能不能用（取决于框架有没有 ``modules/economy``）。"""
    return economy.available()


def _no_economy(**extra) -> dict:
    """统一"经济模块没加载"的返回值（调用方一律不改存档、不动卡）。"""
    for key in ('ok', 'reason', 'detail'):
        extra.pop(key, None)
    result = {'ok': False, 'reason': 'no_economy', 'detail': None}
    result.update(extra)
    return result


def _row_dict(row) -> dict | None:
    if row is None:
        return None
    keys = ('id', 'seller', 'uid', 'pack', 'start_price', 'top_bid', 'top_bidder',
            'ends_at', 'status', 'created_at')
    data = dict(zip(keys, row))
    data['id'] = int(data['id'] or 0)
    data['start_price'] = int(data['start_price'] or 0)
    data['top_bid'] = int(data['top_bid']) if data['top_bid'] is not None else 0
    data['ends_at'] = int(data['ends_at'] or 0)
    data['created_at'] = int(data['created_at'] or 0)
    data['top_bidder'] = str(data['top_bidder'] or '')
    data['uid'] = _uid(data['uid'])
    data['pack'] = str(data['pack'] or '')
    data['seller'] = str(data['seller'] or data['uid'])
    return data


_SELECT = ('SELECT id, seller, uid, pack, start_price, top_bid, top_bidder,'
           ' ends_at, status, created_at FROM auctions')


def get(auction_id) -> dict | None:
    """按 id 取一条拍卖（不存在返回 ``None``）。"""
    try:
        key = int(auction_id)
    except (TypeError, ValueError):
        return None
    row = _conn_get().execute(f'{_SELECT} WHERE id=?', (key,)).fetchone()
    return _row_dict(row)


# ---------------------------------------------------------------------------
# 卡键解析与"锁"
# ---------------------------------------------------------------------------


def resolve_key(save: dict, value) -> str | None:
    """把 ``<编号>`` / ``id:age`` / ``(id, age)`` 解析成卡键 ``'id:age'``。"""
    if not value:
        return None
    if isinstance(value, dict):
        person_id, age = value.get('id'), value.get('age')
        if person_id is not None and age is not None:
            try:
                return f'{int(person_id)}:{int(age)}'
            except (TypeError, ValueError):
                return None
        return None
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        try:
            return f'{int(value[0])}:{int(value[1])}'
        except (TypeError, ValueError):
            return None
    text = str(value).strip().upper().replace('NO.', '').replace('NO', '').replace('#', '').strip()
    if not text:
        return None
    for separator in (':', '-', '_'):
        if separator in text:
            head, _, tail = text.partition(separator)
            head, tail = head.strip(), tail.strip()
            if head.isdigit() and tail.isdigit():
                return f'{int(head)}:{int(tail)}'
            return None
    if text.isdigit():  # 只给人物编号：从收藏里挑他月龄最大的那张
        person_id = int(text)
        best = None
        for key in (save.get('keys') or []):
            parts = str(key).split(':')
            if len(parts) != 2 or parts[0] != str(person_id):
                continue
            try:
                age = int(parts[1])
            except ValueError:
                continue
            if best is None or age > best[1]:
                best = (str(key), age)
        return best[0] if best else None
    return None


def locked_of(save: dict, user_id=None) -> dict:
    """处于"拍卖中"的卡：``{卡键: auction_id}``。

    存档里的 ``save['auctionLocked']`` 只是 mirror（可能被存档 normalize 丢掉），
    所以这里以 ``auctions`` 表里 ``status='open'`` 的记录为准合并。
    """
    locks: dict = {}
    if isinstance(save, dict) and isinstance(save.get('auctionLocked'), dict):
        for key, value in save['auctionLocked'].items():
            locks[str(key)] = value
    uid = _uid(user_id) if user_id is not None else None
    if uid is None:
        return locks
    try:
        rows = _conn_get().execute(
            'SELECT pack, id FROM auctions WHERE uid=? AND status=?', (uid, STATUS_OPEN)
        ).fetchall()
    except Exception:  # pragma: no cover - 数据库坏了也不该把指令打挂
        runtime.log.exception('读取拍卖锁定状态失败')
        return locks
    for pack, auction_id in rows:
        locks[str(pack)] = int(auction_id)
    return locks


def _set_mirror(save: dict, uid: str, auction_id) -> None:
    """写 ``save['auctionLocked'][uid]``（存档里的 mirror，见模块开头说明）。"""
    if not isinstance(save, dict):
        return
    table = save.get('auctionLocked')
    if not isinstance(table, dict):
        table = save['auctionLocked'] = {}
    if auction_id is None:
        table.pop(uid, None)
        return
    table[uid] = int(auction_id)


def _drop_mirror(save: dict, uid: str, auction_id) -> None:
    """结算后清掉 mirror（只清与这次拍卖对得上的那条）。"""
    if not isinstance(save, dict):
        return
    table = save.get('auctionLocked')
    if not isinstance(table, dict):
        return
    try:
        same = int(table.get(uid) or 0) == int(auction_id)
    except (TypeError, ValueError):
        same = False
    if same:
        table.pop(uid, None)


# ---------------------------------------------------------------------------
# 上架
# ---------------------------------------------------------------------------


def create(save: dict, seller, uid, pack, start_price, hours=None, *, now=None) -> dict:
    """上架一张收藏里的卡（同步实现；对外的 :func:`create_async` 更常用）。

    参数
    ----
    save        卖家存档（原地修改：卡从 ``keys`` 摘掉、写 ``auctionLocked``）
    seller      上架者昵称（展示用，可以是空串）
    uid         上架者用户 ID
    pack        要卖的卡：``'17252811549:329'`` / ``'0017252811549-0329'`` / ``'17252811549'``
    start_price 起拍价（≥1 金币）
    hours       拍卖时长（小时，缺省读 ``config.auction.hours``，夹到 1~168）

    返回 ``{'ok','reason','id','card','start_price','ends_at','hours'}``；
    ``reason`` 可能是 ``'no_economy'``（没有经济模块，不动存档）/ ``'invalid'``
    （编号不对）/ ``'not-owned'``（卡不在收藏里）/ ``'locked'``（这张卡已在拍卖中）
    / ``'price'``（起拍价不合法）。
    """
    if not available():
        return _no_economy(id=None, card=None, start_price=0, ends_at=0, hours=0)
    stamp = _now(now)
    owner = _uid(uid)
    result = {'ok': False, 'reason': None, 'id': None, 'card': None,
              'start_price': 0, 'ends_at': 0, 'hours': 0}
    if not isinstance(save, dict):
        result['reason'] = 'invalid'
        return result
    key = resolve_key(save, pack)
    result['card'] = key
    if key is None:
        result['reason'] = 'invalid'
        return result
    keys = save.get('keys')
    if not isinstance(keys, list):
        keys = save['keys'] = []
    if key not in keys:
        result['reason'] = 'not-owned'
        return result
    price = _amount(start_price)
    if price is None:
        result['reason'] = 'price'
        return result
    locks = locked_of(save, owner)
    if key in locks:
        result['reason'] = 'locked'
        try:
            result['id'] = int(locks[key])
        except (TypeError, ValueError):
            result['id'] = None
        return result
    try:
        duration = float(hours) if hours is not None else config_hours()
    except (TypeError, ValueError):
        duration = config_hours()
    if not math.isfinite(duration):
        duration = config_hours()
    duration = max(float(MIN_HOURS), min(float(MAX_HOURS), duration))
    ends_at = stamp + int(duration * 3600)
    conn = _conn_get()
    # 先落库拿到 id：写库失败就不动存档（卡还在收藏里）
    cursor = conn.execute(
        'INSERT INTO auctions(seller, uid, pack, start_price, top_bid, top_bidder,'
        ' ends_at, status, created_at) VALUES(?, ?, ?, ?, NULL, NULL, ?, ?, ?)',
        (str(seller or '')[:64], owner, key, price, ends_at, STATUS_OPEN, stamp),
    )
    conn.commit()
    auction_id = int(cursor.lastrowid)
    # 卡立即锁进拍卖行（收藏里摘掉，收藏夹里的同一条也摘掉，避免留下悬空键）
    try:
        keys.remove(key)
    except ValueError:  # pragma: no cover - 上面刚校验过
        pass
    favorites = save.get('favorites')
    if isinstance(favorites, list) and key in favorites:
        try:
            favorites.remove(key)
        except ValueError:  # pragma: no cover
            pass
    _set_mirror(save, owner, auction_id)
    result.update({'ok': True, 'id': auction_id, 'start_price': price,
                   'ends_at': ends_at, 'hours': duration})
    return result


async def create_async(save: dict, seller, uid, card, start_price, hours=None, *,
                       now=None) -> dict:
    """异步版 :func:`create`：sqlite 写在别的线程里，不占事件循环。"""
    return await asyncio.to_thread(create, save, seller, uid, card, start_price,
                                   hours, now=now)


# ---------------------------------------------------------------------------
# 出价
# ---------------------------------------------------------------------------


async def bid(save_of_bidder: dict | None, bidder, auction_id, amount, *, now=None,
              appid: str = '') -> dict:
    """给拍卖出价：冻结金币 → 退回上一位的冻结 → 更新最高价。

    返回 ``{'ok','reason','id','amount','balance','min_bid','previous_bidder'}``；
    ``reason`` 可能是 ``'no_economy'``（没有经济模块，不动钱）/ ``'not-found'`` /
    ``'closed'`` / ``'expired'`` / ``'self'``（不能拍自己的卡）/ ``'invalid'``
    （金额不合法）/ ``'low'``（低于最低出价，带 ``min_bid``）/ ``'insufficient'``
    （金币不够，带 ``balance`` / ``need``）。
    """
    stamp = _now(now)
    user = _uid(bidder)
    result = {'ok': False, 'reason': None, 'id': None, 'amount': 0, 'balance': None,
              'min_bid': 0, 'previous_bidder': ''}
    if not available():
        return _no_economy(**result)
    row = await asyncio.to_thread(get, auction_id)
    if row is None:
        result['reason'] = 'not-found'
        return result
    auction_id = int(row['id'])
    result['id'] = auction_id
    if row['status'] != STATUS_OPEN:
        result.update({'reason': 'closed', 'status': row['status']})
        return result
    if int(row['ends_at']) <= stamp:
        result.update({'reason': 'expired', 'ends_at': row['ends_at']})
        return result
    if row['uid'] == user:
        result['reason'] = 'self'
        return result
    value = _amount(amount)
    if value is None:
        result['reason'] = 'invalid'
        return result
    step = min_step()
    floor = int(row['top_bid']) + step if row['top_bid'] else int(row['start_price'])
    result['min_bid'] = floor
    if value < floor:
        result['reason'] = 'low'
        return result
    # 冻结前先看一眼余额（get_balance）——不够就当场拒绝，别去扣一次钱
    try:
        balance = await economy.get_balance(appid, user)
    except economy.EconomyUnavailable:
        return _no_economy(**result)
    except Exception:  # 查不到余额不影响出价：下面 deduct 才是权威判定
        balance = None
    if balance is not None and balance < value:
        result.update({'reason': 'insufficient', 'balance': balance,
                       'need': value, 'amount': value})
        return result
    try:
        paid = await economy.deduct(appid, user, value, 'auction_bid',
                                    detail=f'auction#{auction_id} {row["pack"]}')
    except economy.EconomyUnavailable:
        return _no_economy(**result)
    except economy.InsufficientCoins as error:
        result.update({'reason': 'insufficient', 'balance': error.balance,
                       'need': error.need, 'amount': value})
        return result
    previous_bidder = row['top_bidder']
    previous_amount = int(row['top_bid'] or 0)
    # 上一位的冻结金币退回（被超价了，钱不能一直扣着）；同一个人加价也要退，
    # 否则他会被重复冻结（先扣 100 再扣 130 = 实付 230）
    refunded = None
    if previous_bidder and previous_amount > 0:
        try:
            refunded = await economy.add(appid, previous_bidder, previous_amount,
                                         'auction_refund', detail=f'auction#{auction_id}')
        except Exception:  # pragma: no cover - 退款失败只能记日志，不能让出价回滚丢钱
            runtime.log.exception('退回上一位出价者的冻结金币失败')
    await asyncio.to_thread(_write_top, auction_id, value, user)
    result.update({'ok': True, 'reason': None, 'amount': value,
                   'balance': paid.get('balance'), 'previous_bidder': previous_bidder,
                   'refunded': bool(refunded), 'min_next': value + step})
    return result


def _write_top(auction_id, value: int, user: str) -> None:
    """把最高价/最高价者写回表里（只在仍然是 open 的时候写）。"""
    conn = _conn_get()
    conn.execute(
        'UPDATE auctions SET top_bid=?, top_bidder=? WHERE id=? AND status=?',
        (value, user, int(auction_id), STATUS_OPEN),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# 结算
# ---------------------------------------------------------------------------


def _give_card(uid: str, key: str, *, auction_id=None) -> bool:
    """把卡放进某个人的收藏（已经在里面就不重复加）。返回是否真的加了。"""
    with store.with_lock(uid):
        save = store.get_save(uid)
        keys = save.get('keys')
        if not isinstance(keys, list):
            keys = save['keys'] = []
        added = False
        if key and key not in keys:
            keys.append(key)
            added = True
        if auction_id is not None:
            _drop_mirror(save, uid, auction_id)
        store.put_save(uid, save)
    return added


def _release_lock(uid: str, auction_id) -> None:
    """卖家那边的 mirror 清掉（卡已经离开拍卖行）。"""
    with store.with_lock(uid):
        save = store.get_save(uid)
        if isinstance(save.get('auctionLocked'), dict):
            _drop_mirror(save, uid, auction_id)
            store.put_save(uid, save)


def _due(now: int, limit: int = 100) -> list[dict]:
    rows = _conn_get().execute(
        f'{_SELECT} WHERE status=? AND ends_at<=? ORDER BY ends_at ASC LIMIT ?',
        (STATUS_OPEN, int(now), int(limit)),
    ).fetchall()
    return [item for item in (_row_dict(row) for row in rows) if item]


def _mark(auction_id, status: str) -> None:
    conn = _conn_get()
    conn.execute('UPDATE auctions SET status=? WHERE id=?', (status, int(auction_id)))
    conn.commit()


async def settle(now=None, *, appid: str = '', limit: int = 100) -> dict:
    """结算所有到期的拍卖（后台任务每 60 秒调一次）。

    成交：卡进买家收藏、卖家拿到 ``top_bid - 成交税`` 金币（买家的钱在出价时
    就已经扣掉了）；流拍（没人出价）：卡退回卖家收藏，不涉及金币。

    **经济模块不可用时**：需要转移金币的场次（已有最高价）**一律不动卡也不动钱**，
    只把状态标成 ``error`` 并保留 —— ``error`` 的场次不会自动重试（避免重复付款），
    需要人工处理；没有出价的流拍场次照常把卡退回卖家（不涉及金币）。

    ``now`` 用固定的秒级时间戳可以在测试里精确控制到期时刻。
    """
    stamp = _now(now)
    sold: list[dict] = []
    unsold: list[dict] = []
    failures: list[dict] = []
    fee_total = 0
    due = await asyncio.to_thread(_due, stamp, limit)
    for row in due:
        auction_id = int(row['id'])
        card = row['pack']
        seller = row['uid']
        if row['top_bid'] and row['top_bidder']:
            if not available():
                await asyncio.to_thread(_mark, auction_id, STATUS_ERROR)
                failures.append({'id': auction_id, 'card': card,
                                 'reason': 'no_economy'})
                continue
            try:
                winner = _uid(row['top_bidder'])
                fee = fee_of(row['top_bid'])
                payout = max(0, int(row['top_bid']) - fee)
                # 先给卖家打钱，失败就整场放弃（不搬卡，状态标 error 等人工处理）
                await economy.add(appid, seller, payout, 'auction_sold',
                                  detail=f'auction#{auction_id} {card}')
                await asyncio.to_thread(_give_card, winner, card, auction_id=auction_id)
                await asyncio.to_thread(_release_lock, seller, auction_id)
                await asyncio.to_thread(_mark, auction_id, STATUS_SOLD)
                fee_total += fee
                sold.append({'id': auction_id, 'card': card, 'seller': seller,
                             'buyer': winner, 'amount': int(row['top_bid']),
                             'fee': fee, 'payout': payout})
            except Exception as error:  # 单条失败不能拖累其它拍卖
                runtime.log.exception(f'拍卖 #{auction_id} 结算失败')
                failures.append({'id': auction_id, 'card': card, 'error': str(error)})
                try:
                    await asyncio.to_thread(_mark, auction_id, STATUS_ERROR)
                except Exception:  # pragma: no cover
                    runtime.log.exception(f'拍卖 #{auction_id} 标记失败状态时出错')
        else:
            try:
                await asyncio.to_thread(_give_card, seller, card, auction_id=auction_id)
                await asyncio.to_thread(_mark, auction_id, STATUS_UNSOLD)
                unsold.append({'id': auction_id, 'card': card, 'seller': seller,
                               'start_price': int(row['start_price'])})
            except Exception as error:  # pragma: no cover
                runtime.log.exception(f'拍卖 #{auction_id} 流拍退回失败')
                failures.append({'id': auction_id, 'card': card, 'error': str(error)})
                try:
                    await asyncio.to_thread(_mark, auction_id, STATUS_ERROR)
                except Exception:  # pragma: no cover
                    pass
    return {'ok': True, 'now': stamp, 'settled': len(sold) + len(unsold),
            'sold': sold, 'unsold': unsold, 'failures': failures,
            'fee_total': fee_total, 'fee_rate': fee_rate(),
            'economy': available()}


# ---------------------------------------------------------------------------
# 查询
# ---------------------------------------------------------------------------


def _decorate(row: dict, now: int | None = None) -> dict:
    stamp = _now(now)
    item = dict(row)
    item['remaining'] = max(0, int(row['ends_at']) - stamp)
    item['bid_count'] = 1 if row['top_bid'] else 0
    item['next_bid'] = (int(row['top_bid']) + min_step()) if row['top_bid'] else int(row['start_price'])
    return item


def list_open(now=None, limit: int = 20) -> list[dict]:
    """还在竞价中的拍卖（按结束时间从近到远）。"""
    stamp = _now(now)
    rows = _conn_get().execute(
        f'{_SELECT} WHERE status=? AND ends_at>? ORDER BY ends_at ASC LIMIT ?',
        (STATUS_OPEN, stamp, max(1, int(limit or 20))),
    ).fetchall()
    return [_decorate(item, stamp) for item in (_row_dict(row) for row in rows) if item]


def open_of_card(card) -> dict | None:
    """某张卡当前是否正在拍卖（``id:age`` 或 ``0017252811549-0329`` 都行）。"""
    key = resolve_key({}, card) or str(card or '').strip()
    if not key:
        return None
    row = _conn_get().execute(
        f'{_SELECT} WHERE pack=? AND status=? ORDER BY id DESC LIMIT 1', (key, STATUS_OPEN)
    ).fetchone()
    return _row_dict(row)


def mine(seller, limit: int = 20, *, now=None) -> list[dict]:
    """某个用户挂过的拍卖（新的在前；结算完的也在，便于回看结果）。"""
    stamp = _now(now)
    rows = _conn_get().execute(
        f'{_SELECT} WHERE uid=? ORDER BY id DESC LIMIT ?',
        (_uid(seller), max(1, int(limit or 20))),
    ).fetchall()
    return [_decorate(item, stamp) for item in (_row_dict(row) for row in rows) if item]


def stats() -> dict:
    """拍卖行概况（``/设置``、Web 面板展示用）。"""
    conn = _conn_get()
    counts = {}
    for status, count in conn.execute(
            'SELECT status, COUNT(*) FROM auctions GROUP BY status').fetchall():
        counts[str(status)] = int(count)
    return {'open': counts.get(STATUS_OPEN, 0), 'sold': counts.get(STATUS_SOLD, 0),
            'unsold': counts.get(STATUS_UNSOLD, 0), 'error': counts.get(STATUS_ERROR, 0),
            'total': sum(counts.values()), 'fee_rate': fee_rate(),
            'min_step': min_step(), 'hours': config_hours(), 'economy': available()}
