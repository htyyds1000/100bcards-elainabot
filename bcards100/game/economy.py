"""金币适配层：**只做框架 ``modules/economy`` 的适配**，不自带账本。

为什么没有兜底账本
------------------
商店与拍卖都属于"经济系统"，钱必须只有一本账。因此在没有装/没启用
``modules/economy`` 的机器上，这两块功能**整体不可用**：调用方先
:func:`available` / :func:`require` 判断，不可用就回一句
「经济模块未加载，请联系管理员」，绝不自己另记一套余额 —— 否则同一台机器上
会出现两本互不相认的账。

取模块的方式（与框架内部一致）::

    _bot_manager_ref.module_manager.get('economy')
    # 或
    core.application.get_app().module_manager.get('economy')

对外接口（全部 ``async``，形态与框架模块一致；返回 ``dict`` 的动作带 ``balance``）::

    available() -> bool                       # 有没有经济模块
    require()                                 # 没有就抛 EconomyUnavailable
    await get_balance(appid, user_id) -> int
    await add(appid, user_id, amount, reason, detail='') -> dict
    await deduct(appid, user_id, amount, reason, detail='') -> dict   # 余额不足抛 InsufficientCoins
    await transfer(appid, user_id, to_user_id, amount) -> dict
    default_appid() -> str                    # 后台任务（没有事件）用的 appid

异常
----
* :class:`EconomyUnavailable` —— 没装/没启用经济模块，或模块缺对应方法；
* :class:`InsufficientCoins` —— 余额不足（底层模块抛的"余额不足"类异常会映射成它）。
"""

from __future__ import annotations

import inspect
import sys

#: 框架模块的形参名不一定和我们一样，按别名挑参数
_ALIASES = {
    'appid': ('appid', 'app_id', 'bot_id', 'bot'),
    'user_id': ('user_id', 'userid', 'uid', 'user'),
    'to_user_id': ('to_user_id', 'to_uid', 'target', 'target_id', 'receiver',
                   'to_user', 'to', 'to_userid'),
    'amount': ('amount', 'coins', 'value', 'delta', 'num', 'count'),
    'type': ('type', 'reason', 'category', 'kind', 'source', 'change_type'),
    'detail': ('detail', 'description', 'desc', 'note', 'remark', 'memo', 'extra'),
}

#: 每种动作在框架模块里可能的函数名（按顺序找第一个存在的）
_METHODS = {
    'balance': ('get_balance', 'balance', 'get_coins', 'coins'),
    'add': ('add_coins', 'add', 'add_balance', 'grant_coins', 'grant'),
    'deduct': ('deduct_coins', 'deduct', 'sub_coins', 'spend_coins', 'spend'),
    'transfer': ('transfer', 'transfer_coins', 'pay', 'pay_coins'),
}

#: 判断"底层异常是不是余额不足"的关键词（不同模块的错误类/文案都不一样）
_INSUFFICIENT_HINTS = ('insufficient', 'not enough', 'no enough', '余额不足',
                       '不足', 'insufficientbalance')


class EconomyUnavailable(RuntimeError):
    """没有可用的框架经济模块（``modules/economy``）——商店与拍卖因此不可用。"""


class InsufficientCoins(RuntimeError):
    """余额不足。``need`` 是需要的金额，``balance`` 是尽力查到的余额（可能为 ``None``）。"""

    def __init__(self, need, balance=None, message: str | None = None):
        self.need = int(need or 0)
        self.balance = None if balance is None else int(balance)
        text = message or (f'金币不足：需要 {self.need}'
                           + (f'，当前只有 {self.balance}' if self.balance is not None else ''))
        super().__init__(text)


# ---------------------------------------------------------------------------
# 找模块
# ---------------------------------------------------------------------------


def _framework_ref():
    """框架运行时对象（BotManager / Application）；框架外返回 ``None``。

    先从 ``sys.modules`` 取（框架进程里这两个模块一定已经导入，而且不会触发额外
    的导入副作用）；都没导入过时才按文档里的方式真去 import 一次。
    """
    module = sys.modules.get('core.bot.manager')
    ref = getattr(module, '_bot_manager_ref', None) if module is not None else None
    if ref is not None:
        return ref
    app_module = sys.modules.get('core.application')
    if app_module is not None:
        try:
            return app_module.get_app()
        except Exception:  # pragma: no cover - 框架内部异常不该影响金币
            return None
    try:
        from core.bot.manager import _bot_manager_ref

        if _bot_manager_ref is not None:
            return _bot_manager_ref
        from core.application import get_app

        return get_app()
    except Exception:
        return None


def module_object():
    """框架经济模块实例（``modules/economy`` 的 setup 返回值）；拿不到返回 ``None``。"""
    ref = _framework_ref()
    if ref is None:
        return None
    manager = getattr(ref, 'module_manager', None)
    getter = getattr(manager, 'get', None)
    if not callable(getter):
        return None
    try:
        return getter('economy')
    except Exception:  # pragma: no cover - 框架内部异常
        return None


def available() -> bool:
    """能不能拿到框架经济模块（商店/拍卖据此决定是否可用）。"""
    return module_object() is not None


def require():
    """拿不到经济模块就抛 :class:`EconomyUnavailable`；拿到就返回模块实例。"""
    eco = module_object()
    if eco is None:
        raise EconomyUnavailable(
            '经济模块未加载：请启用框架 modules/economy 后重试（商店与拍卖依赖它）')
    return eco


# ---------------------------------------------------------------------------
# 调用适配
# ---------------------------------------------------------------------------


def _method(kind: str):
    """取框架模块里对应动作的函数；没有就抛 :class:`EconomyUnavailable`。"""
    eco = require()
    for name in _METHODS[kind]:
        fn = getattr(eco, name, None)
        if callable(fn):
            return fn
    raise EconomyUnavailable(f'经济模块没有 {" / ".join(_METHODS[kind])} 方法')


def _adapt_call(fn, values: dict):
    """按目标函数签名挑参数后调用（形参名不认识时宁可少传也不传错）。"""
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(**values)
    if not params:
        return fn()
    if any(param.kind is param.VAR_KEYWORD for param in params.values()):
        return fn(**values)
    kwargs = {}
    allowed = (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    for name, param in params.items():
        if param.kind not in allowed:
            continue
        for key, aliases in _ALIASES.items():
            if key in values and name in aliases:
                kwargs[name] = values[key]
                break
    return fn(**kwargs)


async def _call(kind: str, values: dict):
    """调框架模块（同步函数/协程都行），返回值原样给调用方。"""
    fn = _method(kind)
    raw = _adapt_call(fn, values)
    if hasattr(raw, '__await__'):
        raw = await raw
    return raw


def _as_int(value, default=None):
    """把模块返回值转成整数；转不了返回 ``default``。"""
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if value == value else default
    if isinstance(value, str):
        try:
            return int(float(value.strip()))
        except (TypeError, ValueError):
            return default
    return default


def _balance_of(value):
    """把模块的返回值解析成余额（数字，或 ``{'balance': n}`` 之类的字典）。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, dict):
        for key in ('balance', 'coins', 'amount', 'value', 'total', 'left'):
            got = _as_int(value.get(key))
            if got is not None:
                return got
        for key in ('data', 'result', 'account', 'wallet'):
            if isinstance(value.get(key), (dict, int, float, str)):
                got = _balance_of(value[key])
                if got is not None:
                    return got
        return None
    return _as_int(value)


def _rejected(payload) -> bool:
    """模块"调用成功但拒绝执行"（例如余额不足时返回 ``ok=False``）。"""
    if payload is False or payload is None:
        return True
    if isinstance(payload, dict):
        if payload.get('ok') is False:
            return True
        status = payload.get('status')
        if isinstance(status, str) and status.lower() in ('fail', 'failed', 'error',
                                                          'insufficient'):
            return True
    return False


def _uid(user_id) -> str:
    text = str(user_id or '').strip()
    return text or 'unknown'


def _appid(appid) -> str:
    return str(appid or '').strip()


def _looks_insufficient(error) -> bool:
    text = f'{type(error).__name__} {error}'.lower()
    return any(hint in text for hint in _INSUFFICIENT_HINTS)


async def _safe_balance(appid, user_id):
    """尽力查一次余额（查不到就 ``None``，只用于异常/提示里展示）。"""
    try:
        return await get_balance(appid, user_id)
    except Exception:
        return None


def default_appid() -> str:
    """``bot.yaml`` 里第一个机器人的 appid（后台拍卖结算这类"没有事件"的场景用）。"""
    try:
        from core.base.config import cfg

        for bot in cfg.get_bot_configs() or []:
            appid = _appid(bot.get('appid'))
            if appid:
                return appid
    except Exception:
        pass
    return ''


# ---------------------------------------------------------------------------
# 对外接口
# ---------------------------------------------------------------------------


async def get_balance(appid, user_id) -> int:
    """查余额（金币）。没有经济模块时抛 :class:`EconomyUnavailable`。"""
    payload = await _call('balance', {'appid': _appid(appid), 'user_id': _uid(user_id)})
    value = _balance_of(payload)
    return max(0, value) if value is not None else 0


async def add(appid, user_id, amount, reason: str = '', detail: str = '') -> dict:
    """加币（拍卖成交、退款等）。金额必须非负。"""
    amount = max(0, _as_int(amount, 0) or 0)
    uid = _uid(user_id)
    if amount == 0:
        return {'ok': True, 'amount': 0, 'user_id': uid,
                'balance': await _safe_balance(appid, uid)}
    payload = await _call('add', {
        'appid': _appid(appid), 'user_id': uid, 'amount': amount,
        'type': str(reason or 'plugin'), 'detail': str(detail or ''),
    })
    if _rejected(payload):
        raise EconomyUnavailable('经济模块拒绝了加币请求（add_coins 返回失败）')
    balance = _balance_of(payload)
    return {'ok': True, 'amount': amount, 'user_id': uid,
            'balance': balance if balance is not None else await _safe_balance(appid, uid)}


async def deduct(appid, user_id, amount, reason: str = '', detail: str = '') -> dict:
    """扣币；余额不足抛 :class:`InsufficientCoins`，没有经济模块抛 :class:`EconomyUnavailable`。"""
    amount = max(0, _as_int(amount, 0) or 0)
    uid = _uid(user_id)
    if amount == 0:
        return {'ok': True, 'amount': 0, 'user_id': uid,
                'balance': await _safe_balance(appid, uid)}
    try:
        payload = await _call('deduct', {
            'appid': _appid(appid), 'user_id': uid, 'amount': amount,
            'type': str(reason or 'plugin'), 'detail': str(detail or ''),
        })
    except (EconomyUnavailable, InsufficientCoins):
        raise
    except Exception as error:
        if _looks_insufficient(error):
            raise InsufficientCoins(amount, await _safe_balance(appid, uid)) from error
        raise
    if _rejected(payload):
        raise InsufficientCoins(amount, await _safe_balance(appid, uid))
    balance = _balance_of(payload)
    return {'ok': True, 'amount': amount, 'user_id': uid,
            'balance': balance if balance is not None else await _safe_balance(appid, uid)}


async def transfer(appid, user_id, to_user_id, amount) -> dict:
    """转账（A → B）；余额不足抛 :class:`InsufficientCoins`。"""
    amount = _as_int(amount, 0) or 0
    if amount <= 0:
        raise ValueError('transfer() 的金额必须大于 0')
    source, target = _uid(user_id), _uid(to_user_id)
    if source == target:
        raise ValueError('transfer() 不能转给自己')
    try:
        payload = await _call('transfer', {
            'appid': _appid(appid), 'user_id': source, 'to_user_id': target,
            'amount': amount, 'type': 'transfer', 'detail': '',
        })
    except (EconomyUnavailable, InsufficientCoins):
        raise
    except Exception as error:
        if _looks_insufficient(error):
            raise InsufficientCoins(amount, await _safe_balance(appid, source)) from error
        raise
    if _rejected(payload):
        raise InsufficientCoins(amount, await _safe_balance(appid, source))
    return {'ok': True, 'amount': amount, 'user_id': source, 'to_user_id': target,
            'balance': _balance_of(payload)}
