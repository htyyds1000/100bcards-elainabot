"""愿望系统（原版 100bcards `WISH_GROUPS` / `wishFor` / `pickWish` / `famousWish` … 的 1:1 移植）。

原版源码：`/home/dsh/100cards/analysis/game_original.js`
  - 2589 `correctedHistoricalWish`（依赖 2525 `HISTORICAL_WISH_FIXES`、2557 `HISTORICAL_WISH_REPLACEMENTS`）
  - 5481~5775 `WISH_GROUPS` / `WISH_CALLS` / `catalogWish` / `wishLines` / `famousWish` /
    `applyWish` / `availableWish` / `wishChoice` / `commonWish` / `wishFor` / `pickWish`

愿望文本数据（`WISH_GROUPS` / `WISH_CATALOG`）不再由 `wishLines(...)` 现算，而是直接读
`packdata/wish_groups.json`（219 组）与 `packdata/wish_catalog.json`（6532 条文本，id 1..6532），
这两份 JSON 就是原版运行时 `WISH_CATALOG` / `WISH_GROUPS` 的导出结果，**id 必须原样使用**。
本模块只负责"怎么选"：分组、可用性过滤、历史去重、名人愿望、阶段变体。
（这两份导出里曾有 17 处 U+FFFD 乱码，已按原版运行时逐条修好，`tests/test_wishes.py`
里的 `test_catalog_text_is_clean` 守着不再复现。）

逐字一致的两个要点：
  1. `random_for(salt)` 的 salt 用 `Math.imul` / `^` 的 32 位语义复刻（`to_i32` / `imul`）。
  2. `rng()` 的**调用顺序与次数**必须与原版完全相同 —— 原版大量使用 `a && rng()<x`
     的短路求值，Python 侧一律拆成 `if` 显式写出，不要合并、不要提前 return。
"""

from __future__ import annotations

import re

from . import data
from .rng import imul, pick, random_for, to_i32

# 原版 `WISH_CATALOG`（Map：文本 -> 愿望对象）与 `WISH_GROUPS`（Map：分组名 -> 愿望数组）
WISH_CATALOG: dict = data.WISH_CATALOG
WISH_GROUPS: dict = data.WISH_GROUPS

# 原版 `const WISH_BY_ID=[null,...WISH_CATALOG.values()]`：索引 = 愿望 id，0 号恒为 null。
# 导出数据的 id 连续（1..6532），这里仍按 id 落位，避免任何重新编号的可能。
WISH_BY_ID: list = [None] * (max(item['id'] for item in WISH_CATALOG.values()) + 1)
for _item in WISH_CATALOG.values():
    WISH_BY_ID[_item['id']] = _item
del _item

# 原版 `RECENT_WISH_LIMIT`（近 99 次抽卡的历史愿望去重窗口）
RECENT_WISH_LIMIT: int = data.RECENT_WISH_LIMIT

# ---------------------------------------------------------------------------
# 原版数据表（由 analysis/game_original.js 运行时导出，只保留中文；英文仅供原版 i18n）
# ---------------------------------------------------------------------------

# 原版 FAMOUS_OWN_WISHES：每位名人在 4 个年龄阶段的专属愿望（空串表示该阶段没有专属愿望）
FAMOUS_OWN_WISHES: dict = {
    80110003081: ['想做一个风一吹就会转的小风车', '希望瘟疫快点过去，学校能早点重新开门', '希望别人别再说那是他们先想到的', '希望造币厂的账目一笔都不出错'],
    87764628863: ['想知道指南针里的针为什么总指着一个方向', '希望能找到一份工作，哪怕只是在办公室里审文件', '希望能在湖上安安静静划一下午船', '希望世上的人别再造那种可怕的武器'],
    85150771076: ['希望父亲下次还给我讲那些长长的故事', '希望报纸别再被禁，文章能登出来', '希望这个月的房租和药钱都能凑齐', '希望那本书的后面几卷能写完'],
    37041506715: ['想把祭祀的礼器摆得和大人一样整齐', '希望能把管仓库的差事做得一丝不差', '希望有一位国君愿意真的用我的主张', '希望学生们把这些话记下来，传下去'],
    56415250727: ['希望能一直跟着叔叔的商队出远门', '希望做买卖时人人都守信用', '希望能找个安静的地方，好好想清楚一些事', '希望族人之间不再互相仇杀'],
    41881359021: ['想快点离开这座城，回到自己的国家', '希望能亲手把权力拿回自己手里', '希望能找到让人长生不老的药', ''],
    46744181390: ['想帮父亲把这张桌子做完', '希望湖上的渔民今天都能满载而归', '希望人们愿意原谅彼此', ''],
    38152896332: ['想知道宫墙外面的人过着怎样的日子', '希望能找到让人不再受苦的办法', '希望今天走过的村子里，有人能听进去', '希望弟子们不必再依赖我'],
    83538251081: ['希望军校里的同学别再笑话我的口音', '希望下一次炮兵阵地能由我来布置', '希望这部法典能比我活得更久', ''],
    75374688100: ['想看清楚鸟到底是怎么飞起来的', '希望老师能让我画那幅画里的一个天使', '希望这次能把手上的画真正画完', '希望笔记本里的那些想法有人能看懂'],
    78128519794: ['想看完城里来的那个戏班子的全部演出', '希望伦敦的剧场别再因为瘟疫关门', '希望新戏明天能演满场', ''],
    40194117777: ['想驯服那匹谁都不敢骑的马', '希望能看见世界的尽头', '希望士兵们愿意再跟我往东走一程', ''],
    68561929641: ['希望一家人能熬过这个冬天', '希望能找回被抢走的妻子', '希望草原上的部落不再互相争斗', '希望儿子们不要为了位子反目'],
    44841251513: ['希望能像姑父马略那样被人记住', '希望海盗快点收到赎金，放我回去', '希望能顺利渡过那条河', '希望三月这几天平平安安'],
    39723547474: ['想知道海边那些小动物身体里长什么样', '希望老师能多讲一点，哪怕我们意见不同', '希望那个学生将来别忘了我教他的东西', '希望学园里的书能保存下去'],
    84816746412: ['想把收集的甲虫全部认出来', '希望这次出海不要晕船', '希望能把这本书写得让人挑不出毛病', '希望花园里的蚯蚓实验能做完'],
    38991290400: ['希望能在摔跤比赛里赢一次', '希望老师能平安无事', '希望学园能一直办下去', '希望能写完最后那篇对话'],
    38313557718: ['想跟父亲学好雕石头', '希望能在战场上把战友带回来', '希望今天在集市上能遇到一个愿意和我辩到底的人', '希望我走以后，朋友们别太难过'],
    83577773326: ['希望父亲今晚别再逼我练琴到天亮', '希望能去维也纳，见见那位大师', '希望耳朵能再听清楚一点', '希望新写的这首曲子，有人能听得懂'],
    83150908241: ['希望下一站的宫廷里也有人喜欢我弹琴', '希望大主教能放我走', '希望这首委托的曲子能按时写完', ''],
    78123519997: ['希望能像父亲一样弹好琉特琴', '希望教堂里那盏吊灯再多摆一会儿', '希望明晚天晴，能再看看木星', '希望眼睛还能再看清楚一点'],
    87213451893: ['希望能偷偷上完那门不让女孩上的课', '希望能攒够钱去巴黎读书', '希望那间漏雨的棚屋里的实验能有结果', '希望战场上的伤员能更快被查出伤在哪里'],
    36732476290: ['想知道水为什么总是往低处流', '希望书库里的书能都读一遍', '希望少些人为了名声争来争去', '希望出了这道关就能清清静静地走'],
    87896429107: ['希望父亲能把画笔交给我', '希望下个月能付得起画室的房租', '希望这幅画能让人看见那座城发生了什么', '希望还能每天画画，一直画下去'],
    86696014945: ['希望家里那只猫的背上再冒一次火花', '希望能去美国，见到那位发明家', '希望能把电送到每一户人家', '希望窗台上的鸽子今天也来'],
    58897792085: ['想学会舞剑，像侠客一样', '希望能走遍天下的名山', '希望能有人陪我喝酒看月亮', '希望能再一次被召回长安'],
    84816783859: ['希望能借到更多的书，晚上就着火光读', '希望能在法庭上为人说句公道话', '希望这个国家不要分成两半', '希望战争结束后，大家能放下仇恨'],
    87303500653: ['希望不再说谎，也不怕黑', '希望坐火车时不会再被赶下车', '希望人们不用武器也能争回公道', '希望这片土地不要因为信仰分裂'],
}

# 原版 FAMOUS_WISH_SPECIAL：少数人的人生在中途转向 —— {id: [(起月, 止月, 愿望分组), …]}
FAMOUS_WISH_SPECIAL: dict = {
    89369473026: [(168, 312, 'famous-painter-youth')],
}

# 原版 WU_ZETIAN_EMPRESS_WISH：追加在目录末尾的武则天愿望（文本对齐导出目录里的 id）
WU_ZETIAN_EMPRESS_WISH_TEXT: str = '想等陛下身子好些，一家人安安稳稳吃顿饭'

# 原版 CHIANG_WISHES：蒋介石按年龄分段的 8 条愿望
CHIANG_WISH_TEXTS: tuple = (
    '希望母亲少为家里的事操心',  # id=6525
    '想把军事课程学好，早日回国',  # id=6526
    '希望自己能带好手下的队伍',  # id=6527
    '希望手下那些将领能真正听从我的调遣',  # id=6528
    '希望今晚能少收到几封战事失利的电报',  # id=6529
    '想知道自己究竟是从哪一步开始走错的',  # id=6530
    '希望手头的事情能一件件安排妥当',  # id=6531
    '希望有一天还能回故乡看看',  # id=6532
)

# 原版 COMMON_WISHES_BY_GROUP：五个"常见愿望"池（文本 -> 目录里的 item，运行时加 common 标记）
COMMON_WISH_TEXTS: dict = {
    'food': [
        '希望能吃饱饭',  # kind=food id=4055
        '希望家里人都能吃饱饭',  # kind=food id=4056
        '希望明天也有饭吃',  # kind=food id=4057
        '想好好吃一顿热饭',  # kind=food id=4058
    ],
    'money': [
        '希望能赚大钱',  # kind=money id=4059
        '想攒够钱，让家里人过得好一点',  # kind=money id=4060
        '希望手头别再缺钱',  # kind=money id=4061
        '想还清欠的钱',  # kind=money id=4062
    ],
    'health': [
        '希望自己的病能早点好',  # kind=heal id=4063
        '希望生病时看得起病',  # kind=care id=4064
        '希望身体能好起来',  # kind=heal id=4065
        '希望下次生病也买得起药',  # kind=care id=4066
    ],
    'cherish': [
        '想一直和爱人在一起',  # kind=stayTogether id=4067
        '希望父母长命百岁',  # kind=familyLives id=4068
        '希望孩子别死在我前面',  # kind=familyLives id=4069
        '希望自己能长生不老',  # kind=longLife id=4070
        '希望家人一直平安',  # kind=familyLives id=4071
    ],
    'child': [
        '想再玩一会儿才回家',  # kind=play id=4072
        '想快点长大',  # kind=growUp id=4073
        '希望明天还能和朋友一起玩',  # kind=play id=4074
    ],
}

# 原版 HISTORICAL_WISH_FIXES：{id: [(起月, 愿望文本), …]}，名人本人的阶段性专属愿望
HISTORICAL_WISH_FIXES: dict = {
    90485193143: [
        (192, '想把飞行执照考下来'),
        (385, '希望能把试飞时学到的东西用在太空飞行上'),
        (461, '希望降落时能找到一块平坦的月面'),
        (468, '希望下一个去月球的人，能从我们的记录里学到东西'),
    ],
    90499307358: [
        (264, '想把这次飞行的每个步骤都记清楚'),
        (396, '希望能在轨道上把两艘飞船顺利接到一起'),
        (459, '希望他们从月面起飞后，能顺利跟指令舱会合'),
        (466, '想把独自在月球轨道上的感受记下来'),
    ],
    89966439082: [
        (252, '希望每次训练飞行都能把飞机安全带回来'),
        (453, '希望飞船绕完地球还能平安返回'),
        (488, '希望我的飞行记录能帮助下一批宇航员'),
        (918, '希望这次上太空能弄清人在年老时有哪些身体变化'),
    ],
    90702182651: [
        (252, '希望下次训练能把降落练得更稳'),
        (312, '希望飞船绕地球一圈后能按计划返回'),
        (326, '希望自己还能继续飞行，把训练经验教给其他人'),
    ],
    89206317686: [
        (445, '想让这台机器能照着写下来的步骤依次算下去'),
        (541, '希望写程序的人可以把常用步骤交给编译程序处理'),
        (625, '想让不同的机器也能理解同一种编程语言'),
    ],
    89802788143: [
        (306, '希望有更多年轻人站出来争取平等的权利'),
        (529, '希望隔着牢门，外面的人也能听见我们的声音'),
        (859, '希望谈判能让所有人都有投票的权利'),
        (910, '希望刚有选举权的人，往后的日子也能一点点变好'),
    ],
    78123519997: [
        (360, '想量出斜面上滚下的小球，每一段分别走了多久'),
        (546, '想把望远镜磨得更清楚，看看天上的光点究竟是什么'),
        (551, '希望明晚天晴，我能再看看木星附近那几个光点'),
        (563, '想弄清金星的明暗变化说明了什么'),
        (875, '希望力学手稿能在我看不清字之前整理完'),
    ],
    73806755601: [
        (408, '希望船队借着季风走到目的地，一艘也别掉队'),
        (546, '希望船队能辨清新海岸的位置，也能和当地人好好说话'),
        (714, '希望最后这趟远航，老水手和新来的都能平安归来'),
    ],
    43617863174: [
        (294, '希望能找到往西去的路，也找到月氏人'),
        (438, '希望能把西域各地的道路和物产报给朝廷'),
    ],
    65401339203: [
        (558, '希望这段旧事能从几部不同的史书里核对清楚'),
        (786, '希望后人查阅这部编年史时，能知道每件事的前因后果'),
    ],
    82139181903: [
        (427, '想把人为什么会在意别人如何看待自己讲清楚'),
        (523, '想弄清分工是怎样让一个作坊做出更多东西的'),
        (631, '希望有人能从这些例子里看出，财富是怎样积累起来的'),
    ],
    91335335526: [
        (347, '希望照片能让人认真看看那些劳动者的生活'),
        (647, '想让这片地再长出树来，也想把变化拍下来'),
    ],
    89552293038: [
        (267, '希望这卷胶片能把战地上刚刚发生的事留下来'),
    ],
    83284247468: [
        (831, '想用同一座富士山画出不同的水、云和人间景象'),
        (951, '希望手还稳的时候，能把线条画得更有生气'),
    ],
    75937021400: [
        (270, '希望石头的重量能顺着衣褶落下去'),
        (314, '想把这块旧石料里还能留下的形体找出来'),
        (394, '希望从礼拜堂地上抬头，也看得清画中每个人的动作'),
        (858, '希望穹顶的图画得足够清楚，交到工匠手里还能照着做下去'),
    ],
    86028701572: [
        (470, '希望这座门上的人物，有些只靠姿势就能让人看懂'),
    ],
    88730760089: [
        (282, '希望下一次飞行训练能自己把飞机稳稳落下'),
        (418, '希望跨洋飞行时，云和风别把航线偏得太远'),
        (419, '希望这次飞行能让更多女性有机会学开飞机'),
        (474, '希望下一段绕地球的航程还能看得清地标'),
    ],
    88973767360: [
        (287, '希望夜里送航空邮件时，也能辨清航线'),
        (303, '希望飞越大西洋时，油量撑得到巴黎'),
        (304, '希望接下来飞长途的人，能知道哪一段最容易迷航'),
    ],
    73975631688: [
        (666, '希望这一页的每个字都能压得清楚，下一页也一样'),
    ],
    64395533724: [
        (822, '想让烧好的字拆开再排，也能把下一页印整齐'),
    ],
    39140235097: [
        (393, '希望滑翔的时候，机翼能按我们想的方式转过来'),
        (440, '希望这次有动力的飞行，离地后还能控制方向'),
    ],
    75451399853: [
        (341, '想再量一次机翼的升力，看看哪里还能改'),
        (388, '希望起飞以后，这台机器能稳稳多飞一段'),
    ],
    84812956979: [
        (180, '想让同学只用指尖就能把一整行字读下去'),
    ],
    85225810904: [
        (404, '希望病房能通风，伤病员也都能换上干净的床单'),
        (452, '希望图上这些数字能说明，有多少病人原本可以活下来'),
    ],
    84100267503: [
        (506, '希望感光板能把窗外的影子留得再久一点'),
        (614, '希望别人也能按这套方法留下清楚的影像'),
    ],
    86289084331: [
        (370, '想听机器把刚刚说进去的话原样放出来'),
    ],
    86189018868: [
        (216, '希望这一段独白，剧院最后一排也能听得清'),
    ],
    75886677431: [
        (438, '想写清楚地球也在运动时，看到的天体位置该怎么算'),
    ],
    91199520620: [
        (512, '希望今天还能平稳地走几步，把想说的话亲口告诉大家'),
    ],
}

# 原版 HISTORICAL_WISH_REPLACEMENTS：当原愿望明显不合时代/身份时的替换文本
HISTORICAL_WISH_REPLACEMENTS: dict = {
    'training': '希望接下来的训练能顺利完成',
    'flight': '希望这次飞行时，每一步都能按计划做完',
    'economy': '希望能从这些账目里看清价格为什么会变',
    'economyYouth': '想弄清为什么同一种东西在两处市场卖得不一样贵',
    'economyElder': '希望后来研究这些问题的人，能用新的证据再算一遍',
    'elected': '希望接手的人能把这项工作接着做下去',
    'clock': '想弄明白影子为什么会在一天里慢慢移过去',
    'earlyStudy': '想找一个能安静算题和记笔记的地方',
    'earlySupport': '希望有人愿意让我继续做手头的研究',
    'computation': '希望换个办法以后，算出来的结果也一样',
    'proof': '希望我能弄清这两条看起来无关的结论为什么能连在一起',
    'laboratory': '希望今天的结果可以再做出来一次',
    'scholarship': '希望这次能多抄几段想留下来的文字',
    'manuscript': '希望写下来的这些篇章能有人耐心读一读',
    'official': '希望能遇到一位愿意让我做实事的人',
    'childhoodReading': '想把今天听来的那段话再记牢一点',
    'dance': '希望能把这段舞步练得又稳又轻',
    'danceLate': '想把以前练过的那段舞再跳一次',
    'marble': '想把石料里还没露出来的形体再理清一点',
    'overland': '希望探清下一段陆路上哪里能饮水和歇脚',
}

# 有直接选举传统的国家：这些国家的"总统/首相/总理"不会盼着"儿孙别为这把椅子反目"
ELECTED_OFFICE_COUNTRIES: frozenset = frozenset((
    'US',
    'GB',
    'CA',
    'AU',
    'NZ',
    'IN',
    'JP',
    'ZA',
    'BR',
    'AR',
    'CL',
    'MX',
    'KR',
    'PH',
    'IS',
    'IE',
    'IL',
))

# 东亚科举圈：这些国家/地区之外，古代不会有"考试能中"这种愿望
EAST_ASIAN_EXAM_COUNTRIES: frozenset = frozenset((
    'CN',
    'TW',
    'HK',
    'MO',
    'KR',
    'KP',
    'VN',
))

# 张骞（走陆路出使，「海的那边」要改成陆路）、李嘉图（先做股票经纪再写经济学）
ZHANG_QIAN_ID: int = 43617863174
DAVID_RICARDO_ID: int = 83617642782

# ---------------------------------------------------------------------------
# 目录查表
# ---------------------------------------------------------------------------


def catalog_wish(text: str, kind: str | None = None) -> dict:
    """原版 `catalogWish(text, kind)`：返回目录里的愿望对象（文本已在目录中则沿用原 kind/goal/id）。"""
    item = WISH_CATALOG.get(text)
    if item is not None:
        return item
    # 本移植只处理"目录已导出"的情况；万一缺失就按原版规则现造一条（不参与编号稳定性）。
    if kind is None:
        raise KeyError(f'愿望目录里没有这条文本：{text}')
    goal = re.sub(r'^(?:希望自己能|但愿能|希望能|盼着|只想|就想|愿能|希望|想)', '', text)
    return {'text': text, 'kind': kind, 'goal': goal, 'id': 0}


def wish_by_id(wish_id) -> dict | None:
    """原版 `WISH_BY_ID[id]`：越界（或非整数）返回 None，等价于 JS 的 undefined。"""
    if isinstance(wish_id, bool) or not isinstance(wish_id, (int, float)):
        return None
    if isinstance(wish_id, float):
        if not wish_id.is_integer():  # JS 里 `数组[3.7]` 同样是 undefined
            return None
        wish_id = int(wish_id)
    if wish_id < 0 or wish_id >= len(WISH_BY_ID):
        return None
    return WISH_BY_ID[wish_id]


def _catalog(text: str) -> dict:
    item = WISH_CATALOG.get(text)
    if item is None:  # 数据一致性检查：导出目录必须包含原版的全部文本
        raise KeyError(f'愿望目录里没有这条文本：{text}')
    return item


# 原版 `COMMON_WISH_ITEMS`：五个"常见愿望"池，item 上带 `common: true` 标记
COMMON_WISH_ITEMS: dict = {
    group: [{**_catalog(text), 'common': True} for text in texts]
    for group, texts in COMMON_WISH_TEXTS.items()
}

# 原版 `WU_ZETIAN_EMPRESS_WISH` / `CHIANG_WISHES`（catalogWish 追加在目录末尾，id 沿用导出值）
WU_ZETIAN_EMPRESS_WISH: dict = _catalog(WU_ZETIAN_EMPRESS_WISH_TEXT)
CHIANG_WISHES: list = [_catalog(text) for text in CHIANG_WISH_TEXTS]

# 原版 `FAMOUS_WISH_ROLES`：职业正则 -> 名人愿望角色（按顺序取第一个命中）
FAMOUS_WISH_ROLES: list = [
    (re.compile(r'SOCCER|BASKETBALL|TENNIS|BOXER|MARTIAL|SWIMMER|ATHLETE|CRICKETER|RACING|SKATER|WRESTLER|GYMNAST|CYCLIST|GOLFER'), 'athlete'),
    (re.compile(r'PAINTER|SCULPTOR|ARCHITECT|DESIGNER|COMIC ARTIST|PHOTOGRAPHER'), 'artist'),
    (re.compile(r'COMPOSER|MUSICIAN|SINGER|DANCER|CONDUCTOR'), 'musician'),
    (re.compile(r'WRITER|JOURNALIST|POET'), 'writer'),
    (re.compile(r'FILM DIRECTOR|PRODUCER'), 'director'),
    (re.compile(r'ACTOR|COMEDIAN'), 'actor'),
    (re.compile(r'EXPLORER|PILOT|ASTRONAUT|PIRATE'), 'explorer'),
    (re.compile(r'BUSINESS|ECONOMIST'), 'business'),
    (re.compile(r'MATHEMATICIAN|PHYSICIST|ASTRONOMER|CHEMIST|BIOLOGIST|GEOLOGIST|INVENTOR|ENGINEER|PHYSICIAN|COMPUTER'), 'scientist'),
]

# 原版 `FAMOUS_WISH_BY_CATEGORY`：HISTORICAL_CATEGORIES 下标 -> 名人愿望角色（null 表示走职业正则）
FAMOUS_WISH_BY_CATEGORY: list = ['scientist', 'philosopher', 'ruler', 'general', 'minister', 'religious', None]

# correctedHistoricalWish 用到的几个正则
_RE_ELECTED_TITLE = re.compile(r'总统|首相|总理')
_RE_MATHEMATICIAN_TITLE = re.compile(r'数学家')
_RE_ECONOMY_WISH = re.compile(r'小买卖|橱窗|生意|起步的钱|合伙人|大买卖|公司|账面|产业')
_RE_DANCE_WISH = re.compile(r'练琴|嗓子|没写完的曲子|写出一首')
_RE_COMMON_TEXT = re.compile(r'[，。]')


# ---------------------------------------------------------------------------
# 名人愿望（famousWish / correctedHistoricalWish）
# ---------------------------------------------------------------------------


def famous_wish(identity: dict, age: int, year: int) -> dict | None:
    """原版 `famousWish({id,historical},age,year)`：名人的愿望由身份/职业/年龄阶段决定。"""
    person_id = identity['id']
    historical = identity.get('historical')

    profile = data.historical_profile(person_id)
    if profile:
        # 档案型名人：阶段表 [[起月, 愿望文本, 英文], …]，取最后一个 age >= 起月 的阶段
        stage = None
        for entry in profile[3]:
            if age >= entry[0]:
                stage = entry
        # 这类愿望由年龄+身份完全决定，所以 id 恒为 0（礼包码不需要新愿望 id）
        return {'text': stage[1], 'kind': 'famous', 'id': 0} if stage else None

    if person_id == data.CHIANG_ID:
        a = age / 12
        index = 0 if a < 14 else 1 if a < 24 else 2 if a < 37 else 3 if a < 49 else 4 if a < 61 else 5 if a < 68 else 6 if a < 81 else 7
        return CHIANG_WISHES[index]

    if (historical or {}).get('qid') == 'Q9738' and 655 <= year < 684:
        return WU_ZETIAN_EMPRESS_WISH

    category_index = (historical or {}).get('categoryIndex')
    role = FAMOUS_WISH_BY_CATEGORY[category_index] if isinstance(category_index, int) and 0 <= category_index < len(FAMOUS_WISH_BY_CATEGORY) else None
    if role is None:
        occupation = (historical or {}).get('occupation') or ''
        role = 'other'
        for pattern, name in FAMOUS_WISH_ROLES:
            if pattern.search(occupation):
                role = name
                break

    stage = 0 if age < 14 * 12 else 1 if age < 30 * 12 else 2 if age < 55 * 12 else 3
    special = None
    for item in FAMOUS_WISH_SPECIAL.get(person_id, ()):  # 原版 Array.find：取第一个命中的区间
        if item[0] <= age < item[1]:
            special = item
            break

    own = FAMOUS_OWN_WISHES.get(person_id)
    if special:
        group = special[2]
    elif own and own[stage]:
        group = f'own-{person_id}-{stage}'
    else:
        group = f'famous-{role}-{stage}'

    wish = wish_choice(group, random_for(person_id, to_i32(0x3A11C5 ^ imul(age, 0x9E3779B9))))
    return corrected_historical_wish(person_id, historical, age, year, wish)


def corrected_historical_wish(person_id: int, historical: dict | None, age: int, year: int, wish: dict | None) -> dict | None:
    """原版 `correctedHistoricalWish(id,historical,age,year,wish)`：把明显不合时代/身份的愿望换掉。"""
    personal = None
    for entry in HISTORICAL_WISH_FIXES.get(person_id, ()):
        if age >= entry[0]:
            personal = entry
    if personal:
        return {'text': personal[1], 'kind': 'famous', 'id': 0}
    if not wish:
        return wish

    historical = historical or {}
    occupation = historical.get('occupation')
    country = historical.get('country')
    category_index = historical.get('categoryIndex')
    text = wish['text']

    row = data.PEOPLE_BY_ID.get(person_id)
    raw_title = row[3] if row is not None and len(row) > 3 else None
    if raw_title is None:
        raw_title = historical.get('title')
    raw_title = '' if raw_title is None else str(raw_title)

    ruler_with_election = (
        category_index == 2
        and _RE_ELECTED_TITLE.search(raw_title) is not None
        and (
            country in ELECTED_OFFICE_COUNTRIES
            or (country == 'FR' and year >= 1870)
            or (country == 'DE' and year >= 1949)
        )
    )
    mathematician = occupation == 'MATHEMATICIAN' or _RE_MATHEMATICIAN_TITLE.search(raw_title) is not None
    office_exam = category_index == 4 and ((country not in EAST_ASIAN_EXAM_COUNTRIES and year < 1800) or (country == 'CN' and year < 605))

    correction = None
    if occupation == 'ASTRONAUT' and age >= 14 * 12:
        correction = 'training' if age < 18 * 12 else 'flight'
    elif occupation == 'ECONOMIST' and category_index == 6 and person_id != DAVID_RICARDO_ID and _RE_ECONOMY_WISH.search(text) is not None:
        correction = 'economyYouth' if age < 18 * 12 else 'economy' if age < 55 * 12 else 'economyElder'
    elif ruler_with_election and text == '希望儿孙们别为了这把椅子反目':
        correction = 'elected'
    elif year < 1200 and text == '想把家里的钟拆开看看':
        correction = 'clock'
    elif year < 1400 and text == '希望能有一间自己的小实验室' and (mathematician or occupation == 'LINGUIST' or occupation == 'PHILOSOPHER'):
        correction = 'earlyStudy'
    elif year < 1450 and text == '希望研究的钱能批下来':
        correction = 'earlySupport'
    elif text == '希望明天观测是个晴天':
        if mathematician or occupation == 'COMPUTER SCIENTIST' or occupation == 'LINGUIST':
            correction = 'computation'
        elif occupation == 'CHEMIST':
            correction = 'laboratory'
    elif year < 1200 and mathematician and text == '希望这个实验能成功':
        correction = 'proof'
    elif year < 1500 and text == '希望这次稿子别被退回来':
        correction = 'manuscript'
    elif year < 500 and text == '希望第一本书能出版':
        correction = 'scholarship'
    elif office_exam and text == '希望这次考试能中':
        correction = 'official'
    elif office_exam and text == '希望能考个好名次让家里高兴':
        correction = 'childhoodReading'
    elif occupation == 'DANCER' and _RE_DANCE_WISH.search(text) is not None:
        correction = 'danceLate' if age >= 55 * 12 else 'dance'
    elif occupation == 'SCULPTOR' and text == '希望能画出心里那种颜色':
        correction = 'marble'
    elif person_id == ZHANG_QIAN_ID and text == '想知道海的那边是什么':
        correction = 'overland'

    if correction:
        return {'text': HISTORICAL_WISH_REPLACEMENTS[correction], 'kind': 'famous', 'id': 0}
    return wish


# ---------------------------------------------------------------------------
# 普通人愿望（wishChoice / commonWish / wishFor / pickWish）
# ---------------------------------------------------------------------------


def wish_choice(group: str, rng) -> dict:
    """原版 `wishChoice(group,rng)`：从分组里均匀抽一条。"""
    return pick(WISH_GROUPS[group], rng)


def common_wish(group: str, rng) -> dict:
    """原版 `commonWish(group,rng)`：从"常见愿望"池里抽一条（item 带 common 标记）。"""
    return pick(COMMON_WISH_ITEMS[group], rng)


def wish_for(identity: dict, age: int, year: int, attributes: list) -> dict | None:
    """原版 `wishFor(identity,age,year,attributes)`：一条卡牌的愿望（age 单位是月）。"""
    if age < 72:
        return None
    if identity.get('historical'):
        return famous_wish(identity, age, year)
    rng = random_for(identity['id'], to_i32(0x51D729A3 ^ imul(age, 0x9E3779B9)))
    wish = pick_wish(identity, age, year, attributes, rng)
    # 明智属性够高、或者抽到的是短句常见愿望时，直接用它；否则再抽一次"阶段变体/直白版"
    if attributes[1]['score'] >= 25 or (wish.get('common') and _RE_COMMON_TEXT.search(wish['text']) is None):
        return wish
    return wish_choice(('direct-' if rng() < 0.2 else 'variant-') + wish['kind'], rng)


def pick_wish(identity: dict, age: int, year: int, attributes: list, rng) -> dict:
    """原版 `pickWish`：按年龄/年代/六维分数逐层判断该抽哪一组愿望。

    注意：每一次 `rng()` 的调用都与原版的短路求值一一对应，顺序不能变。
    """
    scores = [attribute['score'] for attribute in attributes]
    body, intellect, happiness, fame = scores[0], scores[1], scores[2], scores[3]
    luck = scores[5]
    child = age < 168
    elder = age >= 720
    forage = year < -8000
    modern = year >= 1880
    money = year >= -500 and (modern or data.PROFILES[identity['profile']][3] not in ('tribal', 'woven'))
    health_chance = 0.40 - body * 0.01 if body <= 20 else 0.10 if body <= 40 else 0.027

    if rng() < health_chance:
        if (not child) and money and rng() < 0.22:
            return common_wish('health', rng)
        if child:
            group = 'healChild'
        elif money and rng() < 0.38:
            group = 'care'
        else:
            group = 'health'
        return wish_choice(group, rng)

    cherish_chance = 0.28 + min(0.12, (happiness - 80) * 0.006) if happiness >= 80 else 0.065
    if rng() < cherish_chance:
        if (not child) and rng() < 0.20:
            return common_wish('cherish', rng)
        return wish_choice('childCherish' if child else 'cherish', rng)

    if child:
        if rng() < 0.16:
            return common_wish('child', rng)
        if rng() < (0.24 if forage else 0.09):
            return common_wish('food', rng) if rng() < 0.50 else wish_choice('food', rng)
        return wish_choice('child', rng)

    if (not modern) and rng() < (0.24 if forage else 0.17):
        return common_wish('food', rng) if rng() < 0.52 else wish_choice('food' if forage else 'farm', rng)

    if money and rng() < (0.18 if modern else 0.11):
        return common_wish('money', rng) if rng() < 0.48 else wish_choice('money', rng)

    if elder and rng() < 0.27:
        return wish_choice('elder', rng)

    if luck <= 16 and rng() < 0.13:
        return wish_choice('quiet', rng)

    if fame >= 85 and rng() < 0.22:
        return wish_choice('quiet', rng)

    if intellect >= 80 and rng() < 0.15 and year >= -2500:
        return wish_choice('learn', rng)

    if forage:
        return wish_choice(pick(['forage', 'strength', 'food', 'travel'], rng), rng)

    if modern:
        choices = ['work', 'memory', 'travel', 'learn', 'strength', 'quiet', 'modern', 'modern']
    else:
        choices = ['farm', 'work', 'memory', 'travel', 'strength', 'quiet']
        if year >= -2500:
            choices.append('learn')
    return wish_choice(pick(choices, rng), rng)


# ---------------------------------------------------------------------------
# 抽卡时的愿望改写（applyWish / availableWish / rememberWish）
# ---------------------------------------------------------------------------


def apply_wish(person: dict, wish_id) -> dict:
    """原版 `applyWish(person,id)`：把礼包/存档里指定的愿望写回 person（kind 不符则原样返回）。"""
    # 档案型名人、蒋介石、武则天这三类人的愿望由身份决定，任何礼包都不能覆盖
    if data.historical_profile(person['id']) or person['id'] == data.CHIANG_ID or person.get('wishId') == WU_ZETIAN_EMPRESS_WISH['id']:
        return person
    wish = wish_by_id(wish_id)
    if not wish or wish['kind'] != person.get('wishKind'):
        return person
    if person.get('historical') and wish['kind'] == 'famous':
        nxt = corrected_historical_wish(person['id'], person['historical'], person['age'], person['year'], wish)
    else:
        nxt = wish
    return {**person, 'wish': nxt['text'], 'wishId': nxt['id']}


def available_wish(person: dict, seen: set) -> dict:
    """原版 `availableWish(person,seen)`：与近 99 次历史愿望去重（同 id 或同 goal 都算重复）。"""
    if not person.get('wishId') or person.get('wishKind') == 'famous':
        return person

    recent_goals = set()
    for wish_id in seen:
        item = wish_by_id(wish_id)
        recent_goals.add(item['goal'] if item else None)

    own = wish_by_id(person['wishId'])
    # 原版这里直接 WISH_BY_ID[person.wishId].goal（目录里没有就会抛错）；移植版对脏数据更宽容：
    # own 取不到时按"没被占用"处理，直接原样返回。
    if (person['wishId'] not in seen) and (own is None or own['goal'] not in recent_goals):
        return person

    pool = WISH_GROUPS['variant-' + person['wishKind']]
    rng = random_for(person['id'], to_i32(0x275694A1 ^ imul(person['age'], 0x7FEB352D)))
    start = int(rng() * len(pool))
    fallback = 0 if person['wishId'] in seen else person['wishId']
    for i in range(len(pool)):
        wish = pool[(start + i) % len(pool)]
        if wish['id'] in seen:
            continue
        if wish['goal'] not in recent_goals:
            return apply_wish(person, wish['id'])
        if not fallback:
            fallback = wish['id']
    return apply_wish(person, fallback)


def remember_wish(history: list, wish_id) -> list:
    """原版 `rememberWish(history,id)`：把这次抽到的愿望记进最近历史（最多 99 条）。"""
    return [*history[-(RECENT_WISH_LIMIT - 1):], wish_id or 0]
