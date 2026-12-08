"""网页登录会话：一次性登录码 + 单会话 token（纯标准库 sqlite3）。

设计口径（与 ``docs/PLAN_WEB.md`` 一致）
----------------------------------------
* **数据只有一份**：本模块与 :mod:`game.store` 共用同一个库文件
  （``runtime.data_path('saves.db')``），只是多出两张表：

  .. code-block:: sql

      login_codes(code TEXT PK, created_at INTEGER, openid TEXT NULL, claimed INTEGER DEFAULT 0)
      sessions  (token TEXT PK, openid TEXT UNIQUE, created_at INTEGER, last_seen INTEGER)

* 登录是"**会话式**"，不是绑定：网页要码 → 用户在 QQ 里发 ``/登录 <码>`` →
  网页轮询换 token。没有解绑，也没有退出登录。
* **同一 openid 只保留一条 session**：签发新 token 时删掉该 openid 的旧 token，
  旧页面下一次请求就会吃到 401、退回登录浮层（换设备/清缓存只需重新登录一次）。
* 登录码 5 分钟有效、一次性（``claimed`` 置 1 之后永远换不出 token）。
* token 从不落日志、不进 URL：只通过 ``httpOnly`` cookie 传递（见 ``handlers/web.py``）。

对外 API（handler 只应该用这些）::

    new_code() -> (code, ttl_seconds)   网页点"获取登录码"
    confirm(code, openid) -> bool       QQ 侧 /登录 <码>
    claim(code) -> token | None         网页轮询，拿到 token（只能拿一次）
    resolve(token) -> openid | None     每次请求校验 + 滚动续期 last_seen
    revoke(openid) -> int               吊销某人的会话（签发新 token 时自动做）
    purge_expired() -> dict             清理过期码与长期不用的会话
    close()                             插件卸载 / 测试收尾
"""

from __future__ import annotations

import os
import secrets
import sqlite3
import threading
import time

from .. import runtime

#: 登录码有效期（秒）：5 分钟
CODE_TTL = 300
#: 登录码位数
CODE_LENGTH = 6
#: 登录码字符集：去掉容易看错的 0 / O / 1 / I
CODE_ALPHABET = '23456789ABCDEFGHJKLMNPQRSTUVWXYZ'
#: token 随机字节数（urlsafe base64 之后约 43 个字符）
TOKEN_BYTES = 32
#: 会话空闲多久算过期（秒）：30 天，与 cookie 的 Max-Age 对齐
SESSION_IDLE_SECONDS = 30 * 24 * 3600
#: 承载 token 的 cookie 名（``handlers/web.py`` 与 bridge 都用这一个名字）
TOKEN_COOKIE = 'bcards_token'
#: last_seen 的最小刷新间隔（秒）：避免每个请求都写一次库
TOUCH_INTERVAL = 30

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


# ---------------------------------------------------------------------------
# 连接管理
# ---------------------------------------------------------------------------


def _now() -> int:
    """当前时间戳（秒）。测试可以 monkeypatch 它来模拟"码过期"。"""
    return int(time.time())


def _db() -> sqlite3.Connection:
    """惰性打开存档库（与 ``game.store`` 同一个文件，WAL 模式可多连接共存）。"""
    global _conn
    conn = _conn
    if conn is not None:
        return conn
    path = runtime.data_path('saves.db')
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
    conn.execute('PRAGMA journal_mode=WAL')
    conn.execute('PRAGMA synchronous=NORMAL')
    conn.execute(
        'CREATE TABLE IF NOT EXISTS login_codes ('
        ' code TEXT PRIMARY KEY,'
        ' created_at INTEGER NOT NULL DEFAULT 0,'
        ' openid TEXT NULL,'
        ' claimed INTEGER NOT NULL DEFAULT 0)'
    )
    conn.execute(
        'CREATE TABLE IF NOT EXISTS sessions ('
        ' token TEXT PRIMARY KEY,'
        ' openid TEXT NOT NULL UNIQUE,'
        ' created_at INTEGER NOT NULL DEFAULT 0,'
        ' last_seen INTEGER NOT NULL DEFAULT 0)'
    )
    conn.execute('CREATE INDEX IF NOT EXISTS login_codes_created ON login_codes(created_at)')
    conn.commit()
    _conn = conn
    return conn


def close() -> None:
    """关闭连接（插件卸载 / 测试收尾）。"""
    global _conn
    with _lock:
        conn, _conn = _conn, None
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


def clean_code(code) -> str:
    """把用户/网页传来的码规范化：去空白与连字符、转大写。"""
    text = ''.join(str(code or '').split())
    return text.replace('-', '').replace('_', '').upper()


def _new_token(conn: sqlite3.Connection) -> str:
    """生成一个库里不存在的 token。"""
    for _ in range(10):
        token = secrets.token_urlsafe(TOKEN_BYTES)
        row = conn.execute('SELECT 1 FROM sessions WHERE token=?', (token,)).fetchone()
        if row is None:
            return token
    raise RuntimeError('token 生成失败，请稍后再试')


def _code_row(conn: sqlite3.Connection, code: str):
    return conn.execute(
        'SELECT created_at, openid, claimed FROM login_codes WHERE code=?', (code,)
    ).fetchone()


def _drop_code(conn: sqlite3.Connection, code: str) -> None:
    conn.execute('DELETE FROM login_codes WHERE code=?', (code,))
    conn.commit()


# ---------------------------------------------------------------------------
# 对外 API
# ---------------------------------------------------------------------------


def new_code() -> tuple[str, int]:
    """签发一个新登录码；返回 ``(code, ttl_seconds)``。

    极小概率撞上库里已存在的码时重试（码本身只有 32^6 ≈ 10 亿种可能）。
    """
    with _lock:
        conn = _db()
        purge_expired_locked()
        for _ in range(20):
            code = ''.join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
            try:
                conn.execute(
                    'INSERT INTO login_codes(code, created_at, openid, claimed) VALUES(?, ?, NULL, 0)',
                    (code, _now()),
                )
            except sqlite3.IntegrityError:
                continue
            conn.commit()
            return code, CODE_TTL
    raise RuntimeError('登录码生成失败，请稍后再试')


def confirm(code, openid) -> bool:
    """QQ 侧确认登录码：把这个码"认领"给 ``openid``。

    码不存在 / 已过期 / 已被确认过 → ``False``（不区分原因，避免探码）。
    """
    target = clean_code(code)
    key = str(openid or '').strip()
    if not target or not key:
        return False
    with _lock:
        conn = _db()
        row = _code_row(conn, target)
        if row is None:
            return False
        created_at, bound, claimed = int(row[0] or 0), str(row[1] or ''), int(row[2] or 0)
        if claimed:
            return False
        if _now() - created_at > CODE_TTL:
            _drop_code(conn, target)
            return False
        if bound and bound != key:
            return False  # 这个码已经被别的 QQ 确认过
        if not bound:
            conn.execute(
                'UPDATE login_codes SET openid=? WHERE code=? AND claimed=0', (key, target)
            )
            conn.commit()
        return True


def claim(code) -> str | None:
    """网页轮询换 token：只有**已 confirm 且未使用**的码才签发。

    签发成功时删除该 openid 的旧 session（单会话），并把码标记成一次性。
    码不存在 / 未确认 / 已用过 / 已过期 → ``None``。
    """
    target = clean_code(code)
    if not target:
        return None
    with _lock:
        conn = _db()
        row = _code_row(conn, target)
        if row is None:
            return None
        created_at, openid, claimed = int(row[0] or 0), str(row[1] or ''), int(row[2] or 0)
        if claimed or not openid:
            return None
        if _now() - created_at > CODE_TTL:
            _drop_code(conn, target)
            return None
        # 先带条件地把码标成已用：并发轮询时只有一个请求能成功
        cursor = conn.execute(
            'UPDATE login_codes SET claimed=1 WHERE code=? AND claimed=0', (target,)
        )
        if cursor.rowcount != 1:
            conn.rollback()
            return None
        token = _new_token(conn)
        now = _now()
        conn.execute('DELETE FROM sessions WHERE openid=?', (openid,))  # 单会话：旧 token 失效
        conn.execute(
            'INSERT INTO sessions(token, openid, created_at, last_seen) VALUES(?, ?, ?, ?)',
            (token, openid, now, now),
        )
        conn.commit()
        return token


def resolve(token) -> str | None:
    """校验 token 并返回对应 openid；顺便滚动续期 ``last_seen``。

    ``last_seen`` 最多每 :data:`TOUCH_INTERVAL` 秒写一次，避免每个请求都落库。
    """
    value = str(token or '').strip()
    if not value:
        return None
    with _lock:
        conn = _db()
        row = conn.execute(
            'SELECT openid, last_seen FROM sessions WHERE token=?', (value,)
        ).fetchone()
        if row is None:
            return None
        openid = str(row[0] or '')
        last_seen = int(row[1] or 0)
        now = _now()
        if SESSION_IDLE_SECONDS > 0 and now - last_seen > SESSION_IDLE_SECONDS:
            conn.execute('DELETE FROM sessions WHERE token=?', (value,))
            conn.commit()
            return None
        if now - last_seen >= TOUCH_INTERVAL:
            conn.execute('UPDATE sessions SET last_seen=? WHERE token=?', (now, value))
            conn.commit()
        return openid or None


def peek(code) -> str:
    """登录码当前状态，供网页轮询区分"继续等"和"作废重来"。

    * ``'pending'``   —— 码有效，但 QQ 侧还没发 ``/登录``（网页继续轮询）
    * ``'confirmed'`` —— QQ 已确认，还没被网页换走 token
    * ``'claimed'``   —— 已经换过 token（一次性，不能再换）
    * ``'gone'``      —— 不存在 / 已过期
    """
    target = clean_code(code)
    if not target:
        return 'gone'
    with _lock:
        conn = _db()
        row = _code_row(conn, target)
        if row is None:
            return 'gone'
        created_at, openid, claimed = int(row[0] or 0), str(row[1] or ''), int(row[2] or 0)
        if claimed:
            return 'claimed'
        if _now() - created_at > CODE_TTL:
            _drop_code(conn, target)
            return 'gone'
        return 'confirmed' if openid else 'pending'


def revoke(openid) -> int:
    """吊销某个 openid 的会话，返回删掉的行数。"""
    key = str(openid or '').strip()
    if not key:
        return 0
    with _lock:
        conn = _db()
        cursor = conn.execute('DELETE FROM sessions WHERE openid=?', (key,))
        conn.commit()
        return int(cursor.rowcount or 0)


def purge_expired_locked() -> dict:
    """清理过期登录码与长期不用的会话（调用方需已持有锁）。"""
    conn = _db()
    now = _now()
    codes = conn.execute(
        'DELETE FROM login_codes WHERE created_at < ?', (now - CODE_TTL,)
    ).rowcount
    sessions = 0
    if SESSION_IDLE_SECONDS > 0:
        sessions = conn.execute(
            'DELETE FROM sessions WHERE last_seen < ?', (now - SESSION_IDLE_SECONDS,)
        ).rowcount
    conn.commit()
    return {'codes': int(codes or 0), 'sessions': int(sessions or 0)}


def purge_expired() -> dict:
    """清理过期登录码与长期不用的会话。"""
    with _lock:
        return purge_expired_locked()


def mask_openid(openid) -> str:
    """把 openid 打成掩码（网页只显示这个，够认人又不泄露完整 ID）。"""
    text = str(openid or '').strip()
    if not text:
        return '未知身份'
    if len(text) <= 8:
        return text[:2] + '*' * max(2, len(text) - 4) + text[-2:] if len(text) > 4 else text[0] + '***'
    return f'{text[:4]}****{text[-4:]}'
