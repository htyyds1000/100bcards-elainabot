"""金币适配层：**只做框架 ``modules/economy`` 的适配**，不自带账本。

为什么没有兜底账本
-----------------
商店与拍卖都属于"经济系统"，钱必须只有一本账。因此在没有装/没启用
``modules/economy`` 的机器上，这两块功能**整体不可用**：调用方先
:func:`available` / :func:`require` 判断，不可用就回一句
「经济模块未加载，请联系管理员」，绝不自己另记一套余额 —— 否则同一台机器上
会出现两本互不相认的账。本地**没有**任何降级实现、替身账本或模拟模块。

取模块的方式（与插件作者的示例一致）::

    from core.bot.manager import _bot_manager_ref

    eco = _bot_manager_ref.module_manager.get('economy')

对外接口（全部 ``async``，形态与框架模块一致；返回 ``dict`` 的动作带 ``balance``）::

    available() -> bool                       # 有没有经济模块
    require()                                 # 没有就抛 EconomyUnavailable
    await get_balance(appid, user_id) -> int
    await add(appid, user_id, amount, reason, detail='') -> dict
    await deduct(appid, user_id, amount, reason, detail='') -> dict   # 余额不足抛 InsufficientCoins
    await transfer(appid, user_id, to_user_id, amount) -> dict
    default_appid() -> str                    # 后台任务（没有事件）用的 appid

参数怎么传给真实模块
-------------------
真实模块（插件作者给的示例）签名是::

    await eco.get_balance(appid, user_id)                              # -> int
    await eco.add_coins(appid, user_id, amount, tx_type, detail=...)   # -> 新余额
    await eco.deduct_coins(appid, user_id, amount, tx_type, detail=...)  # -> 新余额
    await eco.transfer(appid, from_user_id, to_user_id, amount)

**``tx_type`` 是第 4 个位置参数**，所以本层一律**按位置**传：本层对外参数
``reason``（``shop_buy`` / ``market_buy`` / ``auction_bid`` / ``auction_refund`` /
``auction_sold`` / ``gift_claim`` …）原样当作 ``tx_type`` 传下去，不做任何名字猜测。

``detail`` 按示例用**关键字**传；只有一处兼容：先用 :func:`inspect.signature`
看一眼真实方法签名里有没有 ``detail`` 形参，**没有就不传**（绝不猜
``memo`` / ``note`` / ``reason`` 之类同义词去试探，也不做多路重试）。

首次调用时会打什么日志（真机排查用）
-----------------------------------
每个动作在**进程内第一次**被调用时打一条 ``INFO``，把"解析到的方法 + 真实签名 +
detail 怎么传"写清楚，例如::

    经济模块调用绑定：deduct -> deduct_coins(appid, user_id, amount, tx_type, detail=None)；detail 按关键字传

以下两种情况还会打一条 ``WARNING``（同样每种动作只打一次）::

    经济模块 deduct_coins() 不接受 detail 参数，交易备注 'cn×1' 将不会传给框架模块
    经济模块 deduct_coins() 的签名拿不到（C 扩展或装饰器），按位置参数调用且不传 detail

异常
----
* :class:`EconomyUnavailable` —— 没装/没启用经济模块，或模块缺对应方法；
* :class:`InsufficientCoins` —— 余额不足（底层模块抛的"余额不足"类异常会映射成它）。
"""

from __future__ import annotations

import inspect
import logging

_logger = logging.getLogger(__name__)

#: 每种动作对应的**真实方法名**（与插件作者的示例一一对应，不留备选名）
_METHODS = {
    'balance': 'get_balance',
    'add': 'add_coins',
    'deduct': 'deduct_coins',
    'transfer': 'transfer',
}

#: 判断"底层异常是不是余额不足"的关键词（不同模块的错误类/文案都不一样）
_INSUFFICIENT_HINTS = ('insufficient', 'not enough', 'no enough', '余额不足',
                       '不足', 'insufficientbalance')

#: 已经打过日志的动作（每种动作只打一次，避免刷屏）
_LOGGED_BIND: set[str] = set()
_LOGGED_NO_DETAIL: set[str] = set()
_LOGGED_NO_SIGNATURE: set[str] = set()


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
    """框架运行时对象（``core.bot.manager._bot_manager_ref``）；框架外返回 ``None``。

    取法与插件作者的示例完全一致：::

        from core.bot.manager import _bot_manager_ref

    没有框架（或机器人还没启动）时这里是 ``None`` —— 那就是"经济模块不可用"。
    """
    try:
        from core.bot.manager import _bot_manager_ref
    except Exception:            # 框架不在（本地脚本/单测）：就是没有运行时对象
        return None
    return _bot_manager_ref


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
    except Exception:                      # 框架内部异常不该把插件带崩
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


def _method(kind: str):
    """取框架模块里对应动作的方法；没有就抛 :class:`EconomyUnavailable`。"""
    name = _METHODS[kind]
    fn = getattr(require(), name, None)
    if not callable(fn):
        raise EconomyUnavailable(f'经济模块缺少 {name}() 方法（{kind} 需要它）')
    return fn


# ---------------------------------------------------------------------------
# 构造调用参数（纯函数：不碰任何模块，单测直接断言这里的输出）
# ---------------------------------------------------------------------------


def _balance_args(appid, user_id):
    """``get_balance(appid, user_id)`` 的调用参数：两个位置参数。"""
    return (appid, user_id), {}


def _tx_args(appid, user_id, amount, tx_type, detail='', accept_detail=True):
    """``add_coins`` / ``deduct_coins`` 的调用参数。

    前 4 个**位置**参数固定是 ``(appid, user_id, amount, tx_type)``；``detail``
    按示例用**关键字**传，只有真实实现确实有 ``detail`` 形参时才带上
    （``accept_detail=False`` 表示不带）。
    """
    args = (appid, user_id, amount, tx_type)
    kwargs = {'detail': detail} if (accept_detail and detail) else {}
    return args, kwargs


def _transfer_args(appid, from_user_id, to_user_id, amount):
    """``transfer(appid, from_user_id, to_user_id, amount)`` 的调用参数。"""
    return (appid, from_user_id, to_user_id, amount), {}


def _accepts_detail(fn):
    """``fn`` 的真实签名里有没有 ``detail`` 形参：``True`` / ``False`` / ``None``。

    只做这一件判断，不猜 ``memo`` / ``note`` / ``reason`` 之类同义词。取不到签名
    （C 扩展或奇怪装饰器）返回 ``None``，调用方据此**不传** detail —— 宁可少一个
    交易备注，也不要在扣款路径上抛 ``TypeError``。
    """
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return None
    param = params.get('detail')
    if param is None:
        return False
    return param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD,
                          inspect.Parameter.KEYWORD_ONLY)


def _signature_text(fn) -> str:
    """真实签名的可读文本（日志用）；取不到就说明原因。"""
    try:
        return f'{_fn_label(fn)}{inspect.signature(fn)}'
    except (TypeError, ValueError):
        return f'{_fn_label(fn)}(签名不可用)'


def _fn_label(fn) -> str:
    """方法名（日志/异常信息用）。"""
    return getattr(fn, '__name__', None) or type(fn).__name__


def _log_binding(kind: str, fn, args, kwargs, accept_detail) -> None:
    """每个动作**首次**调用时打一条 INFO：解析到哪个方法、真实签名、这次怎么传参。"""
    if kind not in _LOGGED_BIND:
        _LOGGED_BIND.add(kind)
        _logger.info('经济模块调用绑定：%s -> %s；按位置传 %d 个参数，关键字 %s',
                     kind, _signature_text(fn), len(args),
                     ', '.join(kwargs) or '无')
    if accept_detail is None and kind not in _LOGGED_NO_SIGNATURE:
        _LOGGED_NO_SIGNATURE.add(kind)
        _logger.warning('经济模块 %s() 的签名拿不到（C 扩展或装饰器），'
                        '按位置参数调用且不传 detail', _fn_label(fn))


def _warn_detail_dropped(kind: str, fn, detail) -> None:
    """真实实现不认 detail 时提醒一次：备注不会进框架模块的流水。"""
    if kind in _LOGGED_NO_DETAIL:
        return
    _LOGGED_NO_DETAIL.add(kind)
    _logger.warning('经济模块 %s() 不接受 detail 参数，交易备注 %r 将不会传给框架模块',
                    _fn_label(fn), detail)


async def _invoke(fn, args, kwargs):
    """调真实方法（同步函数/协程都行），返回值原样给调用方。"""
    raw = fn(*args, **kwargs)
    if hasattr(raw, '__await__'):
        raw = await raw
    return raw


# ---------------------------------------------------------------------------
# 三个调用入口（唯一碰真实模块的地方）
# ---------------------------------------------------------------------------


async def _call_balance(appid, user_id):
    """``get_balance(appid, user_id)``。"""
    fn = _method('balance')
    args, kwargs = _balance_args(appid, user_id)
    _log_binding('balance', fn, args, kwargs, _accepts_detail(fn))
    return await _invoke(fn, args, kwargs)


async def _call_tx(kind: str, appid, user_id, amount, tx_type, detail=''):
    """``add_coins`` / ``deduct_coins``：``(appid, user_id, amount, tx_type)`` + 可选 detail。"""
    fn = _method(kind)
    accept_detail = _accepts_detail(fn)
    sends_detail = bool(detail) and accept_detail is True
    args, kwargs = _tx_args(appid, user_id, amount, tx_type,
                            detail=str(detail or ''), accept_detail=sends_detail)
    _log_binding(kind, fn, args, kwargs, accept_detail)
    if detail and not sends_detail:
        _warn_detail_dropped(kind, fn, detail)
    return await _invoke(fn, args, kwargs)


async def _call_transfer(appid, from_user_id, to_user_id, amount):
    """``transfer(appid, from_user_id, to_user_id, amount)``。"""
    fn = _method('transfer')
    args, kwargs = _transfer_args(appid, from_user_id, to_user_id, amount)
    _log_binding('transfer', fn, args, kwargs, _accepts_detail(fn))
    return await _invoke(fn, args, kwargs)


# ---------------------------------------------------------------------------
# 返回值 / 异常处理
# ---------------------------------------------------------------------------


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
    payload = await _call_balance(_appid(appid), _uid(user_id))
    value = _balance_of(payload)
    return max(0, value) if value is not None else 0


async def add(appid, user_id, amount, reason: str = '', detail: str = '') -> dict:
    """加币（拍卖成交、退款等）。金额必须非负。

    这里的 ``reason`` 就是真实模块的 ``tx_type``（交易类型），按**第 4 个位置
    参数**传给 ``add_coins(appid, user_id, amount, tx_type)``。
    """
    amount = max(0, _as_int(amount, 0) or 0)
    uid = _uid(user_id)
    if amount == 0:
        return {'ok': True, 'amount': 0, 'user_id': uid,
                'balance': await _safe_balance(appid, uid)}
    payload = await _call_tx('add', _appid(appid), uid, amount,
                             str(reason or 'plugin'), detail)
    if _rejected(payload):
        raise EconomyUnavailable('经济模块拒绝了加币请求（add_coins 返回失败）')
    balance = _balance_of(payload)
    return {'ok': True, 'amount': amount, 'user_id': uid,
            'balance': balance if balance is not None else await _safe_balance(appid, uid)}


async def deduct(appid, user_id, amount, reason: str = '', detail: str = '') -> dict:
    """扣币；余额不足抛 :class:`InsufficientCoins`，没有经济模块抛 :class:`EconomyUnavailable`。

    ``reason``（``shop_buy`` / ``market_buy`` / ``auction_bid`` …）就是真实模块的
    ``tx_type``，按**第 4 个位置参数**传给 ``deduct_coins(appid, user_id, amount, tx_type)``。
    """
    amount = max(0, _as_int(amount, 0) or 0)
    uid = _uid(user_id)
    if amount == 0:
        return {'ok': True, 'amount': 0, 'user_id': uid,
                'balance': await _safe_balance(appid, uid)}
    try:
        payload = await _call_tx('deduct', _appid(appid), uid, amount,
                                 str(reason or 'plugin'), detail)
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
        payload = await _call_transfer(_appid(appid), source, target, amount)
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
