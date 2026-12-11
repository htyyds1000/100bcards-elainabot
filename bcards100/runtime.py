"""插件运行时辅助：上下文、配置、数据目录与日志代理。

框架加载插件前会把 ``core.plugin.context.ctx`` 设成本插件的 ``PluginContext``。
在没有框架的环境里（``tools/dev_run.py``、pytest、``python3 -c "import plugins.bcards100.main"``）
``ctx`` 为 ``None``，本模块会自动退化成"直连插件目录 ``data/``"的本地模式：
配置照样能读能写（默认值 + 中文注释），日志落到标准 ``logging``，
因此插件的任何模块都可以在框架外被导入和测试。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from copy import deepcopy

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DATA_DIR = os.path.join(PLUGIN_DIR, 'data')

#: 默认配置（与 ``data/config.yaml`` 一一对应；ensure_config 只补顶层键，
#: 嵌套缺失键由 :func:`config` 在内存里补齐，不会改写用户已有的值）
DEFAULT_CONFIG = {
    'enabled': True,
    'render': {
        'card_width': 760,
        'share_width': 600,
        'show_collect_index': True,
        'show_level': False,
        'cache_mb': 64,
    },
    'gameplay': {
        'base_pack_size': 0,
        'market_refresh_hint': True,
    },
    'gift': {
        'daily_limit': 3,
    },
    # 网页部署在 GitHub Pages 等外部域名时，把来源写进白名单（精确匹配，不带结尾斜杠）
    'web': {
        'allowed_origins': ['https://htyyds1000.github.io'],
        # 网页地址：`/登录` 回复的登录链接就是「这个地址 + #token=<令牌>」。
        # 必须是玩家手机能打开的 **https** 地址，结尾斜杠可有可无（代码会补齐）。
        'site_url': 'https://htyyds1000.github.io/100bcards-elainabot/',
        # 网页左上角头像用的 QQ 官号 AppID（q.qlogo.cn/qqapp/<appid>/<openid>/100）。
        # 默认 102000590 = 本机器人；换成别的机器人就改这里（接口会把值下发到 config.js）。
        'qlogo_appid': 102000590,
    },
    'shop': {
        # 卡包售价（金币）：键可以是卡包 key（'cnRare'）也可以是档位（'normal'/'blue'…），
        # 没配置的卡包按档位默认价兜底（见 game/shop.DEFAULT_PRICES）
        'prices': {},
    },
    # 抽卡安全（S1：随机数租约 + 服务端回放验算，方案见 docs/PLAN_SECURE.md）
    'security': {
        # 抽卡随机数租约的有效期（秒）：网页领到 seed 后应在这段时间内开包并上传存档。
        # 30 分钟：新建号打开页面时会**预抽**首包（原版行为），玩家可能过一会儿才撕包；
        # 租约失效时服务端不认这一包 —— 卡包还在（写档前先回放，回放不了就不落库），
        # 刷新页面重开一次即可，不会丢包。
        'lease_ttl': 1800,
        # 严格模式：true 时"无法判定"的写回（租约无法回放、无租约但存档异常增长）直接拒绝；
        # false（默认）只写 suspicious / cheat_rejected 日志并放行，便于先观察。
        # 注意：默认口径的强制来自下面的 require_lease_for_draw，不依赖这一项。
        'strict': False,
        # 抽卡必须带租约（S3 起默认 **true**）：网页上传存档时，如果客户端声称
        # "多抽到了卡"却没有有效租约，服务端**一律不认**这批卡（以服务端存档为准），
        # 并记一条 draw_without_lease 审计。改成 false = 调试口径：退回"校验 + 钳制"
        # 的有界接受（只记日志不丢弃），用于上线观察期或应急回滚。
        'require_lease_for_draw': True,
        # 回放结果与客户端所报不一致时怎么办：
        #   'replay'（默认）= 以服务端回放为准（改本地数据加的卡一张都不算）；
        #   'bounded'      = 退回"校验 + 钳制"的有界接受（宁可放过也不删玩家真抽到的卡），
        #                    用于线上发现"回放结果与玩家看到的不一样"比例异常时止血
        'replay_mismatch': 'replay',
        # 无租约写回时：卡包总数净增超过这个值就记一条 suspicious（0 = 任何净增都记）
        'suspicious_packs': 0,
        # 无租约写回时：收藏净增超过这个值就记一条 suspicious（0 = 任何净增都记）
        'suspicious_keys': 0,
        # S2（存档增量校验，见 game/validate.py）：单次上传允许的 draws 增量上限，
        # 超过的部分按这个值算（防止"改 localStorage 把开包数刷到 999999"再换卡）
        'max_draw_delta': 50,
        # 每次钳制都记一条 save_corrected 审计日志（谁被削了什么），排查用
        'log_violations': True,
        # 过渡期放宽：服务端还没有抽卡租约记账（S1）时，把本次 draws 的合法增量
        # 也算进"哪些卡是服务端认的"。S1 的抽卡结算开始记账后自动失效。
        'draw_slack': True,
    },
    'auction': {
        # 拍卖时长（小时，1~168）：默认 24 小时（86400 秒）
        'hours': 24,
        # 每次加价的最小幅度（金币）
        'min_step': 1,
        # 成交税，0.05 表示抽 5%（默认不收税）
        'fee_rate': 0.0,
        # 后台结算任务的扫描间隔（秒）
        'interval': 60,
    },
    # 管理后台（``/api/ext/bcards100/admin/**``）允许访问的开发者 openid 白名单。
    # 除了面板登录态之外**必须**再命中这里；空列表 = 谁都不能用（后台显示"无权访问"）。
    'admin': {
        'openids': ['471BF80F2980B9BFD1B9A5E712ECA413'],
    },
    'owner_only_admin': True,
}

#: ``config.yaml`` 的中文字段注释（写盘时使用，框架的 save_config 支持嵌套写法）
CONFIG_COMMENTS = {
    'enabled': '插件总开关；false 时所有指令只回复维护提示',
    'render': {
        '__desc__': '渲染设置',
        'card_width': '卡面渲染宽度（像素），建议 640 / 760 / 900 / 1080',
        'share_width': '分享卡宽度（像素），原版 600',
        'show_collect_index': '卡面是否显示收藏序号（同人同月龄只算一张）',
        'show_level': '卡面是否显示等级标记',
        'cache_mb': '图片缓存上限（MB），同时约束内存与磁盘缓存',
    },
    'gameplay': {
        '__desc__': '玩法设置',
        'base_pack_size': '一次 /抽卡 连开几个基础包（1~5），0 表示按卡包自带张数',
        'market_refresh_hint': '市场消息里是否提示下次刷新倒计时',
    },
    'gift': {
        '__desc__': '礼物设置',
        'daily_limit': '每人每天最多领取几份礼物（原版 3）',
    },
    'web': {
        '__desc__': '网页（GitHub Pages 上的游戏页面 + 本插件提供的接口）',
        'allowed_origins': (
            '跨域白名单：填网页所在的「源」（协议 + 域名 + 可选端口，不带仓库路径、'
            '不带结尾斜杠），例如 https://htyyds1000.github.io'
        ),
        'site_url': (
            '网页地址：QQ 里发 /登录 时回复的登录链接 = 这个地址 + #token=<令牌>；'
            '默认是 GitHub Pages 上那份，写自己的域名也行（结尾斜杠可有可无）'
        ),
        'qlogo_appid': (
            '网页左上角头像的 QQ 官号 AppID（头像地址 q.qlogo.cn/qqapp/<appid>/<openid>/100），'
            '默认 102000590；换成别的机器人再改这里'
        ),
    },
    'shop': {
        '__desc__': '卡包商店（金币；依赖框架 modules/economy，缺模块时商店不可用）',
        'prices': (
            '卡包售价（金币）：键写卡包 key（如 cnRare）或档位（normal/blue/purple/gold/'
            'mega/superRare/past/namesake）；没写的按档位默认价（基础包 10、'
            '国家/时代/主题 40、稀有 120、高级 400、超大稀有 800、超稀有 400、'
            '黄金/名人 1200、前世/同名 60）'
        ),
    },
    'security': {
        '__desc__': '抽卡与存档安全（S1 随机数租约 + 回放 / S2 存档增量校验）',
        'lease_ttl': '抽卡随机数租约的有效期（秒，默认 1800）：网页领到 seed 后应在这段时间内开包并上传存档',
        'strict': (
            '严格模式：true 时任何"无法解释的存档增量"（多出来的卡/包/等级/宝箱…）'
            '直接拒绝写库并回权威存档；false（默认）只按服务端重算的值修正并记审计日志'
        ),
        'require_lease_for_draw': (
            '抽卡必须带租约（默认 true）：网页上传存档时若客户端声称抽到了卡却没有有效'
            '租约，服务端一律不认这批卡（以服务端存档为准）并记 draw_without_lease；'
            '设成 false 是调试口径 —— 退回"校验 + 钳制"的有界接受，只记日志不丢弃'
        ),
        'replay_mismatch': (
            '回放结果与客户端所报不一致时：replay（默认）以服务端回放为准；bounded 退回'
            '"校验 + 钳制"的有界接受（保玩家真抽到的卡，代价是放宽一点）。线上发现回放'
            '与玩家所见不一致的比例异常时改成 bounded 即可止血'
        ),
        'suspicious_packs': '无租约写回时，卡包总数净增超过这个值就记一条 suspicious 日志（0 = 任何净增都记）',
        'suspicious_keys': '无租约写回时，收藏净增超过这个值就记一条 suspicious 日志（0 = 任何净增都记）',
        'max_draw_delta': '单次上传允许的 draws 增量上限（超出部分按这个值算），默认 50',
        'log_violations': '每次修正存档都记一条 save_corrected 审计日志（谁被削了什么）',
        'draw_slack': '过渡期放宽：服务端还没有抽卡租约记账时，把本次 draws 的合法增量也算进"服务端认的卡"',
    },
    'auction': {
        '__desc__': '拍卖行（金币；依赖框架 modules/economy，缺模块时拍卖不可用）',
        'hours': '拍卖时长（小时，1~168，默认 24 小时 = 86400 秒）',        'min_step': '每次加价的最小幅度（金币，默认 1）',
        'fee_rate': '成交税，0.05 表示抽 5%（默认 0 不收税）',
        'interval': '后台结算任务的扫描间隔（秒，默认 60）',
    },
    'admin': {
        '__desc__': '管理后台（网页面板里的「1000亿分之一 · 管理」页）',
        'openids': (
            '允许访问管理后台的开发者 openid 白名单（列表）；除了面板登录态之外必须'
            '再命中这里，不在名单里的一律 403。留空列表 = 谁都不能用'
        ),
    },
    'owner_only_admin': '/设置 /导出 等管理指令是否仅机器人主人可用',
}

_LOCAL_LOGGER_NAME = 'plugin.bcards100'
_config_lock = threading.RLock()
_config_cache: dict | None = None
_config_ts = 0.0
_CONFIG_TTL = 3.0  # 秒：配置读取缓存，避免每条指令都读盘
_data_dir_override: str | None = None
_local_logger: logging.Logger | None = None


# ---------------------------------------------------------------------------
# 上下文
# ---------------------------------------------------------------------------


PLUGIN_NAME = os.path.basename(PLUGIN_DIR)
_cached_ctx = None


def set_ctx(value) -> None:
    """手动指定上下文（自测工具 / 单测用）。"""
    global _cached_ctx
    _cached_ctx = value


def ctx():
    """当前插件的 ``PluginContext``；框架外运行时返回 ``None``。

    注意：框架在插件加载结束后会把 ``core.plugin.context.ctx`` 置回 ``None``，
    所以这里在第一次拿到"属于自己的上下文"时就缓存下来 —— 否则运行期
    （handler 真正执行的时候）会拿不到 ``ctx.log`` / ``data_dir``。
    """
    global _cached_ctx
    try:
        from core.plugin import context as plugin_context
    except Exception:  # 没有框架源码（极端情况）
        return _cached_ctx
    current = getattr(plugin_context, 'ctx', None)
    if current is not None:
        name = getattr(current, 'name', '') or ''
        root = os.path.abspath(getattr(current, '_root_dir', '') or '')
        # 只认本插件的上下文（多插件依次加载时不要抢别人的）
        if name == PLUGIN_NAME or root == PLUGIN_DIR:
            _cached_ctx = current
            return current
        return _cached_ctx
    return _cached_ctx


def get_logger():
    """框架内返回 ``ctx.log``，框架外返回本模块的 ``logging`` 记录器。"""
    global _local_logger
    current = ctx()
    logger = getattr(current, 'log', None) if current is not None else None
    if logger is not None:
        return logger
    if _local_logger is None:
        logger = logging.getLogger(_LOCAL_LOGGER_NAME)
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter('[%(levelname)s] %(name)s: %(message)s'))
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            logger.propagate = False
        _local_logger = logger
    return _local_logger


class _LogProxy:
    """``runtime.log.info(...)`` 永远可用，内部自动在 ctx.log / logging 之间切换。"""

    __slots__ = ()

    def __getattr__(self, item):
        return getattr(get_logger(), item)


log = _LogProxy()


# ---------------------------------------------------------------------------
# 数据目录
# ---------------------------------------------------------------------------


def set_data_dir(path) -> None:
    """覆盖数据目录（测试与 dev 工具用；默认是插件目录下的 ``data/``）。"""
    global _data_dir_override, _config_cache, _config_ts
    with _config_lock:
        _data_dir_override = os.path.abspath(str(path)) if path else None
        _config_cache = None
        _config_ts = 0.0


def data_dir() -> str:
    """数据目录的绝对路径，并保证它存在。"""
    if _data_dir_override:
        path = _data_dir_override
    else:
        current = ctx()
        path = getattr(current, 'data_dir', None) or DEFAULT_DATA_DIR
    os.makedirs(path, exist_ok=True)
    return path


def data_path(filename: str, *, mkdir: bool = True) -> str:
    """数据目录下的文件路径；``mkdir=True`` 时顺带创建其父目录。"""
    path = os.path.join(data_dir(), filename)
    if mkdir:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
    return path


def resource_path(filename: str) -> str:
    """插件资源文件（``assets/`` 等）的绝对路径。"""
    current = ctx()
    if current is not None and hasattr(current, 'get_resource_path'):
        return current.get_resource_path(filename)
    return os.path.join(PLUGIN_DIR, filename)


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def _deep_fill(defaults, current):
    """用默认值补齐 ``current`` 缺失的嵌套键（返回新 dict，不改动 defaults）。"""
    result = deepcopy(defaults)
    if isinstance(current, dict):
        for key, value in current.items():
            if isinstance(result.get(key), dict) and isinstance(value, dict):
                result[key] = _deep_fill(result[key], value)
            else:
                result[key] = value
    return result


def _render_yaml_lines(lines, data, comments, indent=0):
    """把 dict 渲染成带 ``#`` 注释的 YAML 行（仅用于本地模式写默认配置）。"""
    prefix = '  ' * indent
    for key, value in data.items():
        comment = comments.get(key, '') if isinstance(comments, dict) else ''
        if isinstance(value, dict):
            sub = comments.get(key) if isinstance(comments, dict) else None
            if isinstance(comment, str) and comment:
                lines.append(f'{prefix}# {comment}')
            elif isinstance(sub, dict) and sub.get('__desc__'):
                lines.append(f'{prefix}# {sub["__desc__"]}')
            if not value:  # 空表写成 `{}`，否则 YAML 读回来是 None（例如 shop.prices）
                lines.append(f'{prefix}{key}: {{}}')
                continue
            lines.append(f'{prefix}{key}:')
            _render_yaml_lines(lines, value, sub if isinstance(sub, dict) else {}, indent + 1)
            continue
        if isinstance(value, bool):
            text = 'true' if value else 'false'
        elif value is None:
            text = 'null'
        elif isinstance(value, str) and (not value or any(c in value for c in ':#{}[]&*?|>!%@`,\'"')):
            text = f"'{value}'"
        else:
            text = str(value)
        lines.append(f'{prefix}{key}: {text}  # {comment}' if comment else f'{prefix}{key}: {text}')


def _local_config_path() -> str:
    return data_path('config.yaml')


def _local_read_config() -> dict:
    """框架外读取 ``data/config.yaml``；没有 PyYAML 时返回空 dict。"""
    path = _local_config_path()
    if not os.path.isfile(path):
        return {}
    try:
        import yaml
    except Exception:
        log.warning('未安装 PyYAML，框架外模式忽略 data/config.yaml')
        return {}
    try:
        with open(path, encoding='utf-8') as fp:
            return yaml.safe_load(fp) or {}
    except Exception as error:
        log.warning(f'读取配置失败 [config.yaml]: {error}')
        return {}


def _local_ensure_config() -> dict:
    """框架外的 ``ensure_config``：缺文件就带着中文注释写一份默认配置。"""
    path = _local_config_path()
    current = _local_read_config()
    if current:
        return current
    lines: list[str] = ['# 1000亿分之一 插件配置（首次加载时自动生成，可直接改；字段说明见 runtime.DEFAULT_CONFIG）']
    _render_yaml_lines(lines, DEFAULT_CONFIG, CONFIG_COMMENTS)
    try:
        with open(path, 'w', encoding='utf-8') as fp:
            fp.write('\n'.join(lines) + '\n')
        log.info('已生成默认配置: config.yaml')
    except Exception as error:
        log.warning(f'写入默认配置失败: {error}')
    return deepcopy(DEFAULT_CONFIG)


def invalidate_config() -> None:
    """丢弃配置缓存（``/设置`` 写入后调用）。"""
    global _config_cache, _config_ts
    with _config_lock:
        _config_cache = None
        _config_ts = 0.0


def config() -> dict:
    """读取完整配置（默认值 + 用户配置合并），带 3 秒缓存。"""
    global _config_cache, _config_ts
    now = time.monotonic()
    with _config_lock:
        if _config_cache is not None and now - _config_ts < _CONFIG_TTL:
            return _config_cache
        current = ctx()
        if current is not None and hasattr(current, 'ensure_config'):
            data = current.ensure_config(DEFAULT_CONFIG, comments=CONFIG_COMMENTS)
        else:
            data = _local_ensure_config()
        merged = _deep_fill(DEFAULT_CONFIG, data if isinstance(data, dict) else {})
        _config_cache, _config_ts = merged, now
        return merged


def config_get(path: str, default=None):
    """按 ``'render.card_width'`` 形式读取配置项。"""
    value = config()
    for part in str(path).split('.'):
        if not isinstance(value, dict) or part not in value:
            return default
        value = value[part]
    return value


def set_config(path: str, value) -> bool:
    """写回一个配置项到 ``data/config.yaml``（只改这一项）。"""
    keys = [part for part in str(path).split('.') if part]
    if not keys:
        return False
    current = ctx()
    if current is not None and hasattr(current, 'read_config'):
        data = current.read_config() or {}
    else:
        data = _local_read_config() or deepcopy(DEFAULT_CONFIG)
    node = data
    for key in keys[:-1]:
        if not isinstance(node.get(key), dict):
            node[key] = {}
        node = node[key]
    node[keys[-1]] = value
    ok = True
    try:
        if current is not None and hasattr(current, 'save_config'):
            current.save_config(data, comments=CONFIG_COMMENTS)
        else:
            import yaml

            with open(_local_config_path(), 'w', encoding='utf-8') as fp:
                yaml.safe_dump(data, fp, allow_unicode=True, sort_keys=False, default_flow_style=False)
    except Exception as error:
        log.warning(f'保存配置失败: {error}')
        ok = False
    invalidate_config()
    return ok


def enabled() -> bool:
    """插件总开关。"""
    return bool(config_get('enabled', True))
