"""指令前缀拦截器：**只有带前缀的指令才触发**。

语义（用户定稿）：
* ``command.prefix`` 是任意字符串：``/``、``#``、``100``、``bot``、``你好`` 都行；
* 只有 ``{prefix}抽卡`` / ``{prefix} 抽卡``（前缀后允许空格）才触发；
* **不带前缀的消息完全不处理**：不回提示、不执行任何动作，直接放行
  （别的插件要不要管是它的事，没人管就静默）；
* ``prefix: ''``（空前缀）＝ 不需要前缀，等于老行为（裸指令也能用）。

为什么要屏蔽"裸指令"而不只是 ``return False``：
现有 40 个 ``@handler`` 都写成 ``^/?(?:抽卡|开包)$``，``/`` 是可选的，所以
**裸 ``抽卡`` 和 ``/抽卡`` 本来都会命中**。既然定了"只认带前缀的"，前缀被配置成
别的东西（例如 ``你好``）时，这两种形态就必须失效——但又不能去改那 40 个正则。
这里的做法是：认出来这是本插件的指令、却没带前缀时，在正文前补一个空格，
让 ``^`` 锚点失效（``' 抽卡'`` 谁都匹配不上），并照常 ``return False`` 放行；
正文本身没删没改，别的插件用非锚定正则（``re.search('抽卡', text)``）照样能看到。

指令词表 :data:`COMMAND_WORDS` 只服务于这一件事（判断"这是不是本插件指令"），
``tests/test_prefix.py`` 里有一条用例会校验词表与现有 ``@handler`` 正则不会漂移。
"""

from __future__ import annotations

from core.plugin.decorators import interceptor

from .. import runtime

#: 本插件的指令词表（从 handlers/*.py 里现有的 ``@handler`` 正则提取）。
#: 只用于判断"这条不带前缀的消息是不是本插件的指令"→ 决定要不要屏蔽。
COMMAND_WORDS = frozenset({
    # handlers/commands.py
    '抽卡', '抽一次', '开包', 'draw',
    '卡包', '卡池',
    '市场', 'market',
    '图鉴', 'binder',
    '收藏', '收藏夹', 'favorite', 'favorites', 'fav',
    '回忆', '前世', '前世回忆', 'recall',
    '同名', '同名之缘', 'namesake',
    '奖杯', '成就', 'trophy',
    '等级', '升级', 'level',
    '我的', '我的收藏', '我的资料', 'me',
    '查卡', '找卡', 'find',
    '帮助', '菜单', 'help', '?',
    '设置', '配置', 'settings',
    # handlers/shop.py
    '商店', '商城', 'shop', '买', '购买', 'buy',
    # handlers/auction.py
    '拍卖', '拍卖行', '上架', 'auction', 'auctionlist', 'auctions',
    '我的拍卖', 'myauction', 'myauctions', '出价', '竞价', 'bid',
    # handlers/share.py
    '礼物', '领取礼物', 'gift',
    '分享', '分享卡', 'share',
    '导出', '导出存档', 'export', '导入', '导入存档', 'import',
    # handlers/login.py
    '登录', '登入', 'login',
})

#: 判断"第一个词"时先抹掉的标点（用户常带句末标点，例如"抽卡！"）
_TRAILING_PUNCT = '，。！？、,.!?~～…— \t\r\n'

#: 屏蔽裸指令时补在正文前的字符：让 ``^`` 锚点失效即可，越不起眼越好。
_PAD = ' '


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def prefix() -> str:
    """当前的指令前缀（``''`` ＝ 不需要前缀）。"""
    return str(runtime.config_get('command.prefix', '/') or '')


# ---------------------------------------------------------------------------
# 判断"是不是本插件的指令"
# ---------------------------------------------------------------------------


def is_bare_command(text: str) -> bool:
    """这段文字（去掉首尾空白和前导 ``/`` 后）的第一个词是不是本插件的指令。

    只做**整词**匹配：``抽卡``、``查卡 001``、``?``、``帮助！`` 都算；
    半截口语（``抽卡吧``）本来也匹配不上 ``^/?(?:抽卡)$``，不用管它。
    注意 ``?`` 本身既是指令、又被当成句末标点，所以"原样"和"去标点"两种写法都试。
    """
    body = (text or '').strip()
    while body.startswith('/'):          # 老习惯的斜杠前缀也算"没带配置的前缀"
        body = body[1:].lstrip()
    if not body:
        return False
    words = body.split()
    if not words:
        return False
    head = words[0]
    candidates = {head, head.strip(_TRAILING_PUNCT)} - {''}
    return bool(candidates & COMMAND_WORDS)


# ---------------------------------------------------------------------------
# 改写正文
# ---------------------------------------------------------------------------


def _rewrite(event, new_text: str) -> bool:
    """把 ``event.content`` 换成 ``new_text``；成功返回 True。

    框架的 ``Event`` 用 ``__slots__`` 声明 ``content``，是普通可写属性
    （``core/message/event.py``），直接赋值即可；退一步再试 ``__dict__``。
    注意：``core/plugin/_dispatch.py`` 在拦截器跑完后会重新读一次
    ``event.content`` 再交给 handler 匹配，所以改这里就能生效。
    """
    try:
        event.content = new_text
        return True
    except Exception:
        try:
            event.__dict__['content'] = new_text
            return True
        except Exception:
            runtime.log.warning('指令前缀：改写 event.content 失败，本条消息按原样分发')
            return False


# ---------------------------------------------------------------------------
# 拦截器
# ---------------------------------------------------------------------------


@interceptor(priority=90)
async def command_prefix(event) -> bool:
    """统一指令前缀拦截器。**永远返回 False**（只改写正文，不终止分发）。"""
    if getattr(event, 'is_interaction', False):
        return False                                  # 按钮回调的 data（bc:xxx）不是用户输入
    current = prefix()
    if not current:
        return False                                  # 空前缀＝不需要前缀，等于老行为

    text = str(getattr(event, 'content', '') or '').strip()
    if not text:
        return False

    if text.startswith(current):
        rest = text[len(current):].strip()            # 前缀后面允许空格
        if rest:
            _rewrite(event, rest)                     # 剥掉前缀，交给原正则匹配
        return False

    if is_bare_command(text):
        # 没带前缀的本插件指令：屏蔽掉（否则 ^/? 会把它当指令执行），不回复、不执行
        _rewrite(event, _PAD + text)
    return False                                      # 其它消息原样放行
