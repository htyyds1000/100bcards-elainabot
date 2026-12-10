"""指令前缀（``command.prefix`` / ``command.require_prefix``）测试。

覆盖：
* 带前缀触发（``/``、``#``、``100`` 三种前缀，含"前缀 + 空格"）；
* 不带前缀时给一句「请加指令前缀」提示，并且**不再执行指令**；
* 普通聊天放行（不提示、不拦截）；
* ``prefix: ''`` 与 ``require_prefix: false`` 时带不带都触发；
* 拦截器只改 ``event.content``，不碰按钮回调（``bc:xxx``）；
* 帮助正文里的前缀说明。

跑法（在 elainabot 目录下）::

    python3 -m pytest plugins/bcards100/tests/test_prefix.py -q
"""

from __future__ import annotations

import asyncio
import importlib.util
import os

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DEV_RUN = os.path.join(os.path.dirname(__file__), '..', 'tools', 'dev_run.py')


def _load_dev_run():
    """把 tools/dev_run.py 当模块导入（它不是包的一部分）。"""
    spec = importlib.util.spec_from_file_location('bcards100_dev_run_prefix', DEV_RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def dev_run():
    module = _load_dev_run()
    import plugins.bcards100.main  # noqa: F401  （导入即注册 handler / 拦截器）

    return module


def _run(coro):
    return asyncio.run(coro)


def _set(prefix_value, require_value=True) -> None:
    """改前缀配置（每次用例都是独立的临时数据目录，不会污染真实存档）。"""
    from plugins.bcards100 import runtime

    assert runtime.set_config('command.prefix', prefix_value) is not False
    assert runtime.set_config('command.require_prefix', require_value) is not False
    runtime.invalidate_config()


def _dispatch(dev_run, command: str, uid: str = 'prefix-user'):
    """直接分发一次，返回 ``(event, result)``（能拿到全部回复正文与图片）。"""
    event = dev_run.FakeEvent(command, uid=uid)
    result = _run(dev_run.dispatch(event))
    return event, result


def _replies(event) -> str:
    return '\n'.join(item.get('content') or '' for item in event.replies)


# ---------------------------------------------------------------------------
# 1. 带前缀 → 正常触发
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('command', ['/抽卡', '#抽卡', '100抽卡'])
def test_prefixed_command_triggers(data_dir, dev_run, command):
    """三种前缀（'/'、'#'、'100' 轮换）都能触发 /抽卡 并出大图。"""
    prefix = {'/抽卡': '/', '#抽卡': '#', '100抽卡': '100'}[command]
    _set(prefix)
    report = _run(dev_run.run_one(command, 'prefix-user'))
    assert report['ok'], report
    assert not report['intercepted'], f'{command} 不该被拦截：{report}'
    assert report['handler'] == '抽卡', f'{command} 命中的是 {report["handler"]}'
    assert report['big_images'] >= 1, f'{command} 没出图：{report["describe"]}'


def test_prefix_with_space_triggers(data_dir, dev_run):
    """``100 抽卡``（前缀和指令之间带空格）也能触发。"""
    _set('100')
    report = _run(dev_run.run_one('100 抽卡', 'prefix-user'))
    assert report['handler'] == '抽卡', report
    assert report['big_images'] >= 1, report['describe']


def test_prefixed_command_with_args(data_dir, dev_run):
    """带参数的指令（``100图鉴 SR``）剥掉前缀后参数照旧。"""
    _set('100')
    report = _run(dev_run.run_one('100图鉴 SR', 'prefix-user'))
    assert report['handler'] == '图鉴', report
    assert report['big_images'] >= 1, report['describe']


# ---------------------------------------------------------------------------
# 2. 不带前缀 + require_prefix: true → 只提示，不执行
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('prefix', ['100', '#', '/', '!'])
def test_missing_prefix_prompts_instead_of_running(data_dir, dev_run, prefix):
    """不带前缀的指令：回一句「请加指令前缀」，并且不出图（= 没执行）。"""
    _set(prefix)
    event, result = _dispatch(dev_run, '抽卡')
    assert result.get('intercepted'), result
    assert event.images == [], f'提示时不该执行指令：{_replies(event)}'
    assert f'请加指令前缀：{prefix}' in _replies(event), _replies(event)
    assert f'{prefix}抽卡' in _replies(event), _replies(event)


def test_missing_prefix_other_command(data_dir, dev_run):
    """别的指令（``图鉴``）不带前缀同样只提示。"""
    _set('/')
    event, result = _dispatch(dev_run, '图鉴')
    assert result.get('intercepted'), result
    assert event.images == []
    assert '请加指令前缀：/' in _replies(event)
    # run_one 口径也一样：报告里标记成被拦截
    report = _run(dev_run.run_one('图鉴', 'prefix-user'))
    assert report['intercepted'] and report['images'] == 0, report


# ---------------------------------------------------------------------------
# 3. 普通聊天 → 完全不管
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('text', ['今天天气不错', '大家晚上好', 'me too', '我买了一台电脑'])
def test_plain_chat_passes_through(data_dir, dev_run, text):
    """普通聊天不被拦截，也不回前缀提示。"""
    _set('/')
    event = dev_run.FakeEvent(text, uid='chat-user')
    result = _run(dev_run.dispatch(event))
    assert not result.get('intercepted'), f'「{text}」被误判成指令：{result}'
    assert '请加指令前缀' not in _replies(event), _replies(event)


# ---------------------------------------------------------------------------
# 4. prefix: '' / require_prefix: false → 带不带都能触发
# ---------------------------------------------------------------------------


def test_empty_prefix_allows_both(data_dir, dev_run):
    """``prefix: ''``（＝不需要前缀）：``抽卡`` 与 ``/抽卡`` 都能触发。"""
    _set('')
    plain = _run(dev_run.run_one('抽卡', 'prefix-user'))
    assert plain['handler'] == '抽卡' and plain['big_images'] >= 1, plain
    slashed = _run(dev_run.run_one('/抽卡', 'prefix-user'))
    assert slashed['handler'] == '抽卡' and slashed['big_images'] >= 1, slashed


def test_require_prefix_false_allows_both(data_dir, dev_run):
    """``require_prefix: false``：带不带前缀都触发，且不提示。"""
    _set('/', require_value=False)
    plain = _run(dev_run.run_one('抽卡', 'prefix-user'))
    assert plain['handler'] == '抽卡', plain
    assert not plain['intercepted'], plain
    slashed = _run(dev_run.run_one('/抽卡', 'prefix-user'))
    assert slashed['handler'] == '抽卡', slashed


def test_prefix_empty_require_true_still_allows(data_dir, dev_run):
    """``prefix: ''`` 时即使 ``require_prefix: true`` 也等于不需要前缀。"""
    _set('', require_value=True)
    report = _run(dev_run.run_one('抽卡', 'prefix-user'))
    assert report['handler'] == '抽卡', report
    assert not report['intercepted'], report


# ---------------------------------------------------------------------------
# 5. 拦截器 / 文案 单元级断言
# ---------------------------------------------------------------------------


def test_interceptor_rewrites_content_only(data_dir):
    """拦截器把 ``100抽卡`` 改写成 ``抽卡``，并返回 False（继续分发）。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('100')
    event = _load_dev_run().FakeEvent('100抽卡', uid='unit-user')
    assert _run(prefix_handler.command_prefix(event)) is False
    assert event.content == '抽卡', event.content
    assert event.replies == []            # 带前缀时不该多回一句提示


def test_interceptor_prompts_and_blocks(data_dir):
    """缺前缀时拦截器返回 True（终止分发）并回提示。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('100')
    event = _load_dev_run().FakeEvent('抽卡', uid='unit-user')
    assert _run(prefix_handler.command_prefix(event)) is True
    assert '请加指令前缀：100' in _replies(event), _replies(event)
    assert event.content == '抽卡'         # 提示时不改写正文（不执行指令）


def test_interceptor_skips_button_callback(data_dir):
    """按钮回调的 data（``bc:draw``）不参与前缀处理。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('100')
    event = _load_dev_run().FakeEvent('bc:draw', uid='unit-user',
                                      event_type='INTERACTION_CREATE')
    assert _run(prefix_handler.command_prefix(event)) is False
    assert event.content == 'bc:draw'
    assert event.replies == []


@pytest.mark.parametrize('text', ['抽卡', '抽卡吧', ' 抽卡 ', '图鉴 SR', '我的拍卖', '/抽卡',
                                  'draw', '帮助！', '开包'])
def test_looks_like_command_true(data_dir, text):
    """这些"去掉前缀后就是本插件指令"的文字应被认出来。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    assert prefix_handler.looks_like_command(text), text


@pytest.mark.parametrize('text', ['今天天气不错', 'me too', '我买了一台电脑', '你好呀', ''])
def test_looks_like_command_false(data_dir, text):
    """普通聊天（含英文短词误报）不应被认成指令。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    assert not prefix_handler.looks_like_command(text), text


def test_help_shows_current_prefix(data_dir):
    """帮助正文里带「本插件指令前缀：…」，示例也跟着前缀走。"""
    from plugins.bcards100.handlers import texts

    lines = texts.help_lines('100')
    assert any('本插件指令前缀：100' in line for line in lines), lines
    assert any(line.startswith('100抽卡') for line in lines), lines
    assert any('100奖杯 100等级' in line for line in lines), lines
    # 分隔用的 "/"（两边都是空格）不该被当成指令前缀改写
    assert any('免费基础包 / 黄金包' in line for line in lines), lines

    plain = texts.help_lines('')
    assert any('本插件指令前缀：（无，直接发指令）' in line for line in plain), plain
    assert any(line.startswith('抽卡 ') for line in plain), plain


def test_config_defaults_and_comments(data_dir):
    """默认配置与中文注释都在（改配置的人能看到说明）。"""
    from plugins.bcards100 import runtime

    assert runtime.DEFAULT_CONFIG['command'] == {'prefix': '/', 'require_prefix': True}
    comments = runtime.CONFIG_COMMENTS['command']
    assert 'prefix' in comments and 'require_prefix' in comments
    assert runtime.config_get('command.prefix') == '/'
