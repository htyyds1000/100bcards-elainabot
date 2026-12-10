#!/usr/bin/env python3
"""无 QQ 环境的自测工具：假 event 跑通指令，图片落到 ``data/dev_out/*.png``。

用法（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 plugins/bcards100/tools/dev_run.py --cmd "/帮助"
    python3 plugins/bcards100/tools/dev_run.py --cmd "/抽卡" --uid dev-user
    python3 plugins/bcards100/tools/dev_run.py --all          # 一次跑完常用指令
    python3 plugins/bcards100/tools/dev_run.py --btn "bc:draw"  # 模拟按钮回调

它会把插件模块按框架的方式导入（``core.plugin.context.ctx`` 留空 →
``runtime`` 自动退化到插件自己的 ``data/``），然后用最小假 event 分发到
``@handler`` 注册的处理器，最后断言"有图片输出且 > 20KB"。
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
import time
import traceback

# ---- 让脚本能直接运行：把仓库根目录放进 sys.path ----
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

PLUGIN_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
#: 图片最小字节数（验收标准：> 20KB 才算真的画出来了）
MIN_IMAGE_BYTES = 20 * 1024

DEFAULT_COMMANDS = ('/帮助', '/抽卡', '/市场', '/图鉴')
#: 这些指令必须以"图片 > 20KB"的形态交付（验收标准）
IMAGE_REQUIRED = ('/帮助', '/抽卡', '/市场', '/图鉴', '/卡包', '/奖杯', '/等级', '/我的',
                  '/设置', '/分享', '/查卡', 'bc:draw', 'bc:market', 'bc:binder')


# ---------------------------------------------------------------------------
# 假 event：只实现 handler 真正会用到的字段与方法
# ---------------------------------------------------------------------------


class FakeSender:
    """``event.sender`` 的最小替身。

    提供 ``upload_media_image``，这样自测会走真实的 Markdown 发送路径
    （图片内联 + 代码块 + 键盘同一条消息）；想测回退路径时用 ``--no-md``。
    """

    def __init__(self, allow_markdown: bool = True):
        self.allow_markdown = allow_markdown

    async def upload_media_image(self, image, file_name='card.png', **kwargs):
        if not self.allow_markdown:
            return None
        return {'url': 'qqbot-media://image/v1/fake-' + str(len(image)),
                'image_id': 'fake', 'ttl': 7776000}

    async def upload_media_image(self, *args, **kwargs):
        return None

    def __getattr__(self, item):
        async def _missing(*args, **kwargs):
            return None

        return _missing


class FakeEvent:
    """最小事件对象：足够跑通指令、按钮回调与导出。"""

    def __init__(self, content: str = '', *, uid: str = 'dev-user', group: bool = True,
                 event_type: str = 'GROUP_AT_MESSAGE_CREATE', owner: bool = True):
        self.content = content
        self.raw_content = content
        self.event_type = event_type
        self.appid = 'dev-appid'
        self.user_id = uid
        self.raw_user_id = uid
        self.user_openid = uid
        self.username = '自测用户'
        self.member_nickname = '自测用户'
        self.group_id = 'dev-group' if group else None
        self.is_group = group
        self.is_direct = not group
        self.is_channel = False
        self.is_interaction = event_type == 'INTERACTION_CREATE'
        self.is_lifecycle = False
        self.is_bot = False
        self.is_at_self = group
        self.chat_type = 'group' if group else 'direct'
        self.message_id = f'dev-{int(time.time() * 1000)}'
        self.message_reference_id = ''
        self.sender = FakeSender(allow_markdown=not getattr(self, '_no_md', False))
        self.error = None
        # 自测工具专用：跳过 bot.yaml 的主人判定
        self.is_owner_override = owner
        self.replies: list[dict] = []
        self.images: list[bytes] = []
        self.files: list[str] = []
        self.callback_code = None
        self.buttons: list = []

    # ---- 处理器会调用的方法 ----

    async def reply(self, content=None, buttons=None, **kwargs):
        self.replies.append({'content': content or '', 'buttons': buttons, 'kwargs': kwargs})
        if buttons:
            self.buttons.append(buttons)
        return {'id': f'{self.message_id}-r{len(self.replies)}'}

    async def reply_image(self, image_data, content='', **kwargs):
        data = image_data if isinstance(image_data, (bytes, bytearray)) else str(image_data).encode()
        self.images.append(bytes(data))
        self.replies.append({'content': content or '', 'image_bytes': len(data), 'kwargs': kwargs})
        return {'id': f'{self.message_id}-i{len(self.images)}'}

    async def reply_file(self, file_data, content='', file_name=None, **kwargs):
        self.files.append(str(file_name or file_data))
        self.replies.append({'content': content or '', 'file': str(file_data), 'kwargs': kwargs})
        return {'id': f'{self.message_id}-f{len(self.files)}'}

    async def reply_ark(self, *args, **kwargs):
        return None

    async def reply_card(self, *args, **kwargs):
        return None

    def set_callback_code(self, code: int = 0):
        self.callback_code = code

    def set_ack_timeout(self, seconds: float):
        pass

    async def send_to_group(self, *args, **kwargs):
        return False, {}, {}

    async def send_to_user(self, *args, **kwargs):
        return False, {}, {}


# ---------------------------------------------------------------------------
# 分发
# ---------------------------------------------------------------------------


def _live_entries():
    """注册表里「函数对象仍是其模块属性」的条目（= 当前真正在用的那一批）。"""
    from core.plugin import decorators

    live: dict[str, dict] = {}
    for entry in list(decorators._pending_handlers):
        func = entry['func']
        module_name = getattr(func, '__module__', '')
        if 'bcards100' not in module_name:
            continue
        module = sys.modules.get(module_name)
        if module is None or getattr(module, getattr(func, '__name__', ''), None) is not func:
            continue          # 旧模块实例留下的条目：跳过
        live[getattr(func, '__qualname__', '') or entry.get('name', '')] = entry
    return list(live.values())


def _live_interceptors():
    """拦截器版本的 :func:`_live_entries`（按优先级从高到低）。"""
    from core.plugin import decorators

    live: dict[str, dict] = {}
    for entry in list(decorators._pending_interceptors):
        func = entry['func']
        module_name = getattr(func, '__module__', '')
        if 'bcards100' not in module_name:
            continue
        module = sys.modules.get(module_name)
        if module is None or getattr(module, getattr(func, '__name__', ''), None) is not func:
            continue
        live[getattr(func, '__qualname__', '') or getattr(func, '__name__', '')] = entry
    return sorted(live.values(), key=lambda item: -item.get('priority', 0))


def _revive_handler_modules() -> None:
    """重新导入 handler 模块，让 ``@handler`` 装饰器按当前模块对象重新注册一遍。

    ``main.py``（以及测试夹具）清掉子模块缓存后，注册表里只剩指向旧模块的条目，
    而旧模块用的是上一轮的 ``store`` / ``runtime``（旧数据目录）—— 派发过去就会
    "抽了卡但存档里没有卡"。这里按条目上的模块名重新导入，只重建 handler 那一批，
    **跳过** ``handlers.web``（它会注册路由/页面，重复导入没有好处）。
    """
    import importlib

    from core.plugin import decorators

    names = set()
    for entry in list(decorators._pending_handlers) + list(decorators._pending_interceptors):
        module_name = str(getattr(entry['func'], '__module__', ''))
        if not module_name.startswith('plugins.bcards100.handlers'):
            continue
        if module_name.endswith('handlers.web'):
            continue
        names.add(module_name)
    for module_name in sorted(names):
        try:
            importlib.import_module(module_name)
        except Exception as error:      # 重建失败也不该让工具崩
            print(f'[warn] 重新导入 {module_name} 失败：{error}')


def _collect_handlers():
    """从框架的待注册表里取出本插件注册的处理器（永远取当前活着的那一批）。"""
    picked = _live_entries()
    if not picked or not _live_interceptors():
        _revive_handler_modules()
        picked = _live_entries() or picked
    return picked


async def _run_interceptors(event: FakeEvent) -> str | None:
    """按框架的顺序先跑拦截器；返回终止分发的拦截器名（``None`` = 继续分发）。

    拦截器可以改写 ``event.content``（指令前缀剥离就是这样做的），
    所以必须跑在 handler 匹配之前。
    """
    entries = _live_interceptors()
    if not entries:
        _revive_handler_modules()
        entries = _live_interceptors()
    for entry in entries:
        func = entry['func']
        try:
            result = func(event)
            if asyncio.iscoroutine(result):
                result = await result
        except Exception as error:      # 与框架一致：拦截器抛错只记录，不终止
            print(f'[warn] 拦截器 {getattr(func, "__name__", "?")} 出错：{error}')
            continue
        if result is True:
            return getattr(func, '__name__', '') or '拦截器'
    return None


async def dispatch(event: FakeEvent) -> dict:
    """按框架的匹配规则（拦截器 → 处理器）执行，返回执行信息。"""
    # 拦截器先跑：可能改写 event.content（前缀剥离）或直接终止分发（缺前缀提示）
    blocked = await _run_interceptors(event)
    if blocked:
        return {'ok': True, 'handler': f'拦截器 {blocked}', 'intercepted': True}

    handlers = _collect_handlers()
    candidates = []
    for entry in handlers:
        event_types = entry.get('event_types')
        if event.is_interaction:
            if not event_types or 'INTERACTION_CREATE' not in event_types:
                continue
        elif event_types and 'INTERACTION_CREATE' in event_types and len(event_types) == 1:
            continue
        match = entry['compiled'].search(event.content or '')
        if match is None:
            continue
        candidates.append((entry, match))
    candidates.sort(key=lambda item: -item[0]['priority'])
    if not candidates:
        return {'ok': False, 'reason': '没有匹配的处理器', 'handlers': [e['name'] for e in handlers]}
    entry, match = candidates[0]
    started = time.time()
    try:
        result = entry['func'](event, match)
        if asyncio.iscoroutine(result):
            await result
        return {'ok': True, 'handler': entry['name'], 'ms': int((time.time() - started) * 1000)}
    except Exception as error:
        traceback.print_exc()
        return {'ok': False, 'handler': entry['name'], 'error': str(error)}


# ---------------------------------------------------------------------------
# 输出与断言
# ---------------------------------------------------------------------------


def out_dir() -> str:
    path = os.path.join(PLUGIN_DIR, 'data', 'dev_out')
    os.makedirs(path, exist_ok=True)
    return path


def save_images(event: FakeEvent, label: str) -> list[str]:
    """把本次回复里的图片按顺序存盘，返回路径列表。"""
    stamp = time.strftime('%H%M%S')
    paths = []
    for index, payload in enumerate(event.images, 1):
        path = os.path.join(out_dir(), f'{label}_{stamp}_{index}.png')
        with open(path, 'wb') as fp:
            fp.write(payload)
        paths.append(path)
    return paths


def describe(event: FakeEvent) -> str:
    """把假 event 收到的回复整理成一行人话。"""
    images = ', '.join(f'{len(payload) / 1024:.1f}KB' for payload in event.images) or '无'
    buttons = sum(len(row) for keys in event.buttons for row in keys) if event.buttons else 0
    text = next((item['content'] for item in event.replies if item.get('content')), '')
    text = re.sub(r'\s+', ' ', text)[:80]
    return f'图片 {len(event.images)} 张（{images}）｜按钮 {buttons} 个｜文字：{text}'


def _bare_command(command: str) -> str:
    """去掉配置里的指令前缀和前导 ``/``，得到"光秃秃的指令词"。"""
    text = str(command or '').strip()
    try:
        from plugins.bcards100 import runtime

        current = str(runtime.config_get('command.prefix', '/') or '')
    except Exception:
        current = ''
    if current and text.startswith(current):
        text = text[len(current):].lstrip()
    return text.lstrip('/')


async def run_one(command: str, uid: str, *, interaction: bool = False,
                  expect_silent: bool = False) -> dict:
    """跑一条指令（或按钮数据），返回结果字典。

    ``expect_silent=True`` 表示"这条消息应当完全没有反应"（例如没带指令前缀的
    裸指令）：判定标准变成"无图片 + 无文字回复"。
    """
    event_type = 'INTERACTION_CREATE' if interaction else 'GROUP_AT_MESSAGE_CREATE'
    event = FakeEvent(command, uid=uid, event_type=event_type)
    result = await dispatch(event)
    label = re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]+', '_', command).strip('_')[:24] or 'cmd'
    paths = save_images(event, label)
    big = [payload for payload in event.images if len(payload) > MIN_IMAGE_BYTES]
    text_replies = [item for item in event.replies if (item.get('content') or '').strip()]
    bare = _bare_command(command)
    requires_image = any(bare.startswith(entry.lstrip('/')) for entry in IMAGE_REQUIRED)
    report = {
        'command': command,
        'uid': uid,
        'interaction': interaction,
        'ok': bool(result.get('ok')),
        'handler': result.get('handler'),
        'intercepted': bool(result.get('intercepted')),
        'error': result.get('error'),
        'reason': result.get('reason'),
        'ms': result.get('ms'),
        'images': len(event.images),
        'big_images': len(big),
        'files': len(event.files),
        'paths': paths,
        'describe': describe(event),
        'text_replies': len(text_replies),
        'requires_image': requires_image,
        'expect_silent': expect_silent,
        # 验收口径：要静默的必须啥都没有；需要出图的必须有大图；纯文字指令有明确回复即可
        'passed': (
            not event.images and not text_replies if expect_silent
            else bool(big) if requires_image
            else (bool(big) or bool(text_replies))
        ),
    }
    if interaction and event.callback_code is None:
        report['passed'] = False
        report['reason'] = '按钮回调没有 set_callback_code'
    return report


async def main_async(args) -> int:
    # 导入插件（等于框架的 load 过程：配置默认值、注册 handler 与 Web 页面）
    import plugins.bcards100.main  # noqa: F401

    if args.data_dir:
        from plugins.bcards100 import runtime

        runtime.set_data_dir(args.data_dir)
        # 重新加载，让 store / 渲染缓存指向新目录
        import importlib

        import plugins.bcards100.game.api as api_module
        import plugins.bcards100.game.store as store_module

        api_module.forget_modules()
        importlib.reload(store_module)

    targets: list[tuple[str, bool, bool]] = []
    for command in args.cmd or []:
        targets.append((command, False, False))
    for command in getattr(args, 'silent', None) or []:
        targets.append((command, False, True))
    for data in args.btn or []:
        targets.append((data, True, False))
    if args.all or not targets:
        targets = [(command, False, False) for command in DEFAULT_COMMANDS]

    print(f'插件目录：{PLUGIN_DIR}')
    print(f'图片输出：{out_dir()}')
    print(f'用户：{args.uid}　目标：{len(targets)} 条\n')

    failures = 0
    for command, interaction, expect_silent in targets:
        report = await run_one(command, args.uid, interaction=interaction,
                              expect_silent=expect_silent)
        if expect_silent:
            status = '✅ 静默' if report['passed'] else '❌ 有反应（本该静默）'
        else:
            status = '✅ 通过' if report['passed'] else '❌ 未通过'
        if not report['passed']:
            failures += 1
        print(f'[{status}] {command}  →  {report["handler"] or report.get("reason") or "?"}'
              f'（{report.get("ms")} ms）')
        print(f'          {report["describe"]}')
        if report.get('error'):
            print(f'          错误：{report["error"]}')
        for path in report['paths']:
            print(f'          → {path}')
        if report['images'] and not report['big_images']:
            print(f'          ⚠️ 图片都没超过 {MIN_IMAGE_BYTES // 1024}KB，可能是降级空图')
        if report['expect_silent']:
            print('          （预期静默：不带指令前缀的消息既不回复也不执行）')
        elif not report['images'] and not report['requires_image']:
            print('          （纯文字指令，不要求出图）')
        print()

    print(f'合计：{len(targets)} 条，失败 {failures} 条')
    return 0 if failures == 0 else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description='1000亿分之一：无 QQ 环境自测（假 event 跑指令，图片写到 data/dev_out/）')
    parser.add_argument('--cmd', action='append', metavar='指令',
                        help='要执行的指令，可重复，例如 --cmd "/抽卡"')
    parser.add_argument('--silent', action='append', metavar='指令',
                        help='应当完全静默的指令（不出图、不回复），可重复，'
                             '例如 --silent "抽卡"（没带指令前缀的裸指令）')
    parser.add_argument('--btn', action='append', metavar='按钮数据',
                        help='模拟按钮回调，例如 --btn "bc:draw"')
    parser.add_argument('--uid', default='dev-user', help='存档用户 ID（默认 dev-user）')
    parser.add_argument('--all', action='store_true', help='跑一遍常用指令（默认行为）')
    parser.add_argument('--data-dir', default=None,
                        help='覆盖数据目录（默认插件 data/，传临时目录可避免污染真实存档）')
    args = parser.parse_args(argv)
    return asyncio.run(main_async(args))


if __name__ == '__main__':
    raise SystemExit(main())
