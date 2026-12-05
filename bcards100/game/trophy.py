"""奖杯（成就）系统（原版 `TROPHY_TRACKS` / `trophyStates` / `checkTrophies` 的 1:1 移植）。

原版源码：`/home/dsh/100cards/analysis/game_original.js` 12433~12560 行。

原版的数据结构：

    TROPHY_GRADES  5 档杯子的配色（白/蓝/紫/橙/彩虹），下标就是"等级色"
    TROPHY_ERAS    时代分界的四个年份（-1000/500/1500/1900），`collection.stats` 用它算 eraMin
    TROPHY_TRACKS  47 条轨道：{id, name, goal(n), steps:[[目标,等级], …], value(stats)}
                   `retired:true` 的是历史遗留轨道（3 条：refresh / ads … 见下），
                   只有已经达成过才会出现在状态列表里，且一律显示为"已完成"。

本模块把它们数据化：`goal(n)` 换成中文模板 `goal_template`（`{n}` 就是原版的 `${n}`），
`value(stats)` 换成 `value_key`（指向 `stats_of(save)` 的字段）。除此之外的规则
——"达档 = 目标不超过当前值的档数"、档位下标、退休轨道的裁剪、`total` 轨道最后追加
——全部照抄原版 `trophyStates`。

对外 API：

    TROPHY_TRACKS                47 条轨道数据（与原版逐字一致）
    grade_of(level) -> int       档位 → 等级色 0..4（= 原版 `cupIcon` 里的夹取）
    track_states(save) -> list   每条轨道的当前值/达档数/档位/下一目标/完成度
    check(save) -> dict          检测新达成的奖杯并写回 `seen`
    summary(save) -> dict        总进度（对应奖杯界面的 "n / m" 与各等级计数）

存档字段（与原版一致）：`trophy = {'seen': {track: 达档数}, 'n': {计数器}, 'kinds': [卡包名], 'day': 'y-m-d'}`。
老档没有 `n` 时只有 `legacy = {market, gifts, ads, streak}` 四个计数器（原版 `old.n ?? old.legacy`）。
"""

from __future__ import annotations

import copy

from . import collection

# 原版 `TROPHY_GRADES`：每个等级两色（填充色, 描边色）。0 白 1 蓝 2 紫 3 橙 4 彩虹。
TROPHY_GRADES = [
    ['#f6f8fb', '#8d98ac'],
    ['#6aa8ff', '#1d4fc0'],
    ['#b98cff', '#5a2ac0'],
    ['#ffb347', '#c96a08'],
    ['#ffffff', '#7a3fe0'],
]

# 原版 `TROPHY_ERAS`：出生年份 >= 这些值的个数就是"第几个时代"（`collection.stats` 用）
TROPHY_ERAS = [-1000, 500, 1500, 1900]

# 原版四条简写：TW=白 TB=蓝 TP=紫 TO=橙 TX=彩虹（= `steps` 里的等级色）
TW, TB, TP, TO, TX = 0, 1, 2, 3, 4

# 原版 `attrTrack` 的六条属性轨道：id / 名字 / 属性名 / 档位表
_ATTR_TRACKS = [
    ('body', '强健', '体质', [[20, TW], [100, TB], [300, TP], [800, TO], [1200, TX]]),
    ('mind', '聪慧', '智力', [[20, TW], [100, TB], [300, TP], [800, TO], [1200, TX]]),
    ('joy', '喜乐', '幸福', [[20, TW], [100, TB], [250, TP], [700, TO], [960, TX]]),
    ('fame', '闻名', '名气', [[1, TB], [3, TP], [8, TO], [12, TX]]),
    ('looks', '俊美', '相貌', [[10, TW], [60, TB], [200, TP], [500, TO], [720, TX]]),
    ('luck', '幸运', '运气', [[5, TW], [20, TB], [60, TP], [150, TO], [210, TX]]),
]

# 原版 `tn(key)` 读到的计数器字段（`save.trophy.n`），顺序照抄原版出现顺序
COUNTER_KEYS = (
    'ten', 'gold', 'blue', 'twin', 'hotMax', 'dryMax', 'night', 'dawn', 'streak',
    'market', 'refresh', 'shares', 'gifts', 'ads',
)


def _track(track_id, name, goal_template, steps, value_key, retired=False):
    """构造一条轨道（字段顺序与原版 `{id,name,goal,steps,value}` 对齐，retired 放最后）。"""
    return {
        'id': track_id,
        'name': name,
        'goal_template': goal_template,
        'steps': [[goal, grade] for goal, grade in steps],
        'retired': bool(retired),
        'value_key': value_key,
    }


# 原版 `TROPHY_TRACKS`：47 条，逐字照抄（`attrTrack(...)` 六条按原位插在 hex 之后）
TROPHY_TRACKS = [
    _track('open', '开包', '开启 {n} 包', [[50, TW], [300, TB], [1000, TP], [2500, TO], [3600, TX]], 'draws'),
    _track('cards', '收藏', '拥有 {n} 张卡', [[50, TW], [300, TB], [1000, TP], [2500, TO], [3600, TX]], 'cards'),
    _track('level', '等级', '升到 {n} 级', [[10, TW], [30, TB], [80, TP], [110, TO], [160, TX]], 'level'),
    _track('r', 'R', '拥有 {n} 张 R', [[10, TW], [100, TB], [300, TP], [800, TO], [1200, TX]], 'r'),
    _track('sr', 'SR', '拥有 {n} 张 SR', [[1, TW], [20, TB], [80, TP], [250, TO], [350, TX]], 'sr'),
    _track('ssr', 'SSR', '拥有 {n} 张 SSR', [[1, TB], [5, TP], [15, TO], [25, TX]], 'ssr'),
    _track('ur', 'UR', '拥有 {n} 张 UR', [[1, TP], [3, TO], [6, TX]], 'ur'),
    _track('rainbow', '全家福', '集齐 {n} 种稀有度', [[5, TP]], 'rainbow'),
    _track('places', '环游', '收集 {n} 个地区的人', [[20, TW], [40, TB], [55, TP], [63, TO], [66, TX]], 'places'),
    _track('home', '同乡会', '同一个地区收集 {n} 人', [[30, TW], [100, TB], [250, TP], [450, TO], [500, TX]], 'placeMax'),
    _track('eras', '穿越', '五个时代各收集 {n} 人', [[10, TW], [50, TB], [150, TP], [350, TO], [480, TX]], 'eraMin'),
    _track('old', '上古', '收集 {n} 个公元前 5000 年以前出生的人',
           [[10, TW], [50, TB], [150, TP], [400, TO], [480, TX]], 'old'),
    _track('now', '同时代', '收集 {n} 个 1950 年以后出生的人',
           [[10, TW], [40, TB], [120, TP], [300, TO], [350, TX]], 'now'),
    _track('roles', '百业', '收集 {n} 种职业', [[40, TW], [80, TB], [110, TP], [135, TO], [145, TX]], 'roles'),
    _track('elders', '长寿', '收集 {n} 位活过 80 岁的人', [[5, TW], [20, TB], [60, TP], [150, TO], [180, TX]], 'elders'),
    _track('century', '百岁', '收集 {n} 位活过 100 岁的人', [[1, TP], [3, TO], [5, TX]], 'century'),
    _track('babies', '襁褓', '收集 {n} 个不满 1 岁的人',
           [[30, TW], [150, TB], [500, TP], [1200, TO], [1500, TX]], 'babies'),
    _track('talents', '博学', '收集 {n} 种不同的天赋',
           [[60, TW], [120, TB], [170, TP], [200, TO], [212, TX]], 'talents'),
    _track('gifted', '多才', '拥有 {n} 张带 3 个以上天赋的卡',
           [[10, TW], [60, TB], [250, TP], [700, TO], [900, TX]], 'gifted'),
    _track('genius', '天纵', '拥有 {n} 个 SSR 以上的天赋', [[1, TB], [5, TP], [12, TO], [15, TX]], 'genius'),
    _track('peak', '极致', '拥有 {n} 张单项属性达到 SSR 的卡', [[1, TB], [10, TP], [40, TO], [60, TX]], 'peak'),
    _track('hex', '六边形', '拥有 {n} 张六项属性都不低于 60 的卡', [[1, TB], [10, TP], [40, TO], [70, TX]], 'hex'),
    # 原版 attrTrack('body',0,'强健',…) … attrTrack('luck',5,'幸运',…)：
    #   goal:n=>`拥有 ${n} 张${ATTRIBUTES[i].name}达到 R 的卡`，value:s=>s.attr[i]
    *[_track(track_id, name, f'拥有 {{n}} 张{attr_name}达到 R 的卡', steps, f'attr{index}')
      for index, (track_id, name, attr_name, steps) in enumerate(_ATTR_TRACKS)],
    _track('kinds', '尝鲜', '开过 {n} 种卡包', [[3, TW], [10, TB], [25, TP], [40, TO], [55, TX]], 'kinds'),
    _track('ten', '豪气', '开启 {n} 个 10 张的卡包', [[1, TB], [5, TP], [20, TO], [30, TX]], 'ten'),
    _track('gold', '淘金', '开启 {n} 个黄金包', [[1, TW], [5, TB], [15, TP], [30, TO], [36, TX]], 'gold'),
    _track('blue', '识货', '开启 {n} 个稀有类卡包', [[3, TW], [15, TB], [50, TP], [120, TO], [150, TX]], 'blue'),
    _track('twin', '双喜', '{n} 次在一包里开出 2 张以上 SR',
           [[1, TB], [5, TP], [15, TO], [24, TX]], 'twin'),
    _track('hot', '欧气', '连续 {n} 包都开出 R 以上', [[3, TW], [5, TB], [7, TP], [9, TO], [10, TX]], 'hotMax'),
    _track('dry', '非酋', '连续 {n} 包只开出 N', [[8, TB], [12, TP], [15, TO], [16, TX]], 'dryMax'),
    _track('night', '夜猫子', '在凌晨 0–5 点开启 {n} 包',
           [[1, TB], [20, TP], [60, TO], [90, TX]], 'night'),
    _track('dawn', '早起', '在清晨 5–8 点开启 {n} 包', [[1, TB], [20, TP], [60, TO], [90, TX]], 'dawn'),
    _track('streak', '常来', '连续 {n} 天开包', [[2, TW], [4, TB], [7, TP], [14, TO], [20, TX]], 'streak'),
    _track('market', '常客', '在市场领取 {n} 包',
           [[10, TW], [40, TB], [100, TP], [250, TO], [300, TX]], 'market'),
    _track('refresh', '挑剔', '刷新货架 {n} 次',
           [[5, TW], [20, TB], [60, TP], [150, TO], [180, TX]], 'refresh', retired=True),
    _track('past', '前世', '回忆起 {n} 个前世', [[1, TB], [5, TP], [15, TO], [24, TX]], 'pastLives'),
    _track('namesake', '同名', '找到 {n} 个同名的人', [[1, TB], [5, TP], [15, TO], [24, TX]], 'nameOverrides'),
    _track('fav', '心头好', '收藏 {n} 张卡',
           [[5, TW], [20, TB], [50, TP], [100, TO], [120, TX]], 'favorites'),
    _track('shares', '分享', '分享 {n} 次卡片', [[1, TW], [5, TB], [20, TP], [50, TO], [60, TX]], 'shares'),
    _track('gifts', '礼物', '领取 {n} 份礼物', [[1, TB], [5, TP], [15, TO], [24, TX]], 'gifts'),
    _track('ads', '支持', '{n} 次', [[3, TW], [10, TB], [30, TP], [80, TO], [120, TX]], 'ads', retired=True),
    _track('total', '奖杯', '获得 {n} 个奖杯', [[20, TW], [50, TB], [90, TP], [140, TO], [190, TX]], 'total'),
]

TRACKS_BY_ID = {track['id']: track for track in TROPHY_TRACKS}
TOTAL_TRACK_ID = 'total'


# ---------------------------------------------------------------------------
# 小工具：JS 语义
# ---------------------------------------------------------------------------


def _js_number(value) -> float:
    """JS 的 `Number(value)`；转不成数字时按 NaN。"""
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0.0
        try:
            return float(text)
        except ValueError:
            return float('nan')
    return float('nan')


def _num(value) -> float:
    """JS 的 `value || 0` 再保证是数字（NaN / undefined / null 都当 0）。

    原版是 `const value=track.value(stats)||0`，之后只做数字比较；存档里的计数器
    理论上都是整数，这里只是不让脏存档把整个奖杯界面搞崩。
    """
    number = _js_number(value)
    if number != number or number in (float('inf'), float('-inf')):
        return 0
    return int(number) if float(number).is_integer() else number


def _count(value) -> int:
    """长度类取值（`Object.keys(x??{}).length` / `x.length`）。"""
    if isinstance(value, (list, tuple, dict)):
        return len(value)
    return 0


# ---------------------------------------------------------------------------
# 轨道取值：把 save 的原始字段并进 collection.stats(save)
# ---------------------------------------------------------------------------


def trophy_counters(save: dict) -> dict:
    """原版 `save.trophy.n`（老档是 `legacy` 的四个计数器）。"""
    trophy = (save or {}).get('trophy') or {}
    if not isinstance(trophy, dict):
        return {}
    counters = trophy.get('n')
    if counters is None:
        counters = trophy.get('legacy')
    return counters if isinstance(counters, dict) else {}


def stats_of(save: dict) -> dict:
    """= 原版 `trophyStats()`：`collection.stats(save)` 再并进计数器/等级/收藏数等。

    `collection.stats` 给出的字段（cards/tiers/attr/places/placeMax/eraMin/old/now/…）口径
    已与原版 `trophyStats` 对齐；这里补的是它不管的那几项（原版直接读 `save`）：
        draws  save.draws
        level  save.level.lv（原版用 `levelShown.lv`，即存档里的等级）
        r/sr/ssr/ur  tiers[1..4] 的别名
        rainbow       tiers 里非零的稀有度种数
        attr0..attr5  attr[i] 的别名
        其余          save.trophy.n 的计数器、kinds/favorites/pastLives/nameOverrides 的长度
    """
    save = save or {}
    stats = dict(collection.stats(save))
    tiers = list(stats.get('tiers') or [0, 0, 0, 0, 0])
    attr = list(stats.get('attr') or [0, 0, 0, 0, 0, 0])

    stats['draws'] = save.get('draws')
    level = save.get('level')
    lv = level.get('lv') if isinstance(level, dict) else None
    stats['level'] = lv if isinstance(lv, int) and not isinstance(lv, bool) and lv >= 1 else 1
    for index, key in enumerate(('n', 'r', 'sr', 'ssr', 'ur')):
        stats[key] = tiers[index]                                # 原版 s.tiers[i] 的别名
    stats['rainbow'] = sum(1 for count in tiers if count)
    for index, count in enumerate(attr):
        stats[f'attr{index}'] = count

    counters = trophy_counters(save)
    for key in COUNTER_KEYS:
        stats[key] = counters.get(key)
    trophy = save.get('trophy')
    trophy = trophy if isinstance(trophy, dict) else {}
    stats['kinds'] = _count(trophy.get('kinds'))
    stats['favorites'] = _count(save.get('favorites'))
    stats['pastLives'] = _count(save.get('pastLives'))
    stats['nameOverrides'] = _count(save.get('nameOverrides'))
    return stats


def track_value(track: dict, stats: dict):
    """轨道当前值（原版 `track.value(stats)`）。"""
    return stats.get(track['value_key'])


# ---------------------------------------------------------------------------
# 文案 / 等级
# ---------------------------------------------------------------------------


def goal_text(track: dict, goal) -> str:
    """目标的显示文案（原版 `track.goal(n)`）。"""
    return track['goal_template'].replace('{n}', str(goal))


def step_goal(track: dict, index: int):
    """原版 `stepGoal(track,k)`：第 k 档的目标值。"""
    return track['steps'][index][0]


def step_grade(track: dict, index: int) -> int:
    """原版 `stepGrade(track,k)`：第 k 档的等级色（k<0 时是 -1，即"还没有杯子"）。"""
    return -1 if index < 0 else track['steps'][index][1]


def grade_of(level: int) -> int:
    """档位 → 等级色 0..4（= 原版 `cupIcon` 里的 `Math.min(Math.max(level,0),len-1)`）。"""
    number = _num(level)
    return int(min(max(number, 0), len(TROPHY_GRADES) - 1))


def grade_colors(level: int) -> list:
    """某档杯子的 [填充色, 描边色]（原版 `TROPHY_GRADES[g]`，彩虹是渐变占位白色）。"""
    return list(TROPHY_GRADES[grade_of(level)])


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------


def _state(track: dict, value) -> dict | None:
    """= 原版 `trophyStates()` 里的 `state(track)`；退休轨道没达成时返回 None。"""
    value = _num(value)
    steps = track['steps']
    reached = sum(1 for goal, _grade in steps if value >= goal)
    if track['retired']:
        if not reached:
            return None
        steps = steps[:reached]          # 原版 `steps:track.steps.slice(0,reached)`
    done = reached >= len(steps)
    level = min(reached, len(steps) - 1)
    target = steps[level][0]
    ratio = 1 if done else min(1, value / target)
    return {
        'id': track['id'],
        'name': track['name'],
        'retired': track['retired'],
        'value': value,
        'reached': reached,
        'done': done,
        'level': level,
        'target': target,
        'ratio': ratio,
        'goal': goal_text(track, target),
        'steps': [[goal, grade] for goal, grade in steps],
    }


def track_states(save: dict) -> list[dict]:
    """= 原版 `trophyStates()`：非 total 的轨道按原版顺序，`total` 轨道最后追加。

    返回的每一项：
        id/name/retired  轨道标识
        value            当前值（已按 `||0` 规整成数字）
        reached          已达档数
        done             是否满级
        level            当前档位下标（0 起；满级时是最后一档）
        target           下一档目标（满级时是最后一档的目标）
        ratio            完成度 0..1（满级为 1）
        goal             目标的显示文案
        steps            该轨道当前的档位表（退休轨道被裁到 reached 档）

    退休轨道未达成时整条不出现（原版返回 null 后被 filter 掉），因此不计入 `total`。
    """
    stats = stats_of(save)
    states = []
    for track in TROPHY_TRACKS:
        if track['id'] == TOTAL_TRACK_ID:
            continue
        state = _state(track, track_value(track, stats))
        if state is not None:
            states.append(state)
    # 原版 `total` 轨道的值是"其他轨道已达档数之和"
    stats['total'] = sum(state['reached'] for state in states)
    states.append(_state(TRACKS_BY_ID[TOTAL_TRACK_ID], stats['total']))
    return states


def ensure_trophy(save: dict) -> dict:
    """= 原版 12437 行：把 `save.trophy` 补成 `{seen,n,kinds,day}`（就地修改并返回它）。"""
    old = save.get('trophy')
    if not isinstance(old, dict):
        old = {}

    def pick(key, default):
        value = old.get(key)
        return default if value is None else value

    counters = pick('n', None)
    if counters is None:
        counters = pick('legacy', {})
    save['trophy'] = {
        'seen': pick('seen', {}),
        'n': counters,
        'kinds': pick('kinds', []),
        'day': pick('day', ''),
    }
    return save['trophy']


def check(save: dict) -> dict:
    """= 原版 `checkTrophies()`：把新达成的档数写进 `save.trophy.seen`。

    返回值：
        new    本次新达成的奖杯，每档一条，按轨道顺序、档位从低到高：
               {'track','level','grade','name','goal'}
               （level 是该档在 steps 里的下标，grade 是该档的等级色，goal 是文案）
        save   写入 seen 之后的新存档（深拷贝，不改传入的 save）
        total  已获得的奖杯总数（= `summary(save)['done']`）
    """
    out = copy.deepcopy(save if isinstance(save, dict) else {})
    trophy = ensure_trophy(out)
    seen = trophy['seen']
    if not isinstance(seen, dict):
        seen = trophy['seen'] = {}
    states = track_states(out)
    new = []
    for state in states:
        track = TRACKS_BY_ID[state['id']]
        before = int(_num(seen.get(state['id'])))
        if state['reached'] <= before:
            continue
        seen[state['id']] = state['reached']
        for index in range(before, state['reached']):
            goal, grade = state['steps'][index]
            new.append({
                'track': state['id'],
                'level': index,
                'grade': grade,
                'name': state['name'],
                'goal': goal_text(track, goal),
            })
    return {'new': new, 'save': out, 'total': sum(state['reached'] for state in states)}


def summary(save: dict) -> dict:
    """奖杯总进度（对应原版奖杯界面的 "已得 / 全部" 与徽章计数）。

        done      已获得的奖杯数（各轨道已达档数之和，含 total 轨道）
        total     全部奖杯数（各轨道档数之和，含 total 轨道；退休轨道未达成时不计）
        by_grade  按等级色 0..4 统计的已获得奖杯数
    """
    states = track_states(save)
    by_grade = [0] * len(TROPHY_GRADES)
    for state in states:
        for _goal, grade in state['steps'][:state['reached']]:
            by_grade[grade] += 1
    return {
        'done': sum(state['reached'] for state in states),
        'total': sum(len(state['steps']) for state in states),
        'by_grade': by_grade,
    }


# ---------------------------------------------------------------------------
# 兼容层：接入层（game/api.py）按 `trophies(save)` / `state(save)` 取数据，
# 这里把它们映射到上面的 `track_states` / `check`，返回结构按 api 的约定：
#   {'items':[{'track','name','level','value','target','done','grade','goal'}],
#    'done','total','by_grade'}
# ---------------------------------------------------------------------------


def trophies(save: dict) -> dict:
    """奖杯面板数据（每条轨道一行，含已达档位/当前值/下一目标）。"""
    states = track_states(save)
    items = []
    for state in states:
        level = int(state.get('level') or 0)
        items.append({
            'id': state.get('id'),
            'track': state.get('id'),
            'name': state.get('name'),
            'level': level,
            'reached': int(state.get('reached') or 0),
            'value': state.get('value'),
            'target': state.get('target'),
            'done': bool(state.get('done')),
            'ratio': state.get('ratio'),
            'grade': grade_of(level) if state.get('reached') else -1,
            'retired': bool(state.get('retired')),
            'goal': goal_text({'id': state.get('id'), 'name': state.get('name'),
                               'goal_template': state.get('goal_template', '')},
                              state.get('target')),
        })
    info = summary(save)
    return {'items': items, 'done': info.get('done', 0), 'total': info.get('total', 0),
            'by_grade': info.get('by_grade', [])}


def state(save: dict) -> dict:
    """`trophies` 的别名（api 会依次尝试 trophies/state/list_trophies）。"""
    return trophies(save)


def list_trophies(save: dict) -> list[dict]:
    return trophies(save)['items']
