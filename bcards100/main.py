"""《1000亿分之一》ElainaBot v2 插件入口。

职责只有"接入与基础设施"：
* 声明插件元数据、生成默认配置（带中文注释）
* 预加载数据表与字体、暖机一张卡（避免第一条指令等太久）
* 导入 handlers 子模块（指令 / 按钮回调 / Web 预览页）
* 卸载时关闭 sqlite、取消后台任务、注销 Web 页面与路由

玩法数值由 ``game/`` 下的模块提供（并行开发），本插件通过 ``game/api.py``
统一调用，模块缺失时自动降级，不会因为别人还没写完就加载失败。
"""

from __future__ import annotations

import asyncio

import core.plugin.context as plugin_context
from core.plugin.decorators import on_load, on_unload

from . import runtime

__plugin_meta__ = {
    'name': '1000亿分之一',
    'version': '0.1.0',
    'author': 'bcards100',
    'description': (
        '把 1000亿分之一（1 in 100 Billion）卡牌玩法搬进 QQ：'
        '抽卡、卡包、15 分钟市场、图鉴、奖杯、等级、礼物码与分享卡，'
        '卡面用 Pillow 逐像素复刻原版。'
    ),
    'github': 'https://github.com/eric-thy/100bcards',
    'license': 'MIT',
}

#: 框架在导入插件前注入的上下文（框架外运行为 None，见 runtime.ctx()）
ctx = plugin_context.ctx

# ---- 热重载修复：清掉本插件自己的子模块缓存 ----------------------------------
# 框架热重载时只按 `plugins.<插件名>.` 前缀清理 sys.modules。若目录曾经改名
# （或上次加载中途失败），我们的 handlers 子模块会残留在 sys.modules 里，
# 于是 `from . import handlers` 直接命中缓存、**不会重新执行 @handler 装饰器**，
# 结果就是"插件加载成功但 0 个处理器、指令毫无反应且不报错"。
# 这里主动清掉自身子模块，保证每次 reload 都重新注册。
import sys as _sys  # noqa: E402

_pkg = __name__
if not hasattr(_sys.modules.get(_pkg), '__path__'):      # __name__ 是 ...main 时取包名
    _pkg = _pkg.rsplit('.', 1)[0]
_self_name = __name__
for _name in [m for m in list(_sys.modules)
              if m.startswith(_pkg + '.') and m != _self_name]:
    del _sys.modules[_name]
# `from . import handlers` 会先查父包上的同名属性；属性还在就不会重新导入，
# 所以必须把父包里缓存的子模块属性一起删掉。
_parent = _sys.modules.get(_pkg)
if _parent is not None:
    for _attr in ('handlers', 'game', 'render', 'runtime'):
        if hasattr(_parent, _attr):
            delattr(_parent, _attr)

# ---- 显式导入处理器（框架只执行入口文件，子模块必须在这里导入）----
try:
    from . import handlers  # noqa: E402,F401  （包内 __init__ 统一注册所有 handler）
    from .handlers import web  # noqa: E402  （Web 预览页的注册/注销）
except ImportError as error:  # 目录名非法时的清晰提示
    raise RuntimeError(
        '插件目录名必须是合法的 Python 标识符（只能是 ASCII 字母/数字/下划线，且不能以数字开头）。'
        f'当前导入失败：{error}。'
        '如果你是从 GitHub 下载的 zip，请只把内层的 bcards100 目录复制到 ElainaBot 的 plugins/ 下，'
        '最终路径必须是 plugins/bcards100/main.py；'
        '例如：cp -r 100bcards-elainabot-main/bcards100 <ElainaBot>/plugins/  '
        '或 cd <ElainaBot>/plugins && mv 100bcards-elainabot-main bcards100'
    ) from error
from .game import api as game_api  # noqa: E402
from .game import store as save_store  # noqa: E402
from .render import service as render_service  # noqa: E402

#: 后台任务（目前只用来定期修剪图片缓存，卸载时取消）
_cache_task: asyncio.Task | None = None
#: 缓存修剪间隔（秒）
CACHE_SWEEP_INTERVAL = 600


def _ensure_config() -> dict:
    """生成/补全 ``data/config.yaml``（带中文字段注释）。"""
    current = runtime.ctx()
    if current is not None and hasattr(current, 'ensure_config'):
        return current.ensure_config(runtime.DEFAULT_CONFIG, comments=runtime.CONFIG_COMMENTS)
    return runtime.config()


def _apply_config(config: dict) -> None:
    """把配置同步给渲染服务。"""
    render = (config or {}).get('render') or {}
    render_service.configure(
        card_width=render.get('card_width'),
        share_width=render.get('share_width'),
        show_collect_index=render.get('show_collect_index'),
        show_level=render.get('show_level'),
        cache_mb=render.get('cache_mb'),
    )


async def _cache_sweeper() -> None:
    """定期修剪磁盘缓存，防止 data/cache 无限增长。"""
    while True:
        await asyncio.sleep(CACHE_SWEEP_INTERVAL)
        try:
            await asyncio.to_thread(render_service.cache_stats)
            await asyncio.to_thread(render_service.clear_expired)
        except asyncio.CancelledError:
            raise
        except Exception:
            runtime.log.exception('图片缓存清理失败')


@on_load
async def _on_load() -> None:
    """插件加载：配置 → 数据/字体预热 → 页面注册 → 后台任务。"""
    global _cache_task
    config = _ensure_config()
    _apply_config(config)
    runtime.log.info('1000亿分之一 正在加载：预加载数据与字体…')

    warmup = await asyncio.to_thread(game_api.prewarm)
    render_warm = await asyncio.to_thread(render_service.prewarm)
    if render_warm.get('ok'):
        runtime.log.info(
            f"渲染暖机完成：{render_warm.get('bytes')} 字节 / {render_warm.get('ms')} ms")
    else:
        runtime.log.warning(f"渲染暖机失败：{render_warm.get('error')}")

    readiness = await asyncio.to_thread(game_api.module_ready)
    pending = [name for name, ready in readiness.items() if not ready]
    runtime.log.info(
        '1000亿分之一 已加载'
        + (f'（未就绪模块：{"、".join(pending)}，相关指令走降级路径）' if pending else '（全部模块就绪）')
    )
    if warmup.get('ok'):
        runtime.log.info(f"引擎暖机：{warmup.get('name')} / {warmup.get('ms')} ms")

    try:  # 页面注册在导入期已经做过，这里补一次保证热重载后仍在
        await asyncio.to_thread(web.register)
    except Exception:
        runtime.log.exception('Web 预览页注册失败')

    if _cache_task is None or _cache_task.done():
        _cache_task = asyncio.create_task(_cache_sweeper())


@on_unload
async def _on_unload() -> None:
    """插件卸载：取消任务 → 注销页面 → 关闭 sqlite。"""
    global _cache_task
    if _cache_task is not None:
        _cache_task.cancel()
        try:
            await _cache_task
        except asyncio.CancelledError:
            pass
        except Exception:
            runtime.log.exception('缓存任务退出时出错')
        _cache_task = None
    try:
        web.unregister()
    except Exception:
        runtime.log.exception('Web 预览页注销失败')
    try:
        await asyncio.to_thread(save_store.close)
    except Exception:
        runtime.log.exception('关闭存档库失败')
    runtime.log.info('1000亿分之一 已卸载')


#: 导入期就把 Web 页面注册好（框架要求页面/路由在导入期间注册）
try:
    web.register()
except Exception:  # 框架外导入（单测、dev 工具）也不应该失败
    runtime.log.exception('Web 预览页注册失败（导入期）')

def _dedupe_pending():
    """同一进程内多次导入 main.py 时，避免 handler/hook 重复注册。

    框架每次加载前会清空 `_pending_*`，所以正常路径不会重复；但测试或手动
    import 时可能在一次清空窗口之外又导入一次，导致同名处理器出现两份
    （表现为"取到旧批 handler、写进另一个 store"）。这里按 name+pattern 去重，
    并去掉重复的 on_load/on_unload/interceptor。
    """
    try:
        from core.plugin import decorators as _d
    except Exception:
        return
    for attr, key_of in (
        ('_pending_handlers', lambda it: (it['name'], it['pattern'])),
        ('_pending_on_load', lambda it: id(it[0])),
        ('_pending_on_unload', lambda it: id(it[0])),
        # 注意：拦截器条目是 dict（decorators.interceptor 注册的），不是 (func, is_coro) 元组
        ('_pending_interceptors', lambda it: (getattr(it['func'], '__name__', ''),)),
    ):
        items = getattr(_d, attr, None)
        if not items:
            continue
        seen, kept = set(), []
        for item in items:
            key = key_of(item)
            if key in seen:
                continue
            seen.add(key)
            kept.append(item)
        items[:] = kept


_dedupe_pending()
