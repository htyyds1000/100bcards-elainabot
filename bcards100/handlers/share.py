"""礼物码 / 分享卡 / 存档导入导出（都是"轻"指令，动作函数仍在 _cmd().py）。

拆出来的原因：这几条指令涉及用户之间传数据（礼物码、存档文本），
以后要加防刷、限频、审计时只改这里，不碰主玩法指令。
"""

from __future__ import annotations

from core.plugin.decorators import handler


def _cmd():
    """惰性拿 commands 模块（顶层 import 会和 handlers/__init__ 形成循环）。"""
    from . import commands as module
    return module



@handler(r'^/?(?:礼物|领取礼物|gift)(?:\s+([0-9A-Za-z\-]{10,}))?$',
         name='礼物', desc='用礼物码领卡')
@_cmd().guard
async def cmd_gift(event, match):
    await _cmd().act_gift(event, match.group(1) if match else None)


#: 图片消息 → 礼物码（原版"从相册导入"的等价能力）在 :mod:`handlers.image` 里，
#: 解出码之后同样走上面的 ``act_gift``，保证两条入口只有一套领取逻辑。


@handler(r'^/?(?:分享|分享卡|share)(?:\s+(\S+))?$', name='分享', desc='把一张卡送出去（生成礼物码，你会失去它）')
@_cmd().guard
async def cmd_share(event, match):
    await _cmd().act_share(event, match.group(1) if match else None)


@handler(r'^/?(?:导出|导出存档|export)$', name='导出存档', desc='导出存档文本')
@_cmd().guard
async def cmd_export(event, match):
    await _cmd().act_export(event)


@handler(r'^/?(?:导入|导入存档|import)\s+([\s\S]+)$', name='导入存档', desc='导入存档文本')
@_cmd().guard
async def cmd_import(event, match):
    await _cmd().act_import(event, match.group(1) if match else None)
