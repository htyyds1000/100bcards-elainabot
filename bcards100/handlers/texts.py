"""所有面向用户的文案集中在这里（改文案只改这个文件）。

约定：
* 图片里的文字用 :func:`card_line` / :func:`summary_*` 之类的小函数拼；
* 回复正文用常量；
* 不要把文案散落在 handler 里，也不要写进 ``game/api.py``（那里只给原因码）。
"""

from __future__ import annotations

BRAND = '1000亿分之一'
SOURCE = '移植自 eric-thy/100bcards（MIT）'

# ---- 通用 ----
MAINTENANCE = '🛠 1000亿分之一 正在维护中，请稍后再来～'
PENDING = '🚧 这个功能还在接入中，稍后再试一次吧～'
ERROR_GENERIC = '💥 出了点小问题，已经记进日志了，稍后再试一次吧～'
ERROR_TIMEOUT = '⌛ 这次处理超时了，稍后再试一次吧～'
#: 经济模块（框架 modules/economy）没装/没启用：商店与拍卖整体不可用
NO_ECONOMY = '❌ 经济模块未加载，请联系管理员（商店与拍卖暂不可用）'
NO_ECONOMY_SHORT = '❌ 经济模块未加载'
NEED_OWNER = '🔒 这个指令只有机器人主人可以使用。'
UNKNOWN_CARD = '❓ 没认出这个编号，格式像这样：0017252811549-0329'
INVALID_INPUT = '❓ 参数格式不对，发 /帮助 看看用法吧。'
SAVE_EMPTY = '📭 你还一张卡都没有，先发 /抽卡 试试手气吧！'

# ---- 抽卡 ----
DRAW_TITLE = '🎴 抽卡结果'
DRAW_HINT = '想再来一次？点下面的按钮，或者继续发 /抽卡。'
DRAW_DEGRADED = '（抽卡模块还在接入中，这次先用演示卡：数值是真的，保底/剧情还没接上）'
DRAW_LEVEL_UP = '⬆️ 升到 {lv} 级了！'
DRAW_CHEST = '🎁 升级宝箱 ×{count}（新的卡包选择已经解锁）'
DRAW_NOTHING = '😵 这次什么都没开出来，换个卡包试试？'
DRAW_ERROR_LOGGED = '（失败原因已经写进机器人日志）'
TILE_OWNED = '拥有'
TILE_CURRENT = '当前'
TILE_CLAIMED = '已领取'
TILE_FREE = '免费'
CARD_NOT_OWNED = '（这张卡还不在你的收藏里）'
FIND_EXAMPLE = '格式示例：0017252811549-0329'
PREVIEW_NO_ID = '缺少 id 参数（示例：0017252811549-0329）'
PREVIEW_BAD_ID = '看不懂这个编号：{value}'
PREVIEW_BAD_AGE = 'age 参数不是整数：{value}'
PREVIEW_NO_CARD = '这个编号算不出卡：{value}'

# ---- 卡包 ----
PACK_TITLE = '📦 卡包列表'
PACK_HINT = '点卡包切换当前卡包，然后再发 /抽卡。'
PACK_CURRENT = '当前卡包：{name}'
PACK_OWNED = '拥有 {count}'
PACK_FREE = '免费'
PACK_PAGE = '第 {page}/{pages} 页'
PACK_NOT_OWNED = '🔒 你还没有这个卡包，先去市场领一个吧～'

# ---- 市场 ----
MARKET_TITLE = '🏪 市场货架'
MARKET_HINT = ('每个货架 15 分钟换一批；货架上的报价要用金币买（价格按卡包档位算，'
               '不按张数），免费渠道只有基础包与里程碑黄金包。')
MARKET_REFRESH = '下次刷新：{minutes} 分 {seconds} 秒后'
MARKET_OFFER = '{index}. {name}（{count} 张）'
#: 货架报价一行：``1. 稀有包 ×3 · 120 金币``
MARKET_OFFER_LINE = '{index}. {name} · {price} 金币'
MARKET_OFFER_LINE_COUNT = '{index}. {name} ×{count} · {price} 金币'
MARKET_OFFER_LINE_SOLD = '{index}. {name} · {sold}'
MARKET_OFFER_LINE_SOLD_COUNT = '{index}. {name} ×{count} · {sold}'
#: 已经买下的报价显示这个词（不再是"已领取"）
MARKET_SOLD = '已购买'
#: 免费渠道（两处照旧免费，明确标出来与"要花金币的货架"分开）
MARKET_FREE_BASE = '🎁 免费基础包 · 免费（5 分钟一次，一次 {count} 张）'
MARKET_FREE_GOLD = '🏅 黄金包 · 免费（{need} 级里程碑领一次）'
MARKET_FREE_NOTE = '免费渠道：{base}　{gold}'
#: 金币查询是框架「经济系统」插件的事，这里只给一句指路提示
MARKET_BALANCE_HINT = '💰 点 /余额 查金币（需经济模块）'
MARKET_NO_ECONOMY = '❌ 经济模块未加载，请联系管理员（货架报价暂时买不了，免费渠道不受影响）'
MARKET_CLAIMED = '已领取'
MARKET_BASE = '免费基础包'
MARKET_GOLD = '等级黄金包'
MARKET_EMPTY = '这一批已经领完了，等下次刷新吧。'
MARKET_CLAIMED = '✔️ 这个货架的报价你已经买过了。'
MARKET_BASE_COOLDOWN = '⏳ 基础包还在冷却，5 分钟后再来～'
MARKET_GOLD_LEVEL = '🏅 黄金包要到 {need} 级才能领（每到一个等级里程碑一次）。'
MARKET_GOT_PACK = '📦 领到 {name} ×{count} 个（免费），去 /抽卡 开掉吧！'
#: 花金币买下货架报价（``{balance}`` 是买完之后的余额，属于操作结果回显）
MARKET_BOUGHT = '📦 买好了：{name} ×{count} 个，花了 {cost} 金币，余额 {balance}。去 /抽卡 开掉吧！'
MARKET_NOT_ENOUGH = '💸 金币不够：这个报价要 {cost} 金币，你只有 {balance}。（点 /余额 查金币）'
MARKET_BAD_OFFER = '❓ 这个货架编号不对，点刷新再看看。'
MARKET_CLAIM_FAILED = '😵 这次没买成，稍后再试一次吧。'

# ---- 商店（金币买卡包；市场那套免费领取照旧保留） ----
SHOP_TITLE = '🛒 卡包商店'
SHOP_HINT = '点按钮直接买 1 个；想买多个发 /买 <卡包> <数量>。'
#: 金币查询是框架「经济系统」插件的事，这里只给一句指路提示
SHOP_BALANCE_HINT = '💰 点 /余额 查金币（需经济模块）'
SHOP_ITEM = '{index}. {name}（{cards} 张/包）· {price} 金币 · 已有 {owned}'
SHOP_FREE_NOTE = '市场每天还能免费领基础包，商店只是"想多囤几包"的付费渠道。'
SHOP_EMPTY = '😴 商店暂时没有上架的卡包，等维护好再来看看。'
SHOP_PAGE = '第 {page}/{pages} 页 · 共 {total} 种卡包'
SHOP_USAGE = '用法：/买 <卡包> [数量]　例如 /买 中国包 2（/商店 里能看到全部卡包）'
SHOP_BOUGHT = '📦 买好了：{name} ×{count} 个，花了 {cost} 金币，余额 {balance}。'
SHOP_NOT_ENOUGH = '💸 金币不够：这一单要 {cost}（单价 {price} × {count}），你只有 {balance}。'
SHOP_UNKNOWN_PACK = '❓ 没有这个卡包：{pack}。发 /商店 看看能买什么。'
SHOP_NOT_FOR_SALE = '🚫 这个卡包不在商店卖：{pack}。'
SHOP_BAD_COUNT = '❓ 数量要是 1~{limit} 之间的整数。'
SHOP_PENDING = PENDING
SHOP_GO_DRAW = '去 /抽卡 开掉吧！'

# ---- 拍卖行 ----
AUCTION_TITLE = '🔨 拍卖行'
AUCTION_HINT = '竞价中的卡一直锁在拍卖行：成交后卡进买家收藏、金币进卖家。'
AUCTION_FEE = '成交税 {percent}%'
AUCTION_NO_FEE = '暂不收成交税'
AUCTION_USAGE = ('用法：/拍卖 <编号> <起拍价> 上架；/出价 <拍卖id> <金额> 竞价；'
                 '/拍卖行 看列表；/我的拍卖 看自己挂的。')
AUCTION_CREATED = ('✅ 已上架：{name}（{serial}）\n'
                   '拍卖 id #{id} · 起拍 {start_price} 金币 · {hours} 小时后结束\n'
                   '这张卡已经从收藏里取出来锁在拍卖行。')
AUCTION_LIST = '#{id} {name} · 起拍 {start_price} · 当前 {top_bid}（{bidder}）· 还剩 {remain}'
AUCTION_LIST_NO_BID = '#{id} {name} · 起拍 {start_price} · 还没人出价 · 还剩 {remain}'
AUCTION_LIST_EMPTY = '🍃 拍卖行现在空空的，第一个上架的说不定能卖出好价。'
AUCTION_MINE_EMPTY = '📭 你还没挂过拍卖：发 /拍卖 <编号> <起拍价> 试试。'
AUCTION_MINE_TITLE = '📜 我的拍卖'
AUCTION_MINE_LINE = '#{id} {name} · {status} · 起拍 {start_price} · 最高 {top_bid}'
AUCTION_STATUS = {'open': '竞价中', 'sold': '已成交', 'unsold': '流拍退回', 'error': '结算异常'}
AUCTION_BID_OK = '🙋 出价成功：{name} #{id} 现在是 {amount} 金币（你的余额 {balance}）。'
AUCTION_BID_LOW = '📉 出价太低了：#{id} 的下一口至少 {min_bid} 金币。'
AUCTION_BID_SELF = '🚫 这是你自己的拍卖，不能自己抬价。'
AUCTION_BID_CLOSED = '🔒 这个拍卖已经结束了（{status}）。'
AUCTION_BID_EXPIRED = '⌛ 这个拍卖已经到期，正在结算，稍后再看 /拍卖行。'
AUCTION_BID_NOT_FOUND = '❓ 没有这个拍卖 id，发 /拍卖行 看看列表。'
AUCTION_BID_NOT_ENOUGH = '💸 出价要冻结 {need} 金币，你只有 {balance}，先攒攒吧。'
AUCTION_CREATE_NOT_OWNED = '🔒 这张卡不在你的收藏里（{card}），先 /抽卡 拿到它。'
AUCTION_CREATE_LOCKED = '🔨 这张卡已经在拍卖中了（#{id}），等它结束再挂一次。'
AUCTION_CREATE_BAD_PRICE = '❓ 起拍价要 ≥ 1 金币。'
AUCTION_CREATE_BAD_CARD = '❓ 认不出这个编号，格式像这样：0017252811549-0329。'
AUCTION_SETTLED = '🔔 拍卖结算：成交 {sold} 笔、流拍 {unsold} 笔、收税 {fee} 金币。'

# ---- 图鉴 ----
BINDER_TITLE = '📚 我的图鉴'
BINDER_HINT = '点稀有度筛选或排序，再翻页查看更早收藏的卡。'
BINDER_EMPTY = '📭 这个分类还没有卡，先去 /抽卡 吧！'
BINDER_STATS = '共 {total} 张 · 第 {page}/{pages} 页'
BINDER_TIER_ALL = '全部'
#: 图鉴排序（`bc:sort:<key>`）的短标签与按钮文字
BINDER_SORT_KEYS = ('score', 'index', 'time')
BINDER_SORT_LABELS = {'score': '分数', 'index': '收录', 'time': '时间'}
BINDER_SORT_BUTTONS = {'score': '🔢 分数', 'index': '🗂 收录', 'time': '🕒 时间'}
BINDER_SORT_DEFAULT = 'score'

# ---- 收藏夹（原版 save.favorites） ----
FAV_TITLE = '♥ 收藏夹'
FAV_ADDED = '♥ 已加入收藏夹：{name}（{serial}）'
FAV_REMOVED = '♡ 已移出收藏夹：{name}（{serial}）'
FAV_EMPTY = '📭 收藏夹还是空的：发 /收藏 <编号> 把喜欢的卡收进来。'
FAV_USAGE = '用法：/收藏 <编号> 收藏或取消收藏；只发 /收藏 查看收藏夹。'
FAV_NOT_OWNED = '🔒 这张卡不在你的收藏里，先 /抽卡 拿到它再收藏吧。'
FAV_STATS = '共 {total} 张收藏 · 第 {page}/{pages} 页'
FAV_HINT = '图鉴里带 ◆ 角标的就是已收藏的卡，卡面右下角会画一个 ♥。'

# ---- 前世回忆 / 同名之缘（原版 save.pastLives / save.nameOverrides） ----
RECALL_TITLE = '🕯 前世回忆'
RECALL_DONE = '{who} 的前世是：{person}'
RECALL_EMPTY = '📭 还没有记录任何前世：先抽一张卡，再发 /回忆 <你的名字>。'
RECALL_USAGE = '用法：/回忆 <你的名字>（记在最近收录的一张卡上）；只发 /回忆 查看记录。'
RECALL_ON_PACK = '（当前卡包：{pack}）'
RECALL_PACK_HINT = '想按原版玩法回忆，可以切到「前世回忆包」抽一张再发 /回忆。'
RECALL_STATS = '已回忆 {total} 个前世'
RECALL_HINT = '卡面底部会写「前世:名字」，/图鉴 里也能看到这些卡。'
NAMESAKE_TITLE = '🪞 同名之缘'
NAMESAKE_DONE = '已记下同名之缘：这张卡以后显示为「{who}」'
NAMESAKE_EMPTY = '📭 还没有同名记录：先抽一张卡，再发 /同名 <你的名字>。'
NAMESAKE_USAGE = '用法：/同名 <你的名字>（记在最近收录的一张卡上）；只发 /同名 查看记录。'
NAMESAKE_STATS = '已记录 {total} 个同名之缘'
NAMESAKE_HINT = '同名之缘会改掉卡面显示的名字，原姓名仍可用 /查卡 编号查到。'
NAME_PACK_HINT = '（/回忆 与 /同名 只记录名字，不会消耗卡包。）'

# ---- 图片礼物码（从图片里解出礼物码，等价原版"从相册导入"） ----
#: 只有"图片里真的解出码"时才会出现这一行（解不出来是全静默的，见 handlers/image.py）
IMAGE_FOUND = '🖼 从图片里认出了礼物码，直接帮你领了：'

# ---- 奖杯 / 等级 / 我的 ----
TROPHY_TITLE = '🏆 奖杯'
TROPHY_EMPTY = '还没有解锁任何奖杯，多抽几张卡吧！'
TROPHY_PENDING = '（奖杯模块还在接入中，这里先显示已经有记录的计数）'
LEVEL_TITLE = '⭐ 等级'
LEVEL_PENDING = '（等级模块还在接入中）'
LEVEL_SUMMARY = '{lv} 级 · 充能 {charge}/{cells}'
LEVEL_NEXT = '再充满 {rest} 格就升级了'
LEVEL_WEIGHTS = '当前稀有度权重：' + ' / '.join(('N', 'R', 'SR', 'SSR', 'UR'))
MY_TITLE = '🙋 我的收藏'
MY_LINES_EMPTY = SAVE_EMPTY

# ---- 礼物 / 分享 / 导入导出 ----
#: 「分享 = 送出」：分享成功后这张卡会从分享者图鉴里移出（game.api.share_card）
GIFT_TITLE = '🎁 领取礼物'
GIFT_OK = '✅ 收到 {name}！这张卡已经放进你的收藏。'
GIFT_QUOTA = '今日已领 {used}/{limit} 份'
GIFT_LIMIT = '🌙 今天的礼物已经领完啦，明天再来吧。'
GIFT_OWNED = '🤝 这张卡你已经有了。'
GIFT_INVALID = '❓ 这个礼物码认不出来，检查一下有没有粘全？'
GIFT_PENDING = PENDING
GIFT_USAGE = '用法：/礼物 礼物码（25 位，可以带横线）'
SHARE_TITLE = '💌 分享卡（送出这张卡）'
SHARE_NO_CARD = '还没有可以分享的卡，先去 /抽卡 吧！'
SHARE_USAGE = '用法：/分享 <编号或 id:age>（例如 /分享 0017252811549-0329）'
#: 用法提示里必须带的警告：分享 = 送出，不是复制
SHARE_WARN = '⚠️ 分享 = 送出：这张卡会离开你的图鉴，对方领到后归他。'
SHARE_HINT = '把图片发出去，或者把下面的礼物码发给朋友。'
SHARE_CODE = '礼物码：{code}'
#: 分享成功后的明确提示（验收要求：必须写清"已从图鉴移出"）
SHARE_TRANSFERRED = '⚠️ 这张卡已经从你的图鉴移出，把礼物码/图片发给对方后，他将获得这张卡'
SHARE_REMAIN = '你的图鉴还剩 {total} 张'
SHARE_NO_CODE = '（礼物码模块还在接入中，暂时无法生成）'
SHARE_AUCTIONING = '🔨 这张卡正在拍卖，不能分享（等拍卖结束再说吧）。'
SHARE_NOT_OWNED = '❓ 你的图鉴里没有这张卡，先 /图鉴 看看编号。'
SHARE_INVALID = '❓ 认不出这个编号，试试 /分享 0017252811549-0329 或 /分享 17252811549:329'
SHARE_PENDING = PENDING
#: 落库失败但已回滚（卡还在）
SHARE_ROLLBACK = '❌ 礼物码没能保存成功，这张卡已经放回你的图鉴了，稍后再试一次吧。'
SHARE_FAILED = '❌ 分享失败了，这张卡还在你的图鉴里，稍后再试一次吧。'
EXPORT_TITLE = '💾 存档导出'
EXPORT_HINT = '把下面这段文本原样保存好，用 /导入 就能恢复。'
EXPORT_TOO_LONG = '存档比较长，已经作为文件发给你了。'
EXPORT_FAILED = '导出失败了，稍后再试一次吧。'
IMPORT_OK = '✅ 存档导入成功：现在有 {total} 张卡。'
IMPORT_USAGE = '用法：/导入 存档文本'
IMPORT_FAILED = '❌ 导入失败：{reason}'
RESET_TITLE = '♻️ 存档已重置'
RESET_OK = '♻️ 存档已重置，一切从头开始。'
SETTINGS_TITLE = '⚙️ 设置'
SETTINGS_HINT = '点按钮切换开关，或者直接改 data/config.yaml。'
SETTINGS_OWNER_ONLY = '（当前只有机器人主人能改设置）'

# ---- 帮助 ----
HELP_TITLE = '📖 指令一览'
HELP_LINES = [
    '/抽卡 开当前卡包',
    '/卡包 选择卡包',
    '/市场 15 分钟货架（报价用金币买；免费基础包 / 黄金包）',
    '/商店 金币买卡包',
    '/买 <卡包> [数量] 买卡包',
    '/拍卖 <编号> <起拍价> 上架自己的卡',
    '/出价 <拍卖id> <金额> 竞价',
    '/拍卖行 拍卖列表',
    '/我的拍卖 我挂的拍卖',
    '/图鉴 按稀有度筛选 + 排序',
    '/收藏 <编号> 收藏夹（切换 ♥）',
    '/回忆 <名字> 前世回忆',
    '/同名 <名字> 同名之缘',
    '/奖杯 /等级 进度',
    '/礼物 <码> 领取别人的卡（发图也行）',
    '/分享 <编号> 把这张卡送出去（生成礼物码，你会失去它）',
    '/查卡 <编号> 看某一张卡',
    '/我的 我的统计',
    '/导出 /导入 存档互通',
    '/设置 插件设置',
]
COPYRIGHT = ''  # 需要时可填一行署名，留空则不显示
HELP_FOOTER = f'{BRAND} · {COPYRIGHT}'.strip(' ·')
HELP_CHANNEL_TIP = '群里 @我 发指令，单聊直接发也可以～'

# ---- 指令前缀（对应配置 command.prefix / command.require_prefix）----
#: 帮助正文里的「本插件指令前缀：…」那一行
HELP_PREFIX_LINE = '本插件指令前缀：{prefix}'
#: 前缀为空（不需要前缀）时的说法
PREFIX_NONE = '（无，直接发指令）'
#: 消息看起来是本插件指令、但没带前缀时的提示（由 handlers/prefix.py 发出）
PREFIX_REQUIRED = '⚠️ 请加指令前缀：{prefix}，例如 {prefix}抽卡'
#: ``/设置`` 里说明前缀的一行
SETTINGS_PREFIX_LINE = '指令前缀：{prefix} · 必须带前缀：{require}'

#: 按钮数据前缀
PREFIX = 'bc:'

RARITY_KEYS = ('N', 'R', 'SR', 'SSR', 'UR')


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


#: 货架稀有度的中文短标签（沿用 packdata/rarities.json 的原版叫法）
SHELF_LABELS = {'normal': '常见', 'blue': '稀有', 'purple': '超稀有', 'gold': '至臻'}


def shelf_label(shelf) -> str:
    """货架稀有度的中文短标签（卡包封面用）。"""
    return SHELF_LABELS.get(str(shelf or 'normal'), '卡包')


def rarity_label(tier) -> str:
    """稀有度短标签（0..4 → N/R/SR/SSR/UR）。"""
    try:
        index = int(tier or 0)
    except (TypeError, ValueError):
        index = 0
    index = max(0, min(len(RARITY_KEYS) - 1, index))
    return RARITY_KEYS[index]


def serial_of(person: dict) -> str:
    """卡牌编号（人物编号 - 4 位月龄）。

    直接复用卡面绘制模块的 ``card_serial``，保证"消息里的编号"和"卡面上印的编号"
    永远一致；绘图模块不可用时退回同样的格式化逻辑。
    """
    try:
        from ..render import card_image

        return card_image.card_serial(person)
    except Exception:
        pass
    try:
        return f"{int(person['id']):013d}-{int(person['age']):04d}"
    except (KeyError, TypeError, ValueError):
        return ''


def card_line(index, person: dict, collect_index=None) -> str:
    """一行卡面摘要：``1. SSR 伊姆霍特普 · 144 · #3``。"""
    if not isinstance(person, dict):
        return ''
    parts = [f"{index}. {rarity_label(person.get('tier'))} {person.get('name') or '？'}",
             str(person.get('score') or 0)]
    if collect_index:
        parts.append(f'#{collect_index}')
    return ' · '.join(parts)


def card_lines(persons, collect=None) -> list[str]:
    """多张卡的摘要行（``collect`` 为收藏序号列表）。"""
    lines = []
    for index, person in enumerate(persons or [], 1):
        collect_index = None
        if collect and index - 1 < len(collect):
            collect_index = collect[index - 1]
        lines.append(card_line(index, person, collect_index))
    return lines


def card_meta(person: dict) -> list[str]:
    """卡面字段明细（``/查卡`` 与 Web 预览页共用）。"""
    if not isinstance(person, dict):
        return []
    lines = [
        f"编号：{serial_of(person)}",
        f"稀有度：{rarity_label(person.get('tier'))}（{person.get('score') or 0} 分）",
        f"身份：{person.get('role') or '—'}",
        f"出身：{person.get('nation') or ''}{person.get('place') or ''} · {person.get('era') or ''}",
    ]
    if person.get('pastLife'):
        lines.append(f"前世：{person['pastLife']} 的前世是：{person.get('name') or '？'}")
    if person.get('favorite'):
        lines.append('收藏夹：♥ 已收藏')
    if person.get('year') is not None:
        lines.append(f"年份：{person.get('year')} · 月龄 {person.get('age')}")
    if person.get('wish'):
        lines.append(f"愿望：{person.get('wish')}")
    attributes = person.get('attributes') or []
    if attributes:
        lines.append('六维：' + ' '.join(
            f"{item.get('name')}{item.get('score')}" for item in attributes if isinstance(item, dict)
        ))
    talents = person.get('tags') or []
    if talents:
        from ..game import data as game_data

        names = []
        for item in talents[:8]:
            if not isinstance(item, dict):
                continue
            try:
                name = game_data.ABILITIES[int(item.get('i') or 0)]['name']
            except (IndexError, KeyError, TypeError, ValueError):
                name = '？'
            names.append(f"[{rarity_label(item.get('tier'))}] {name}")
        lines.append('天赋：' + '、'.join(names))
    return lines


def level_lines(info: dict) -> list[str]:
    """``/等级`` 的文字内容。"""
    lv = int(info.get('lv') or 1)
    charge = int(info.get('charge') or 0)
    cells = int(info.get('cells') or 10)
    lines = [LEVEL_SUMMARY.format(lv=lv, charge=charge, cells=cells),
             '充能：' + '●' * charge + '○' * max(0, cells - charge)]
    lines.append(LEVEL_NEXT.format(rest=max(0, cells - charge)) if charge < cells else '✨ 满格了！')
    lines.append(f"宝箱：{int(info.get('chests') or 0)} 个")
    weights = info.get('weights')
    if weights:
        shares = _share_text(weights)
        items = [f'{RARITY_KEYS[i]} {shares[i]}' for i in range(min(5, len(shares)))]
        lines.append('当前稀有度权重：')
        lines.append(' · '.join(items[:3]))
        lines.append(' · '.join(items[3:]))
    if info.get('degraded'):
        lines.append(LEVEL_PENDING)
    return lines


def _share_text(weights) -> list[str]:
    total = sum(float(value) for value in weights) or 1.0
    return [f'{float(value) / total * 100:.2f}%' for value in weights]


def trophy_lines(result: dict) -> list[str]:
    """``/奖杯`` 的文字内容。"""
    items = result.get('items') or []
    if not items:
        return [TROPHY_EMPTY]
    lines = [f"已解锁 {result.get('done') or 0} / {len(items)} 项", '']
    for item in items[:12]:
        mark = '✅' if item.get('done') else '▫️'
        name = item.get('name') or item.get('track') or '？'
        value = item.get('value') or 0
        target = item.get('target')
        lines.append(f"{mark} {name}  {value}" + (f' / {target}' if target else ''))
    if result.get('degraded'):
        lines.append(TROPHY_PENDING)
    return lines


def market_offer_line(offer: dict) -> str:
    """货架上的一个报价（要花金币）：``1. 稀有包 ×3 · 120 金币`` / ``· 已购买``。

    价格是**按卡包档位**算的（``rare:3`` 与 ``rare:1`` 一个价），所以这里不乘张数。
    """
    index = int(offer.get('index') or 0) + 1
    name = offer.get('name') or '卡包'
    count = offer.get('count')
    price = int(offer.get('price') or 0)
    if offer.get('claimed'):
        template = MARKET_OFFER_LINE_SOLD_COUNT if count else MARKET_OFFER_LINE_SOLD
        return template.format(index=index, name=name, count=count, sold=MARKET_SOLD)
    if price > 0:
        template = MARKET_OFFER_LINE_COUNT if count else MARKET_OFFER_LINE
        return template.format(index=index, name=name, count=count, price=price)
    # 没定价的卡包（正常不会出现在货架上）——至少别把价格写成 0
    return (MARKET_OFFER_LINE_SOLD_COUNT if count else MARKET_OFFER_LINE_SOLD).format(
        index=index, name=name, count=count, sold=TILE_FREE)


def market_free_line(result: dict) -> str:
    """免费渠道一行：两处免费包（基础包 / 里程碑黄金包）都明确标"免费"。"""
    count = 5
    try:  # 只为了拿 BASE_GIFT_N；模块缺失也不该影响展示
        from ..game import market as market_module

        count = int(getattr(market_module, 'BASE_GIFT_N', count) or count)
    except Exception:
        pass
    base = MARKET_FREE_BASE.format(count=count)
    gold = MARKET_FREE_GOLD.format(need=int(result.get('gold_need') or 10))
    return MARKET_FREE_NOTE.format(base=base, gold=gold)


def market_lines(result: dict, refresh_text: str | None = None) -> list[str]:
    """``/市场`` 的文字内容（货架报价带金币价，末尾点出两处免费渠道）。"""
    lines = []
    if refresh_text:
        lines.append(refresh_text)
    offers = result.get('offers') or []
    if offers:
        for offer in offers:
            lines.append(market_offer_line(offer))
    else:
        lines.append(MARKET_EMPTY)
    lines.append(market_free_line(result))
    return lines


def binders_stats_text(result: dict) -> str:
    """图鉴页脚：``共 12 张 · 第 1/2 页 · 排序：分数``。"""
    footer = BINDER_STATS.format(total=result.get('total') or 0,
                                 page=int(result.get('page') or 0) + 1,
                                 pages=max(1, int(result.get('pages') or 1)))
    label = binder_sort_label(result.get('sort'))
    return f'{footer} · 排序：{label}' if label else footer


def binder_sort_label(sort) -> str:
    """排序键 → 中文短标签（``score`` → 分数）。"""
    return BINDER_SORT_LABELS.get(str(sort or ''), '')


def binder_sort_key(sort) -> str:
    """把任意输入归一到合法的排序键（默认分数）。"""
    text = str(sort or '').strip().lower()
    return text if text in BINDER_SORT_KEYS else BINDER_SORT_DEFAULT


def favorites_stats_text(result: dict) -> str:
    """收藏夹页脚：``共 3 张收藏 · 第 1/1 页``。"""
    return FAV_STATS.format(total=result.get('total') or 0,
                            page=int(result.get('page') or 0) + 1,
                            pages=max(1, int(result.get('pages') or 1)))


def favorite_line(index, person: dict) -> str:
    """收藏夹里的一行：``1. ♥ SSR 伊姆霍特普 · 144 分 · #0003``。"""
    if not isinstance(person, dict):
        return ''
    line = card_line(index, person, person.get('collectIndex'))
    return f'♥ {line}' if line else ''


def recall_line(index, record: dict) -> str:
    """前世/同名记录的一行：``1. 小明 → SSR 伊姆霍特普 · 144 分 · #0003``。"""
    person = (record or {}).get('person') or {}
    who = (record or {}).get('name') or '？'
    detail = (f"{rarity_label(person.get('tier'))} {person.get('name') or '？'} · "
              f"{person.get('score') or 0} 分")
    if person.get('collectIndex'):
        detail += f" · #{int(person['collectIndex']):04d}"
    return f'{index}. {who} → {detail}'


def recall_done(name: str, person: dict) -> str:
    """``小明 的前世是：SSR 伊姆霍特普 · 144 分``。"""
    return RECALL_DONE.format(who=name,
                              person=f"{rarity_label(person.get('tier'))} "
                                     f"{person.get('name') or '？'} · {person.get('score') or 0} 分")


def my_lines(profile: dict) -> list[str]:
    """``/我的`` 的文字内容。"""
    total = int(profile.get('total') or 0)
    if total == 0:
        return [SAVE_EMPTY]
    tiers = profile.get('tiers') or [0, 0, 0, 0, 0]
    lines = [
        f'收藏：{total} 张',
        '稀有度：' + ' '.join(f'{RARITY_KEYS[i]} {tiers[i]}' for i in range(len(tiers))),
        f"等级：{int(profile.get('lv') or 1)} 级（充能 {int(profile.get('charge') or 0)}/"
        f"{int(profile.get('cells') or 10)}）",
        f"开包次数：{int(profile.get('draws') or 0)} · 收礼物：{int(profile.get('gifted') or 0)}",
    ]
    best = profile.get('best')
    if best:
        lines.append(f"最高分：{rarity_label(best.get('tier'))} {best.get('name')} · "
                     f"{best.get('score')} 分")
    packs = profile.get('packs') or {}
    if packs:
        lines.append(f"待开卡包：{sum(int(v or 0) for v in packs.values())} 个")
    stats = profile.get('stats') or {}
    if stats.get('places'):
        lines.append(f"去过的地方：{stats['places']} 种 · 职业：{stats.get('roles') or 0} 种 · "
                     f"天赋：{stats.get('talents') or 0} 种")
    return lines


def settings_lines(config: dict, module_ready: dict, save_stats: dict,
                   cache_stats: dict) -> list[str]:
    """``/设置`` 的文字内容。"""
    render = config.get('render') or {}
    gameplay = config.get('gameplay') or {}
    gift = config.get('gift') or {}
    command = config.get('command') or {}
    pending = [name for name, ready in (module_ready or {}).items() if not ready]
    lines = [
        f"渲染：卡宽 {render.get('card_width')} · 分享 {render.get('share_width')} · "
        f"缓存 {render.get('cache_mb')}MB",
        f"显示收藏序号：{'是' if render.get('show_collect_index') else '否'} · "
        f"显示等级：{'是' if render.get('show_level') else '否'}",
        f"开包张数：{gameplay.get('base_pack_size') or '按卡包'} · "
        f"市场刷新提示：{'开' if gameplay.get('market_refresh_hint') else '关'}",
        SETTINGS_PREFIX_LINE.format(
            prefix=command.get('prefix') or PREFIX_NONE,
            require='是' if (command.get('require_prefix', True) and command.get('prefix')) else '否',
        ),
        f"每日礼物上限：{gift.get('daily_limit')}",
        f"存档：{save_stats.get('users') or 0} 人 · schema v{save_stats.get('schema_version')}",
        f"图片缓存：内存 {cache_stats.get('memory_entries') or 0} 张 · "
        f"磁盘 {cache_stats.get('disk_files') or 0} 个",
        f"未就绪模块：{'、'.join(pending) if pending else '全部就绪'}",
    ]
    return lines


def prefix_tip(prefix: str = '/') -> str:
    """「本插件指令前缀：…」一行。"""
    return HELP_PREFIX_LINE.format(prefix=prefix or PREFIX_NONE)


def _with_prefix(line: str, prefix: str) -> str:
    """把示例行里每个「指令词的 ``/``」换成配置里的前缀（空前缀＝干脆去掉）。

    例如 prefix=``'100'`` 时，``'/奖杯 /等级 进度'`` → ``'100奖杯 100等级 进度'``；
    而 ``'免费基础包 / 黄金包'`` 里的分隔符 ``/``（两边都是空格）保持不动。
    """
    out = []
    for index, char in enumerate(line):
        head_of_word = index == 0 or line[index - 1] == ' '
        followed_by_word = index + 1 < len(line) and line[index + 1] != ' '
        if char == '/' and head_of_word and followed_by_word:
            out.append(prefix)
            continue
        out.append(char)
    return ''.join(out)


def help_lines(prefix: str = '/') -> list[str]:
    """帮助正文（图片与纯文本共用）。

    ``prefix`` 是当前配置的指令前缀：示例会跟着前缀走，并单独用一行说明
    「本插件指令前缀：…」。
    """
    return [
        HELP_CHANNEL_TIP,
        prefix_tip(prefix),
        '',
    ] + [_with_prefix(line, prefix) for line in HELP_LINES]


def _dw(text: str) -> int:
    """显示宽度：CJK 算 2 列。"""
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(text))


def _pad(text: str, width: int) -> str:
    text = str(text)
    return text + ' ' * max(0, width - _dw(text))


def card_table(cards, collect=None) -> str:
    """把一批卡排成等宽文本表（配合 Markdown 代码块发送，手机端等宽不会错行）。"""
    collect = collect or []
    circles = '①②③④⑤⑥⑦⑧⑨⑩'
    rows = []
    name_w = max([_dw(c.get('name') or '') for c in cards] + [4])
    role_w = max([_dw(c.get('role') or '') for c in cards] + [4])
    for i, person in enumerate(cards):
        mark = circles[i] if i < len(circles) else f'{i + 1}.'
        tier = rarity_label(person.get('tier'))
        idx = collect[i] if i < len(collect) and collect[i] else person.get('collectIndex')
        tail = f'#{int(idx):04d}' if idx else ''
        rows.append(' '.join([
            f'{mark:<2}',
            _pad(tier, 3),
            f'{int(person.get("score") or 0):>3}',
            _pad(person.get('name') or '？', name_w),
            _pad(person.get('role') or '', role_w),
            f'{person.get("nation") or ""}·{person.get("era") or ""}',
            tail,
        ]).rstrip())
    return '\n'.join(rows)


# ---------------------------------------------------------------------------
# 商店 / 拍卖行的文案拼装
# ---------------------------------------------------------------------------


def remain_text(seconds) -> str:
    """剩余时间：``2 天 3 小时`` / ``12 分`` / ``刚刚结束``。"""
    try:
        total = max(0, int(seconds or 0))
    except (TypeError, ValueError):
        total = 0
    if total <= 0:
        return '刚刚结束'
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes = rest // 60
    if days:
        return f'{days} 天 {hours} 小时'
    if hours:
        return f'{hours} 小时 {minutes} 分'
    return f'{max(1, minutes)} 分'


def shop_lines(result: dict) -> list[str]:
    """``/商店`` 的文字内容（当前页的卡包 + 提示）。

    金币余额不在这里展示（那是框架「经济系统」插件的 ``/余额`` 的活），
    只给一句指路提示；买完/出价后的余额回显属于操作结果，仍然保留。
    """
    if not result.get('available', True):
        lines = [NO_ECONOMY, SHOP_USAGE]
        window = result.get('window') or []
        for offset, item in enumerate(window):
            lines.append(SHOP_ITEM.format(
                index=int(result.get('page') or 0) * int(result.get('per_page') or 1) + offset + 1,
                name=item.get('name') or item.get('key') or '卡包',
                cards=item.get('cards') or 1,
                price=item.get('price') or 0,
                owned=item.get('owned') or 0,
            ))
        return lines
    lines = [SHOP_BALANCE_HINT]
    window = result.get('window') or []
    if not window:
        lines.append(SHOP_EMPTY)
        return lines
    start = int(result.get('page') or 0) * int(result.get('per_page') or 1)
    for offset, item in enumerate(window):
        lines.append(SHOP_ITEM.format(
            index=start + offset + 1,
            name=item.get('name') or item.get('key') or '卡包',
            cards=item.get('cards') or 1,
            price=item.get('price') or 0,
            owned=item.get('owned') or 0,
        ))
    lines.append(SHOP_PAGE.format(page=int(result.get('page') or 0) + 1,
                                  pages=max(1, int(result.get('pages') or 1)),
                                  total=int(result.get('total') or len(window))))
    return lines


def auction_lines(result: dict, now: float | None = None) -> list[str]:
    """``/拍卖行`` 的文字内容（每条一行，带剩余时间）。"""
    items = result.get('items') or []
    if not items:
        return [AUCTION_LIST_EMPTY]
    lines = []
    for item in items:
        remain = item.get('remaining')
        if remain is None and now is not None:
            remain = max(0, int(item.get('ends_at') or 0) - int(now))
        if item.get('top_bid'):
            lines.append(AUCTION_LIST.format(
                id=item.get('id'), name=item.get('name') or '卡牌',
                start_price=item.get('start_price') or 0,
                top_bid=item.get('top_bid') or 0,
                bidder=_short_uid(item.get('top_bidder')),
                remain=remain_text(remain),
            ))
        else:
            lines.append(AUCTION_LIST_NO_BID.format(
                id=item.get('id'), name=item.get('name') or '卡牌',
                start_price=item.get('start_price') or 0,
                remain=remain_text(remain),
            ))
    return lines


def auction_mine_lines(result: dict) -> list[str]:
    """``/我的拍卖`` 的文字内容。"""
    items = result.get('items') or []
    if not items:
        return [AUCTION_MINE_EMPTY]
    lines = []
    for item in items:
        lines.append(AUCTION_MINE_LINE.format(
            id=item.get('id'), name=item.get('name') or '卡牌',
            status=AUCTION_STATUS.get(str(item.get('status') or ''), '未知'),
            start_price=item.get('start_price') or 0,
            top_bid=item.get('top_bid') or '—',
        ))
    return lines


def _short_uid(value) -> str:
    """出价人显示成 ``尾号 3 位``，避免把整串 QQ 号贴在群里。"""
    text = str(value or '').strip()
    if len(text) <= 4:
        return text or '匿名'
    return '…' + text[-4:]
