"""经济适配层：真实接口的**参数拼装** + 模块缺失。

本文件**不实现、不模拟任何经济模块**（没有 FakeEconomy 之类替身）：
真模块的签名以插件作者给的示例为准，适配层只是把参数按位置排好 —— 那一段被抽成了
纯函数（:func:`_balance_args` / :func:`_tx_args` / :func:`_transfer_args`），这里直接
断言纯函数的输出，**不调用任何模块**。

只有一类"模拟环境缺失"的用例：把框架运行时 ``core.bot.manager._bot_manager_ref``
置空（或让它的 ``module_manager.get('economy')`` 返回 ``None``），断言四个封装都抛
:class:`EconomyUnavailable` —— 这不是造假模块，只是模拟"没装/没启用
``modules/economy``"的机器。
"""

from __future__ import annotations

import asyncio
import types

import pytest


@pytest.fixture()
def economy():
    """取一份全新的适配层（conftest 每个用例都会清插件模块缓存）。"""
    from plugins.bcards100.game import economy as module

    return module


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 1. 参数拼装（纯函数，不碰任何模块）
#    真实签名：get_balance(appid, user_id) / add_coins(appid, user_id, amount,
#    tx_type, detail=...) / deduct_coins(...) / transfer(appid, from, to, amount)
# ---------------------------------------------------------------------------


def test_balance_args_are_two_positional(economy):
    """``get_balance(appid, user_id)``：两个位置参数，没有关键字。"""
    args, kwargs = economy._balance_args('appid', 'u1')

    assert args == ('appid', 'u1')
    assert kwargs == {}


def test_tx_args_put_tx_type_at_position_4(economy):
    """``deduct_coins('appid', 'u1', 40, 'shop_buy', detail='cn×1')``：tx_type 是第 4 个位置参数。"""
    args, kwargs = economy._tx_args('appid', 'u1', 40, 'shop_buy', 'cn×1')

    assert args == ('appid', 'u1', 40, 'shop_buy')
    assert args[3] == 'shop_buy'               # 第 4 个位置参数就是 tx_type
    assert kwargs == {'detail': 'cn×1'}


@pytest.mark.parametrize('tx_type', ['shop_buy', 'market_buy', 'auction_bid',
                                     'auction_refund', 'auction_sold', 'gift_claim'])
def test_tx_args_keep_every_tx_type_at_position_4(economy, tx_type):
    """现有语义的 tx_type 取值都落在第 4 个位置参数上，且不会变成关键字。"""
    args, kwargs = economy._tx_args('appid', 'u1', 100, tx_type, '备注')

    assert args == ('appid', 'u1', 100, tx_type)
    assert set(kwargs) <= {'detail'}            # 绝不出现 reason / type / tx_type 之类关键字


def test_tx_args_drop_detail_when_not_accepted(economy):
    """真实实现没有 detail 形参时（``accept_detail=False``）就不传 detail。"""
    args, kwargs = economy._tx_args('appid', 'u1', 40, 'shop_buy', 'cn×1',
                                    accept_detail=False)

    assert args == ('appid', 'u1', 40, 'shop_buy')
    assert kwargs == {}


def test_tx_args_without_detail_has_no_keywords(economy):
    """没有备注时不传 detail（调用方不传 detail 的路径）。"""
    args, kwargs = economy._tx_args('appid', 'u1', 40, 'shop_buy', '')

    assert args == ('appid', 'u1', 40, 'shop_buy')
    assert kwargs == {}


def test_transfer_args_are_four_positional(economy):
    """``transfer(appid, from_user_id, to_user_id, amount)``。"""
    args, kwargs = economy._transfer_args('appid', 'u1', 'u2', 300)

    assert args == ('appid', 'u1', 'u2', 300)
    assert kwargs == {}


# ---------------------------------------------------------------------------
# 2. 模块缺失（模拟"没装/没启用 modules/economy"的机器，不造假模块）
# ---------------------------------------------------------------------------


def test_missing_framework_ref_raises_unavailable(economy, monkeypatch):
    """``_bot_manager_ref`` 为空（机器人没启动/没框架）→ 四个封装全抛 EconomyUnavailable。"""
    import core.bot.manager as manager_module

    monkeypatch.setattr(manager_module, '_bot_manager_ref', None)

    assert economy.module_object() is None
    assert economy.available() is False
    with pytest.raises(economy.EconomyUnavailable):
        economy.require()
    for call in (economy.get_balance('appid', 'u1'),
                 economy.add('appid', 'u1', 10, 'gift_claim'),
                 economy.deduct('appid', 'u1', 10, 'shop_buy'),
                 economy.transfer('appid', 'u1', 'u2', 10)):
        with pytest.raises(economy.EconomyUnavailable):
            _run(call)


def test_module_not_registered_raises_unavailable(economy, monkeypatch):
    """运行时存在但 ``module_manager.get('economy')`` 返回 None → 同样不可用。"""
    import core.bot.manager as manager_module

    ref = types.SimpleNamespace(
        module_manager=types.SimpleNamespace(get=lambda name: None))
    monkeypatch.setattr(manager_module, '_bot_manager_ref', ref)

    assert economy.module_object() is None
    assert economy.available() is False
    with pytest.raises(economy.EconomyUnavailable):
        _run(economy.deduct('appid', 'u1', 10, 'shop_buy'))


def test_require_message_mentions_missing_module(economy, monkeypatch):
    """提示文案保持"经济模块未加载"（handlers/web 的报错依赖这句话）。"""
    import core.bot.manager as manager_module

    monkeypatch.setattr(manager_module, '_bot_manager_ref', None)

    with pytest.raises(economy.EconomyUnavailable) as info:
        economy.require()
    assert '经济模块未加载' in str(info.value)
