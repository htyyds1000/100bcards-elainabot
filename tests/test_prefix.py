"""指令前缀（``command.prefix``）测试。

语义（定稿）：
* 前缀是**任意字符串**：``/``、``#``、``100``、``bot``、``你好`` 都行；
* **只有带前缀的指令才触发**（前缀后允许空格）；
* 不带前缀的消息**完全不处理**：不回复、不执行、直接放行；
* ``prefix: ''`` ＝ 不需要前缀，裸指令也能用。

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


def _set(prefix_value) -> None:
    """改前缀配置（每个用例都是独立临时数据目录，不会污染真实存档）。"""
    from plugins.bcards100 import runtime

    assert runtime.set_config('command.prefix', prefix_value) is not False
    runtime.invalidate_config()


def _dispatch(dev_run, command: str, uid: str = 'prefix-user'):
    """直接分发一次，返回 ``(event, result)``（能拿到全部回复正文与图片）。"""
    event = dev_run.FakeEvent(command, uid=uid)
    result = _run(dev_run.dispatch(event))
    return event, result


def _replies(event) -> str:
    return '\n'.join(item.get('content') or '' for item in event.replies)


# ---------------------------------------------------------------------------
# 1. 带前缀 → 触发（含"前缀 + 空格"、中文前缀、带参数）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('prefix,command', [
    ('/', '/抽卡'),
    ('#', '#抽卡'),
    ('100', '100抽卡'),
    ('你好', '你好抽卡'),
    ('bot', 'bot抽卡'),
])
def test_prefixed_command_triggers(data_dir, dev_run, prefix, command):
    """各种前缀（含中文、字母）都能触发抽卡并出大图。"""
    _set(prefix)
    report = _run(dev_run.run_one(command, 'prefix-user'))
    assert report['ok'], report
    assert report['handler'] == '抽卡', f'{command} 命中的是 {report["handler"]}'
    assert report['big_images'] >= 1, f'{command} 没出图：{report["describe"]}'


@pytest.mark.parametrize('command', ['你好 抽卡', '你好  抽卡', '100 抽卡'])
def test_prefix_allows_space_after_it(data_dir, dev_run, command):
    """前缀后面允许多个空格。"""
    _set('100' if command.startswith('100') else '你好')
    report = _run(dev_run.run_one(command, 'prefix-user'))
    assert report['handler'] == '抽卡', report
    assert report['big_images'] >= 1, report['describe']


def test_prefixed_command_with_args(data_dir, dev_run):
    """带参数的指令：``你好图鉴 SR`` 剥掉前缀后参数照旧。"""
    _set('你好')
    report = _run(dev_run.run_one('你好图鉴 SR', 'prefix-user'))
    assert report['handler'] == '图鉴', report
    assert report['big_images'] >= 1, report['describe']


def test_prefixed_help_shows_prefix(data_dir, dev_run):
    """``你好帮助`` 能出帮助图，正文里带当前前缀说明。"""
    _set('你好')
    report = _run(dev_run.run_one('你好帮助', 'prefix-user'))
    assert report['handler'] == '帮助', report
    assert report['big_images'] >= 1, report['describe']


# ---------------------------------------------------------------------------
# 2. 不带前缀 → 完全不处理（不回复、不执行）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('command', ['抽卡', '/抽卡', '帮助', '/帮助'])
def test_bare_command_is_silent(data_dir, dev_run, command):
    """没带配置前缀的指令：既不执行（无图片）也不回复（无文字）。"""
    _set('你好')
    event, result = _dispatch(dev_run, command)
    assert not result.get('intercepted'), result
    assert event.images == [], f'{command} 不该执行：{event.images}'
    assert event.replies == [], f'{command} 不该有任何回复：{_replies(event)}'


def test_plain_chat_is_untouched(data_dir, dev_run):
    """普通聊天完全不动它（正文不改写、不回复）。"""
    _set('你好')
    event, result = _dispatch(dev_run, '今天天气不错')
    assert not result.get('intercepted'), result
    assert event.replies == [], _replies(event)
    assert event.content == '今天天气不错', event.content


def test_bare_command_content_is_masked_not_executed(data_dir, dev_run):
    """裸指令的正文被"屏蔽"（前面多一个空格），所以老正则的 ^ 锚点失效。"""
    _set('你好')
    event, _ = _dispatch(dev_run, '抽卡')
    assert event.content == ' 抽卡', event.content


# ---------------------------------------------------------------------------
# 3. 空前缀 → 等于不需要前缀
# ---------------------------------------------------------------------------


def test_empty_prefix_lets_bare_command_work(data_dir, dev_run):
    """``prefix: ''``：裸 ``抽卡`` 直接触发（老行为）。"""
    _set('')
    report = _run(dev_run.run_one('抽卡', 'prefix-user'))
    assert report['handler'] == '抽卡', report
    assert report['big_images'] >= 1, report['describe']
    # 带斜杠的写法也照旧能用（原正则的 ^/? 本来就允许）
    slashed = _run(dev_run.run_one('/抽卡', 'prefix-user'))
    assert slashed['handler'] == '抽卡', slashed


def test_empty_prefix_does_not_rewrite_content(data_dir, dev_run):
    """空前缀时拦截器什么都不改。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('')
    event = _load_dev_run().FakeEvent('抽卡', uid='unit-user')
    assert _run(prefix_handler.command_prefix(event)) is False
    assert event.content == '抽卡'


# ---------------------------------------------------------------------------
# 4. 前缀之间互不相认
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('prefix,command,should_work', [
    ('#', '#抽卡', True),
    ('#', '100抽卡', False),
    ('100', '100抽卡', True),
    ('100', '#抽卡', False),
    ('你好', '抽卡', False),
    ('抽卡', '你好抽卡', False),
])
def test_prefixes_do_not_cross(data_dir, dev_run, prefix, command, should_work):
    """只认当前配置的那一个前缀。"""
    _set(prefix)
    event, _ = _dispatch(dev_run, command)
    if should_work:
        assert event.images, f'{command} 应该触发（prefix={prefix!r}）'
    else:
        assert not event.images and not event.replies, \
            f'{command} 不该触发（prefix={prefix!r}）：{_replies(event)}'


# ---------------------------------------------------------------------------
# 5. 拦截器 / 文案 / 配置 单元级断言
# ---------------------------------------------------------------------------


def test_interceptor_strips_prefix(data_dir):
    """拦截器把 ``你好抽卡`` 改写成 ``抽卡``，并且总是返回 False（继续分发）。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('你好')
    event = _load_dev_run().FakeEvent('你好抽卡', uid='unit-user')
    assert _run(prefix_handler.command_prefix(event)) is False
    assert event.content == '抽卡', event.content
    assert event.replies == []                     # 不再有任何"请加前缀"提示


def test_interceptor_leaves_non_command_alone(data_dir):
    """不是本插件指令的消息，正文一个字节都不改。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('你好')
    for text in ('今天天气不错', '我买了一台电脑', '大家晚上好', '抽卡吧', '#抽卡'):
        event = _load_dev_run().FakeEvent(text, uid='unit-user')
        assert _run(prefix_handler.command_prefix(event)) is False
        assert event.content == text, (text, event.content)


def test_interceptor_skips_button_callback(data_dir):
    """按钮回调的 data（``bc:draw``）不参与前缀处理。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    _set('你好')
    event = _load_dev_run().FakeEvent('bc:draw', uid='unit-user',
                                      event_type='INTERACTION_CREATE')
    assert _run(prefix_handler.command_prefix(event)) is False
    assert event.content == 'bc:draw'


@pytest.mark.parametrize('text', ['抽卡', '/抽卡', '抽卡 ', '查卡 001', '我的拍卖', 'draw', '?'])
def test_is_bare_command_true(data_dir, text):
    """这些是"本插件的指令词"（不带前缀）。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    assert prefix_handler.is_bare_command(text), text


@pytest.mark.parametrize('text', ['今天天气不错', '抽卡吧', '我买了一台电脑', '', '   ', '100抽卡'])
def test_is_bare_command_false(data_dir, text):
    """这些不是本插件的指令词（不该被屏蔽）。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    assert not prefix_handler.is_bare_command(text), text


def test_is_bare_command_keeps_single_punctuation(data_dir):
    """``?`` 本身就是 /帮助 的别名（同时又像句末标点），必须仍被认出来。"""
    from plugins.bcards100.handlers import prefix as prefix_handler

    for text in ('?', '帮助？', '帮助。', '抽卡！'):
        assert prefix_handler.is_bare_command(text), text
    # 全角问号不是指令（原正则只认半角 ?），不该被屏蔽
    assert not prefix_handler.is_bare_command('？')


def test_command_words_match_real_handlers(data_dir, dev_run):
    """词表不能和真实 handler 漂移：每个词都得能被某个 ``@handler`` 正则命中。"""
    from core.plugin import decorators

    from plugins.bcards100.handlers import prefix as prefix_handler

    patterns = [entry['compiled'] for entry in decorators._pending_handlers
                if 'bcards100' in getattr(entry['func'], '__module__', '')]
    assert patterns, '没有取到本插件的 handler 正则'
    stale = [word for word in prefix_handler.COMMAND_WORDS
             if not any(pattern.search(word) for pattern in patterns)]
    assert not stale, f'这些词已经不对应任何指令了，请更新 COMMAND_WORDS：{stale}'


def test_help_mentions_current_prefix(data_dir):
    """帮助正文里写「当前指令前缀：你好，例如 你好抽卡」，示例也跟着前缀走。"""
    from plugins.bcards100.handlers import texts

    lines = texts.help_lines('你好')
    assert any('当前指令前缀：你好，例如 你好抽卡' in line for line in lines), lines
    assert any(line.startswith('你好抽卡') for line in lines), lines
    assert any('你好奖杯 你好等级' in line for line in lines), lines
    # 分隔用的 "/"（两边都是空格）不该被当成指令前缀改写
    assert any('免费基础包 / 黄金包' in line for line in lines), lines
    # 不该再出现任何"请加前缀"式的被动提示
    assert not any('请加指令前缀' in line for line in lines), lines

    plain = texts.help_lines('')
    assert any('当前指令前缀：无' in line for line in plain), plain
    assert any(line.startswith('抽卡 ') for line in plain), plain


def test_config_only_has_prefix(data_dir):
    """配置里只剩 ``command.prefix``（``require_prefix`` 已废弃，避免混淆）。"""
    from plugins.bcards100 import runtime

    assert runtime.DEFAULT_CONFIG['command'] == {'prefix': '/'}
    assert 'require_prefix' not in runtime.DEFAULT_CONFIG['command']
    comments = runtime.CONFIG_COMMENTS['command']
    assert 'prefix' in comments and 'require_prefix' not in comments
    assert runtime.config_get('command.prefix') == '/'
    # 文案里也不该再有"请加前缀"这类被动提示
    from plugins.bcards100.handlers import texts

    assert not hasattr(texts, 'PREFIX_REQUIRED')
