"""指令前缀拦截器：统一剥离 / 提示「可配置的指令前缀」。

为什么不改那 40 个 ``@handler`` 正则：
现有正则一律写成 ``^/?(?:抽卡|开包)$``，只认 ``/`` 这一种可选前缀。
``#抽卡`` / ``100抽卡`` 这种前缀老正则天然吃不下来，而逐个改成
``^(?:/|#|100)?`` 既重复又容易漏。这里改用框架的拦截器，在**分发前**
把前缀从 ``event.content`` 上剥掉，老正则继续按原样工作。

配置（``data/config.yaml``）::

    command:
      prefix: '/'          # 指令前缀：'/'、'#'、'100'、'!' 等任意字符串；'' ＝ 不需要前缀
      require_prefix: true # true ＝ 必须带前缀；false ＝ 带不带都能触发

行为：
* ``{prefix}抽卡`` → 剥掉前缀后继续分发（命中 ``^/?(?:抽卡…)$``）；
* 不带前缀且 ``require_prefix: true``：
  - 内容看起来是**本插件**的指令（见 :func:`looks_like_command`）
    → 回一句「请加指令前缀：…」并终止本次分发（不再执行指令）；
  - 普通聊天 → 完全不管，放行给别的插件；
* ``require_prefix: false`` 或 ``prefix: ''`` → 带不带前缀都放行（等于老行为）。

注意：框架的 ``core/plugin/_dispatch.py`` 在**进入拦截器之前**就把
``event.content`` 读进了局部变量 ``content``；要让剥离真正生效，那里必须
在拦截器跑完后重新读一次 ``event.content``（该项目已同步改好，见
``_dispatch.dispatch`` 的「拦截器可能改写 event.content」注释）。
"""

from __future__ import annotations

from core.plugin.decorators import interceptor

from .. import runtime
from . import texts

#: 本插件的指令词表（从 handlers/*.py 里现有的 ``@handler`` 正则提取）。
#: 只用于两件事：判断"这段文字是不是本插件的指令"→ 决定要不要提示加前缀。
#: 全部是**指令词本身**（不含参数），比对时只看第一个词。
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

#: 判断"词首"时先抹掉的标点（用户常带句末标点，例如"抽卡！"）
_TRAILING_PUNCT = '，。！？、,.!?~～…— \t\r\n'

#: 太短/太常见的英文词不参与"缺前缀提示"判断：
#: 否则 "me too"、"find it"、"help me" 这类正常英文聊天会被回一句加前缀提示。
#: 只影响**提示**，不影响功能——带上前缀照常可用。
_AMBIGUOUS_WORDS = frozenset({'me', 'fav', 'find', 'help', 'bid', 'buy', '?'})


# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------


def prefix() -> str:
    """当前的指令前缀（``''`` ＝ 不需要前缀）。"""
    return str(runtime.config_get('command.prefix', '/') or '')


def require_prefix() -> bool:
    """是否"必须带前缀"（前缀为空时自动不算必须）。"""
    return bool(runtime.config_get('command.require_prefix', True)) and prefix() != ''


# ---------------------------------------------------------------------------
# 判断"像不像本插件的指令"
# ---------------------------------------------------------------------------


def _body(text: str) -> str:
    """去掉首尾空白与可能的前导 ``/``，得到用于判断的正文。"""
    body = (text or '').strip()
    while body.startswith('/'):
        body = body[1:].lstrip()
    return body


def _is_cjk(word: str) -> bool:
    """是否全中文（含中文标点区）。"""
    return bool(word) and all(ord(char) > 0x2E80 for char in word)


def looks_like_command(text: str) -> bool:
    """这段文字（去掉可能的前缀后）是否像本插件的指令。

    规则：
    1. **第一个词完全等于某个指令词** → 是（``抽卡``、``查卡 001``、``draw``）；
    2. 中文词做前缀匹配，兜住口语长尾（``抽卡吧``、``图鉴啊啊``）；
    3. 英文词只认完整匹配，且 ``me`` / ``help`` 这类太常见的词干脆不算
       —— 否则 "me too"、"find it" 会被误判；
    4. 中文单字（``买``）同理不参与前缀匹配，避免"买东西""买了两张票"被误报。
    """
    body = _body(text)
    if not body:
        return False
    words = body.split()
    head = words[0].strip(_TRAILING_PUNCT) if words else ''
    if head in COMMAND_WORDS and head not in _AMBIGUOUS_WORDS:
        return True
    return any(len(word) > 1 and _is_cjk(word) and body.startswith(word)
               for word in COMMAND_WORDS)


# ---------------------------------------------------------------------------
# 拦截器
# ---------------------------------------------------------------------------


def _rewrite(event, new_text: str) -> bool:
    """把 ``event.content`` 换成剥掉前缀后的正文；成功返回 True。

    框架的 ``Event`` 用 ``__slots__`` 声明 ``content``，是普通可写属性
    （``core/message/event.py``），直接赋值即可；退一步再试 ``__dict__``。
    """
    try:
        event.content = new_text
        return True
    except Exception:
        try:
            event.__dict__['content'] = new_text
            return True
        except Exception:
            runtime.log.warning('指令前缀：改写 event.content 失败，本次不剥离前缀')
            return False


@interceptor(priority=90)
async def command_prefix(event) -> bool:
    """统一指令前缀拦截器。返回 ``True`` 表示终止本次分发。"""
    if getattr(event, 'is_interaction', False):
        return False                                  # 按钮回调的 data（bc:xxx）不是用户输入的文本
    text = getattr(event, 'content', '') or ''
    stripped = str(text).strip()
    if not stripped:
        return False

    current = prefix()
    if current and stripped.startswith(current):
        # 带前缀：剥掉后继续分发，老正则（^/?(?:抽卡…)）自然命中
        rest = stripped[len(current):].strip()
        if not rest:
            return False                              # 只发了前缀本身，交给其他插件
        _rewrite(event, rest)
        return False

    if not require_prefix():
        return False                                  # 不需要前缀：带不带都能触发

    if not looks_like_command(stripped):
        return False                                  # 普通聊天：完全不管

    try:
        await event.reply(texts.PREFIX_REQUIRED.format(prefix=current))
    except Exception:
        # 提示发不出去也要终止：否则这条"没带前缀"的指令会被当成正常指令执行
        runtime.log.exception('指令前缀提示发送失败')
    return True                                       # 终止分发：不要再执行指令
