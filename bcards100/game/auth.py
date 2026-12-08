"""网页登录会话：链接 token（主路径）+ 一次性登录码（兼容路径），纯标准库 sqlite3。

设计口径（v2：私聊 ``/登录`` 拿链接，链接里带 token）
---------------------------------------------------
* **数据只有一份**：本模块与 :mod:`game.store` 共用同一个库文件
  （``runtime.data_path('saves.db')``），只是多出两张表：

  .. code-block:: sql

      login_codes(code TEXT PK, created_at INTEGER, openid TEXT NULL, claimed INTEGER DEFAULT 0)
      sessions  (token TEXT PK, openid TEXT UNIQUE, created_at INTEGER, last_seen INTEGER)

* 登录是"**会话式**"，不是绑定：用户在 QQ 私聊里发 ``/登录`` → 机器人回一条
  ``https://<网页域名>/#token=<TOKEN>`` → 网页把 token 存进 localStorage
  （并立刻从地址栏抹掉 hash）→ 之后所有请求都带这个 token。没有解绑，也没有退出登录。
* **不用 cookie 做跨域会话**（iOS Safari 默认阻止第三方 cookie）：读接口用查询参数
  ``?token=``（简单请求、无预检，首屏同步 XHR 才能预取），写接口用
  ``Authorization: Bearer <token>``（异步 fetch/XHR，预检白名单里已放行该头）。
  **cookie 通道保留**给同源部署，优先级 ``Authorization`` > ``?token=`` > cookie。
* **同一 openid 只保留一条 session**：签发新 token 时删掉该 openid 的旧 token，
  旧链接下一次请求就吃 401（换设备/清缓存只需再私聊发一次 ``/登录``）。
* token = ``secrets.token_urlsafe(32)``（约 43 个字符），30 天有效且**滚动续期**
  （每次使用刷新 ``last_seen``，见 :data:`TOUCH_INTERVAL`）。
* token **绝不进日志**；它只出现在用户手里的那条链接的 hash 片段里
  （hash 不参与 Referer、不落服务端访问日志），这是确认过的取舍。
* 原 6 位登录码流程（``new_code/confirm/claim/peek``）**保留**但不再是主路径，
  仅供"网页发起式登录"的兼容场景。

对外 API（handler 只应该用这些）::

    issue_for(openid) -> token           QQ 私聊 /登录 主路径：直接签发（旧 token 立刻作废）
    resolve(token) -> openid | None      每次请求校验 + 滚动续期 last_seen
    token_from_request(request) -> (token, source)  按优先级取请求里的 token
    resolve_request(request) -> openid | None       上面两步合起来（三通道认证）
    new_code() -> (code, ttl_seconds)   兼容：网页点"获取登录码"
    confirm(code, openid) -> bool       兼容：QQ 侧 /登录 <码>
    claim(code) -> token | None         兼容：网页轮询换 token（只能拿一次）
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
#: token 随机字节数：``secrets.token_urlsafe(32)`` → 约 43 个字符
TOKEN_BYTES = 32
#: 会话空闲多久算过期（秒）：30 天；每次使用都会滚动续期（见 :func:`resolve`）
SESSION_IDLE_SECONDS = 30 * 24 * 3600
#: 承载 token 的名字：**cookie 名 + localStorage 键**都用它
#: （``handlers/web.py`` 读 cookie，``assets/web/bridge.js`` 存 localStorage）
TOKEN_COOKIE = 'bcards_token'
#: 链接片段 / 查询参数里传 token 的参数名（``/#token=…``、``?token=…``）
TOKEN_PARAM = 'token'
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
# 对外 API：主路径 —— 私聊 /登录 直接签发 token（链接里带 token）
# ---------------------------------------------------------------------------


def issue_for(openid) -> str:
    """给 ``openid`` 直接签发一条会话 token，返回 token 本身。

    这是**主路径**：用户私聊机器人发 ``/登录``，机器人把 token 拼进链接回给用户。

    * 同一 openid 的旧 token 在同一个事务里删掉 —— 一次只有最新那条链接有效
      （``sessions.openid`` 是 UNIQUE，物理上也只可能有一条）；
    * 顺带清理过期的码与长期不用的会话，避免表长草。

    身份为空时抛 :class:`ValueError`（handler 会转成友好提示，不签发匿名会话）。
    """
    key = str(openid or '').strip()
    if not key:
        raise ValueError('缺少身份，无法签发登录链接')
    with _lock:
        conn = _db()
        purge_expired_locked()
        token = _new_token(conn)
        now = _now()
        conn.execute('DELETE FROM sessions WHERE openid=?', (key,))  # 单会话：旧链接立刻失效
        conn.execute(
            'INSERT INTO sessions(token, openid, created_at, last_seen) VALUES(?, ?, ?, ?)',
            (token, key, now, now),
        )
        conn.commit()
        return token


# ---------------------------------------------------------------------------
# 对外 API：兼容路径 —— 网页发起式登录码（6 位码）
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


# ---------------------------------------------------------------------------
# 对外 API：三通道认证（Authorization 头 / ?token= 查询参数 / cookie）
# ---------------------------------------------------------------------------

#: 请求里的 token 来源标签（``resolve_request`` 只用来写日志/排错，不参与鉴权判断）
SOURCE_HEADER = 'header'
SOURCE_QUERY = 'query'
SOURCE_COOKIE = 'cookie'


def _header_token(request) -> str:
    """``Authorization: Bearer <token>`` 里的 token；不是 Bearer 就是空串。"""
    try:
        raw = str((getattr(request, 'headers', None) or {}).get('Authorization') or '').strip()
    except Exception:
        return ''
    if not raw:
        return ''
    parts = raw.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == 'bearer':
        return parts[1].strip()
    return ''


def _query_token(request) -> str:
    """``?token=<token>`` 里的 token（简单请求，跨域不触发预检，首屏同步 XHR 靠它）。"""
    try:
        return str((getattr(request, 'query', None) or {}).get(TOKEN_PARAM) or '').strip()
    except Exception:
        return ''


def _cookie_token(request) -> str:
    """同源部署的兼容通道：``httpOnly`` cookie ``bcards_token``。"""
    try:
        return str((getattr(request, 'cookies', None) or {}).get(TOKEN_COOKIE) or '').strip()
    except Exception:
        return ''


def token_from_request(request) -> tuple[str, str]:
    """按优先级从请求里取 token：``Authorization`` > ``?token=`` > cookie。

    返回 ``(token, 来源)``；都没有时返回 ``('', '')``。

    只要带了 ``Authorization: Bearer``，就**只认它**（即使它失效也不再退回
    cookie/查询参数）：客户端明确选择了这个凭证，混着用只会让"到底是谁在登录"
    变得不可推理。
    """
    header = _header_token(request)
    if header:
        return header, SOURCE_HEADER
    query = _query_token(request)
    if query:
        return query, SOURCE_QUERY
    cookie = _cookie_token(request)
    if cookie:
        return cookie, SOURCE_COOKIE
    return '', ''


def resolve_request(request) -> str | None:
    """三通道认证：解析请求里的 token 并返回 openid（失效/缺凭证 → ``None``）。"""
    token, _source = token_from_request(request)
    if not token:
        return None
    return resolve(token)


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
