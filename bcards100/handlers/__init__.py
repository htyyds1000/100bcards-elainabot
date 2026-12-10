"""handler 子模块入口。

框架只执行包式插件的 ``main.py``，所以这里显式导入所有注册项：
导入即完成 ``@handler`` / ``@register_route`` 的注册，顺序按"底层 → 上层"。
"""

from __future__ import annotations

from . import buttons, texts  # noqa: F401  （文案与键盘，先导入便于其它模块使用）
from . import prefix  # noqa: F401  （指令前缀拦截器：剥离/提示统一前缀，不注册 handler）
from . import commands  # noqa: F401  （指令，顺带定义共用动作函数）
from . import shop  # noqa: F401  （金币商店：/商店 /买 + bc:shop / bc:buy）
from . import auction  # noqa: F401  （拍卖行：/拍卖 /出价 /拍卖行 + 后台结算任务）
from . import login  # noqa: F401  （网页登录：私聊 /登录 拿带 token 的链接；6 位码兼容）
from . import share  # noqa: F401  （礼物码 / 分享 / 导入导出等轻指令）
from . import image  # noqa: F401  （图片 → 礼物码，等价的"从相册导入"）
from . import interactions  # noqa: F401  （按钮回调统一入口）
from . import web  # noqa: F401  （Web 预览页、网页登录/存档托管、/api/ext 路由）
from .web import register as register_web  # noqa: F401
from .web import unregister as unregister_web  # noqa: F401

__all__ = [
    'buttons',
    'texts',
    'prefix',
    'commands',
    'shop',
    'auction',
    'login',
    'share',
    'image',
    'interactions',
    'web',
    'register_web',
    'unregister_web',
]
