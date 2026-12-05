"""奖杯系统（`game/trophy.py`）的测试。

两块内容：

1. **静态数据**：47 条轨道的 `id / name / 文案模板 / steps / retired` 逐字照抄原版
   `TROPHY_TRACKS`（`analysis/game_original.js` 12442~12480 行），这里再抄一遍做断言，
   防止以后改数据时悄悄漂移。
2. **行为**：用固定存档（真实卡键）与注入统计值两种方式，对每条轨道测
   "未达成 / 刚好达成 / 超额" 的边界，以及 `check` 的增量写回与 `summary` 的统计。

原版真值来自 `dev/tools/trophy_ref.mjs`（Node 加载原版引擎导出 `TROPHY_TRACKS` /
`trophyStats` / `trophyStates`）；下面 `FROZEN_*` 里的期望值都是它给出的。
"""

from __future__ import annotations

import os
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ELAINABOT = os.path.dirname(_HERE)
if _ELAINABOT not in sys.path:
    sys.path.insert(0, _ELAINABOT)

from plugins.bcards100.game import trophy  # noqa: E402

# 原版 `TROPHY_TRACKS` 的逐字照抄：(id, name, retired, steps, 文案模板)
# `steps` 是 [[目标, 等级], …]，等级 0 白 1 蓝 2 紫 3 橙 4 彩虹。
ORIGINAL_TRACKS = [
    ('open', '开包', False, [[50, 0], [300, 1], [1000, 2], [2500, 3], [3600, 4]], '开启 {n} 包'),
    ('cards', '收藏', False, [[50, 0], [300, 1], [1000, 2], [2500, 3], [3600, 4]], '拥有 {n} 张卡'),
    ('level', '等级', False, [[10, 0], [30, 1], [80, 2], [110, 3], [160, 4]], '升到 {n} 级'),
    ('r', 'R', False, [[10, 0], [100, 1], [300, 2], [800, 3], [1200, 4]], '拥有 {n} 张 R'),
    ('sr', 'SR', False, [[1, 0], [20, 1], [80, 2], [250, 3], [350, 4]], '拥有 {n} 张 SR'),
    ('ssr', 'SSR', False, [[1, 1], [5, 2], [15, 3], [25, 4]], '拥有 {n} 张 SSR'),
    ('ur', 'UR', False, [[1, 2], [3, 3], [6, 4]], '拥有 {n} 张 UR'),
    ('rainbow', '全家福', False, [[5, 2]], '集齐 {n} 种稀有度'),
    ('places', '环游', False, [[20, 0], [40, 1], [55, 2], [63, 3], [66, 4]], '收集 {n} 个地区的人'),
    ('home', '同乡会', False, [[30, 0], [100, 1], [250, 2], [450, 3], [500, 4]], '同一个地区收集 {n} 人'),
    ('eras', '穿越', False, [[10, 0], [50, 1], [150, 2], [350, 3], [480, 4]], '五个时代各收集 {n} 人'),
    ('old', '上古', False, [[10, 0], [50, 1], [150, 2], [400, 3], [480, 4]],
     '收集 {n} 个公元前 5000 年以前出生的人'),
    ('now', '同时代', False, [[10, 0], [40, 1], [120, 2], [300, 3], [350, 4]],
     '收集 {n} 个 1950 年以后出生的人'),
    ('roles', '百业', False, [[40, 0], [80, 1], [110, 2], [135, 3], [145, 4]], '收集 {n} 种职业'),
    ('elders', '长寿', False, [[5, 0], [20, 1], [60, 2], [150, 3], [180, 4]], '收集 {n} 位活过 80 岁的人'),
    ('century', '百岁', False, [[1, 2], [3, 3], [5, 4]], '收集 {n} 位活过 100 岁的人'),
    ('babies', '襁褓', False, [[30, 0], [150, 1], [500, 2], [1200, 3], [1500, 4]], '收集 {n} 个不满 1 岁的人'),
    ('talents', '博学', False, [[60, 0], [120, 1], [170, 2], [200, 3], [212, 4]], '收集 {n} 种不同的天赋'),
    ('gifted', '多才', False, [[10, 0], [60, 1], [250, 2], [700, 3], [900, 4]],
     '拥有 {n} 张带 3 个以上天赋的卡'),
    ('genius', '天纵', False, [[1, 1], [5, 2], [12, 3], [15, 4]], '拥有 {n} 个 SSR 以上的天赋'),
    ('peak', '极致', False, [[1, 1], [10, 2], [40, 3], [60, 4]], '拥有 {n} 张单项属性达到 SSR 的卡'),
    ('hex', '六边形', False, [[1, 1], [10, 2], [40, 3], [70, 4]], '拥有 {n} 张六项属性都不低于 60 的卡'),
    ('body', '强健', False, [[20, 0], [100, 1], [300, 2], [800, 3], [1200, 4]], '拥有 {n} 张体质达到 R 的卡'),
    ('mind', '聪慧', False, [[20, 0], [100, 1], [300, 2], [800, 3], [1200, 4]], '拥有 {n} 张智力达到 R 的卡'),
    ('joy', '喜乐', False, [[20, 0], [100, 1], [250, 2], [700, 3], [960, 4]], '拥有 {n} 张幸福达到 R 的卡'),
    ('fame', '闻名', False, [[1, 1], [3, 2], [8, 3], [12, 4]], '拥有 {n} 张名气达到 R 的卡'),
    ('looks', '俊美', False, [[10, 0], [60, 1], [200, 2], [500, 3], [720, 4]], '拥有 {n} 张相貌达到 R 的卡'),
    ('luck', '幸运', False, [[5, 0], [20, 1], [60, 2], [150, 3], [210, 4]], '拥有 {n} 张运气达到 R 的卡'),
    ('kinds', '尝鲜', False, [[3, 0], [10, 1], [25, 2], [40, 3], [55, 4]], '开过 {n} 种卡包'),
    ('ten', '豪气', False, [[1, 1], [5, 2], [20, 3], [30, 4]], '开启 {n} 个 10 张的卡包'),
    ('gold', '淘金', False, [[1, 0], [5, 1], [15, 2], [30, 3], [36, 4]], '开启 {n} 个黄金包'),
    ('blue', '识货', False, [[3, 0], [15, 1], [50, 2], [120, 3], [150, 4]], '开启 {n} 个稀有类卡包'),
    ('twin', '双喜', False, [[1, 1], [5, 2], [15, 3], [24, 4]], '{n} 次在一包里开出 2 张以上 SR'),
    ('hot', '欧气', False, [[3, 0], [5, 1], [7, 2], [9, 3], [10, 4]], '连续 {n} 包都开出 R 以上'),
    ('dry', '非酋', False, [[8, 1], [12, 2], [15, 3], [16, 4]], '连续 {n} 包只开出 N'),
    ('night', '夜猫子', False, [[1, 1], [20, 2], [60, 3], [90, 4]], '在凌晨 0–5 点开启 {n} 包'),
    ('dawn', '早起', False, [[1, 1], [20, 2], [60, 3], [90, 4]], '在清晨 5–8 点开启 {n} 包'),
    ('streak', '常来', False, [[2, 0], [4, 1], [7, 2], [14, 3], [20, 4]], '连续 {n} 天开包'),
    ('market', '常客', False, [[10, 0], [40, 1], [100, 2], [250, 3], [300, 4]], '在市场领取 {n} 包'),
    ('refresh', '挑剔', True, [[5, 0], [20, 1], [60, 2], [150, 3], [180, 4]], '刷新货架 {n} 次'),
    ('past', '前世', False, [[1, 1], [5, 2], [15, 3], [24, 4]], '回忆起 {n} 个前世'),
    ('namesake', '同名', False, [[1, 1], [5, 2], [15, 3], [24, 4]], '找到 {n} 个同名的人'),
    ('fav', '心头好', False, [[5, 0], [20, 1], [50, 2], [100, 3], [120, 4]], '收藏 {n} 张卡'),
    ('shares', '分享', False, [[1, 0], [5, 1], [20, 2], [50, 3], [60, 4]], '分享 {n} 次卡片'),
    ('gifts', '礼物', False, [[1, 1], [5, 2], [15, 3], [24, 4]], '领取 {n} 份礼物'),
    ('ads', '支持', True, [[3, 0], [10, 1], [30, 2], [80, 3], [120, 4]], '{n} 次'),
    ('total', '奖杯', False, [[20, 0], [50, 1], [90, 2], [140, 3], [190, 4]], '获得 {n} 个奖杯'),
]

# ---- 固定卡键（真实人物卡；每个 id 只取一张，tier 已核对） ----
R10 = ['218:3', '229:120', '356:700', '675:3', '27044239067:3', '46820512430:3',
       '46820864568:3', '46989201347:3', '47035861088:3', '47066647751:3']
SR2 = ['25410376996:3', '28558742539:3']
SSR1 = ['1:3']
UR1 = ['33445787571:3']
# 46 张混合：12 N + 10 R + 14 SR + 6 SSR + 4 UR
MIXED48 = [
    '2:3', '3:3', '4:3', '5:3', '6:3', '7:3', '8:3', '9:3', '10:3', '11:3', '12:3', '13:3',
    *R10, '35555130741:3', '35555151760:3', '37675860821:3', '39454805172:3', '39505255309:3',
    '39958604442:3', '40093708855:3', '40193866338:3', '40211527250:3', '41161334407:3',
    '42424934830:3', '44172399477:3', '44669957117:3', '45226754259:3',
    '17252811549:3', '19267052780:3', '22766129001:3', '26418763749:3', '26449395656:3',
    '27440815283:3', '36295435412:3',
    '36732476290:3', '37041506715:3', '37150067331:3',
]
# 12 张全是 N（用于"只有 N 卡"的档）
N12 = ['2:3', '3:3', '4:3', '5:3', '6:3', '7:3', '8:3', '9:3', '10:3', '11:3', '12:3', '13:3']

# `MIXED48` 的收藏统计（原版 `trophyStats()` 对同一批卡键的输出）
FROZEN_MIXED = {
    'cards': 46, 'tiers': [12, 10, 14, 6, 4], 'attr': [15, 5, 1, 30, 0, 1], 'famous': 30,
    'old': 16, 'now': 0, 'elders': 5, 'century': 1, 'babies': 44, 'gifted': 36, 'genius': 126,
    'peak': 30, 'hex': 1, 'places': 12, 'placeMax': 16, 'eraMin': 0,
    'eras': [23, 23, 0, 0, 0], 'roles': 3, 'talents': 64,
}

# 47 条轨道的档数总和（原版 `renderTrophies` 里 "已得 / 全部" 的分母基数）
ALL_STEPS = sum(len(row[3]) for row in ORIGINAL_TRACKS)


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------


def _save(**fields):
    """造一份存档（只给关心的字段，其余按新档留空）。"""
    base = {'keys': [], 'draws': 0, 'level': {'lv': 1, 'charge': 0}, 'favorites': [],
            'pastLives': {}, 'nameOverrides': {}, 'trophy': None}
    base.update(fields)
    return base


def _trophy(n=None, seen=None, kinds=None, legacy=None):
    """造 `save['trophy']`；给 `legacy` 时是老档（只有四个计数器，没有 `n`）。"""
    if legacy is not None:
        return {'seen': {}, 'legacy': dict(legacy), 'kinds': [], 'day': ''}
    return {'seen': dict(seen or {}), 'n': dict(n or {}), 'kinds': list(kinds or []), 'day': ''}


def _state(save, track_id):
    """取某条轨道在 `track_states` 里的那一条（不在列表里就是 None）。"""
    for state in trophy.track_states(save):
        if state['id'] == track_id:
            return state
    return None


def _blank_stats(**overrides):
    """一份全 0 的统计（覆盖所有 `value_key`），用来精确控制轨道取值。"""
    stats = {
        'draws': 0, 'cards': 0, 'level': 0, 'r': 0, 'sr': 0, 'ssr': 0, 'ur': 0, 'rainbow': 0,
        'places': 0, 'placeMax': 0, 'eraMin': 0, 'old': 0, 'now': 0, 'roles': 0, 'elders': 0,
        'century': 0, 'babies': 0, 'talents': 0, 'gifted': 0, 'genius': 0, 'peak': 0, 'hex': 0,
        'kinds': 0, 'ten': 0, 'gold': 0, 'blue': 0, 'twin': 0, 'hotMax': 0, 'dryMax': 0,
        'night': 0, 'dawn': 0, 'streak': 0, 'market': 0, 'refresh': 0, 'pastLives': 0,
        'nameOverrides': 0, 'favorites': 0, 'shares': 0, 'gifts': 0, 'ads': 0, 'total': 0,
    }
    for index in range(6):
        stats[f'attr{index}'] = 0
    stats.update(overrides)
    return stats


# ---------------------------------------------------------------------------
# 1. 静态数据：47 条轨道必须与原版逐项相同
# ---------------------------------------------------------------------------


def test_track_count_is_47():
    assert len(trophy.TROPHY_TRACKS) == 47
    assert len(ORIGINAL_TRACKS) == 47


def test_track_ids_and_order():
    assert [t['id'] for t in trophy.TROPHY_TRACKS] == [row[0] for row in ORIGINAL_TRACKS]


def test_track_ids_are_unique():
    ids = [t['id'] for t in trophy.TROPHY_TRACKS]
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize('row', ORIGINAL_TRACKS, ids=[row[0] for row in ORIGINAL_TRACKS])
def test_track_matches_original(row):
    """逐条比对 id / name / retired / steps（数值表逐项相等）/ 文案模板。"""
    track_id, name, retired, steps, template = row
    track = trophy.TRACKS_BY_ID[track_id]
    assert track['name'] == name
    assert track['retired'] is retired
    assert [[goal, grade] for goal, grade in track['steps']] == steps
    assert track['goal_template'] == template


def test_steps_are_sorted_and_graded():
    """档位目标递增，等级色在 0..4，且档位表非空。"""
    for track in trophy.TROPHY_TRACKS:
        goals = [goal for goal, _grade in track['steps']]
        assert goals == sorted(goals) and len(set(goals)) == len(goals)
        assert all(0 <= grade < len(trophy.TROPHY_GRADES) for _goal, grade in track['steps'])


def test_retired_tracks_are_refresh_and_ads():
    retired = {t['id'] for t in trophy.TROPHY_TRACKS if t['retired']}
    assert retired == {'refresh', 'ads'}


def test_value_keys_cover_stats():
    """每个 `value_key` 都能在 stats_of() 里取到值（不能有拼错导致恒为 0）。"""
    stats = trophy.stats_of(_save(keys=MIXED48))
    for track in trophy.TROPHY_TRACKS:
        assert track['value_key'] in stats, track['id']
        assert trophy.track_value(track, stats) is not None, track['id']


def test_goal_text_renders_all_templates():
    assert trophy.goal_text(trophy.TRACKS_BY_ID['open'], 300) == '开启 300 包'
    assert trophy.goal_text(trophy.TRACKS_BY_ID['r'], 10) == '拥有 10 张 R'
    assert trophy.goal_text(trophy.TRACKS_BY_ID['night'], 1) == '在凌晨 0–5 点开启 1 包'
    assert trophy.goal_text(trophy.TRACKS_BY_ID['body'], 20) == '拥有 20 张体质达到 R 的卡'
    assert trophy.goal_text(trophy.TRACKS_BY_ID['total'], 190) == '获得 190 个奖杯'
    for track in trophy.TROPHY_TRACKS:
        assert track['goal_template'].count('{n}') == 1
        assert '{' not in trophy.goal_text(track, 7)


def test_grade_of_clamps():
    assert [trophy.grade_of(level) for level in range(5)] == [0, 1, 2, 3, 4]
    assert trophy.grade_of(-3) == 0
    assert trophy.grade_of(9) == 4


def test_grade_colors():
    assert trophy.grade_colors(0) == ['#f6f8fb', '#8d98ac']
    assert trophy.grade_colors(4) == ['#ffffff', '#7a3fe0']
    assert trophy.grade_colors(99) == ['#ffffff', '#7a3fe0']


def test_step_goal_and_step_grade():
    track = trophy.TRACKS_BY_ID['ssr']
    assert [trophy.step_goal(track, k) for k in range(4)] == [1, 5, 15, 25]
    assert [trophy.step_grade(track, k) for k in range(4)] == [1, 2, 3, 4]
    assert trophy.step_grade(track, -1) == -1


def test_trophy_eras_and_grades_constants():
    assert trophy.TROPHY_ERAS == [-1000, 500, 1500, 1900]
    assert trophy.TROPHY_GRADES[0] == ['#f6f8fb', '#8d98ac']
    assert len(trophy.TROPHY_GRADES) == 5


# ---------------------------------------------------------------------------
# 2. 空档 / 新玩家
# ---------------------------------------------------------------------------


def test_empty_save_has_no_trophies():
    states = trophy.track_states(_save())
    assert len(states) == 45                       # 47 条去掉 2 条未达成的退休轨道
    assert all(state['reached'] == 0 for state in states)
    assert all(state['done'] is False for state in states)


def test_empty_save_level_defaults_to_one():
    """缺 `level` 的存档按新档 1 级算（与 `save.normalize` 一致）。"""
    assert _state(_save(), 'level')['value'] == 1
    assert _state(_save(level={'lv': 42, 'charge': 0}), 'level')['value'] == 42


def test_retired_tracks_hidden_when_not_reached():
    ids = [state['id'] for state in trophy.track_states(_save())]
    assert 'refresh' not in ids and 'ads' not in ids


def test_states_end_with_total_track():
    states = trophy.track_states(_save(keys=MIXED48))
    assert states[-1]['id'] == 'total'
    visible = [t['id'] for t in trophy.TROPHY_TRACKS if t['id'] != 'total' and not t['retired']]
    assert [state['id'] for state in states[:-1]] == visible


def test_track_states_do_not_mutate_tracks():
    """退休轨道的裁剪不能改到模块里的原始档位表。"""
    trophy.track_states(_save(trophy=_trophy(n={'refresh': 20})))
    assert trophy.TRACKS_BY_ID['refresh']['steps'] == [[5, 0], [20, 1], [60, 2], [150, 3], [180, 4]]


# ---------------------------------------------------------------------------
# 3. 计数器类轨道（`save.trophy.n`）
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('track_id, counter, value, reached, level, target', [
    ('ten', 'ten', 4, 1, 1, 5),          # 未达成下一档
    ('ten', 'ten', 5, 2, 2, 20),         # 刚好踩到第 2 档
    ('gold', 'gold', 5, 2, 2, 15),
    ('gold', 'gold', 36, 5, 4, 36),      # 满级
    ('blue', 'blue', 14, 1, 1, 15),
    ('twin', 'twin', 1, 1, 1, 5),
    ('hot', 'hotMax', 10, 5, 4, 10),
    ('dry', 'dryMax', 7, 0, 0, 8),       # 一档都没到
    ('night', 'night', 20, 2, 2, 60),
    ('dawn', 'dawn', 90, 4, 3, 90),
    ('streak', 'streak', 2, 1, 1, 4),
    ('market', 'market', 300, 5, 4, 300),
    ('shares', 'shares', 20, 3, 3, 50),
    ('gifts', 'gifts', 24, 4, 3, 24),
])
def test_counter_tracks(track_id, counter, value, reached, level, target):
    save = _save(trophy=_trophy(n={counter: value}))
    state = _state(save, track_id)
    assert state['value'] == value
    assert state['reached'] == reached
    assert state['level'] == level
    assert state['target'] == target
    assert state['done'] is (reached == len(trophy.TRACKS_BY_ID[track_id]['steps']))


def test_counter_missing_is_zero():
    assert _state(_save(trophy=_trophy()), 'ten')['value'] == 0
    assert _state(_save(trophy=None), 'ten')['value'] == 0


def test_legacy_counters_are_used():
    """老档没有 `n`，只有 legacy 的四个计数器（原版 `old.n ?? old.legacy`）。"""
    save = _save(trophy=_trophy(legacy={'market': 120, 'gifts': 6, 'ads': 40, 'streak': 8}))
    assert _state(save, 'market')['value'] == 120
    assert _state(save, 'gifts')['value'] == 6
    assert _state(save, 'ads')['value'] == 40
    assert _state(save, 'streak')['value'] == 8


def test_draws_and_level_tracks():
    save = _save(draws=3600, level={'lv': 160, 'charge': 0})
    assert _state(save, 'open')['reached'] == 5 and _state(save, 'open')['done'] is True
    assert _state(save, 'level')['reached'] == 5 and _state(save, 'level')['done'] is True
    assert _state(_save(draws=49), 'open')['reached'] == 0
    assert _state(_save(draws=50), 'open')['reached'] == 1


def test_kinds_favorites_past_namesake():
    save = _save(keys=MIXED48, favorites=MIXED48[:20],
                 pastLives={k: '前世' for k in MIXED48[:5]},
                 nameOverrides={k: '同名' for k in MIXED48[:15]},
                 trophy=_trophy(kinds=['base', 'gold', 'rare', 'past']))
    assert _state(save, 'kinds')['value'] == 4 and _state(save, 'kinds')['reached'] == 1
    assert _state(save, 'fav')['value'] == 20 and _state(save, 'fav')['reached'] == 2
    assert _state(save, 'past')['value'] == 5 and _state(save, 'past')['reached'] == 2
    assert _state(save, 'namesake')['value'] == 15 and _state(save, 'namesake')['reached'] == 3


# ---------------------------------------------------------------------------
# 4. 稀有度 / 图鉴类轨道（真实卡键，期望值与原版 trophyStats 一致）
# ---------------------------------------------------------------------------


def test_tier_tracks_exact():
    save = _save(keys=R10 + SR2 + SSR1 + UR1)
    assert _state(save, 'r')['value'] == 10 and _state(save, 'r')['reached'] == 1
    assert _state(save, 'sr')['value'] == 2 and _state(save, 'sr')['reached'] == 1
    assert _state(save, 'ssr')['value'] == 1 and _state(save, 'ssr')['reached'] == 1
    assert _state(save, 'ur')['value'] == 1 and _state(save, 'ur')['reached'] == 1
    assert _state(save, 'cards')['value'] == 14 and _state(save, 'cards')['reached'] == 0


def test_tier_track_sr_boundary():
    """1 张 SR 就达到第一档；再多 1 张不会跳档，下一档是 20。"""
    assert _state(_save(keys=SR2[:1]), 'sr')['reached'] == 1
    assert _state(_save(keys=SR2), 'sr')['reached'] == 1
    assert _state(_save(keys=SR2), 'sr')['target'] == 20


def test_rainbow_needs_all_five_tiers():
    assert _state(_save(keys=R10 + SR2 + SSR1), 'rainbow')['value'] == 3
    assert _state(_save(keys=R10 + SR2 + SSR1), 'rainbow')['reached'] == 0
    state = _state(_save(keys=MIXED48), 'rainbow')
    assert state['value'] == 5 and state['reached'] == 1
    assert state['done'] is True and state['level'] == 0 and state['target'] == 5


def test_all_n_cards():
    save = _save(keys=N12)
    assert _state(save, 'r')['value'] == 0
    assert _state(save, 'cards')['value'] == 12
    assert _state(save, 'babies')['value'] == 12 and _state(save, 'babies')['reached'] == 0
    assert _state(save, 'old')['value'] == 12 and _state(save, 'old')['reached'] == 1


@pytest.mark.parametrize('track_id, value, reached', [
    ('cards', 46, 0),
    ('places', 12, 0),
    ('home', 16, 0),
    ('eras', 0, 0),
    ('old', 16, 1),
    ('now', 0, 0),
    ('roles', 3, 0),
    ('elders', 5, 1),
    ('century', 1, 1),
    ('babies', 44, 1),
    ('talents', 64, 1),
    ('gifted', 36, 1),
    ('genius', 126, 4),
    ('peak', 30, 2),
    ('hex', 1, 1),
    ('body', 15, 0),
    ('mind', 5, 0),
    ('joy', 1, 0),
    ('fame', 30, 4),
    ('looks', 0, 0),
    ('luck', 1, 0),
])
def test_mixed_save_track_values(track_id, value, reached):
    """`MIXED48` 的 21 条图鉴类轨道取值（= 原版 trophyStats 的输出）。"""
    state = _state(_save(keys=MIXED48), track_id)
    assert state['value'] == value
    assert state['reached'] == reached


def test_stats_of_matches_frozen_stats():
    """`stats_of` 必须给出与原版 `trophyStats()` 相同的统计口径。"""
    stats = trophy.stats_of(_save(keys=MIXED48))
    for key, value in FROZEN_MIXED.items():
        assert stats[key] == value, key
    assert stats['r'] == stats['tiers'][1]
    assert stats['sr'] == stats['tiers'][2]
    assert stats['ssr'] == stats['tiers'][3]
    assert stats['ur'] == stats['tiers'][4]
    assert stats['rainbow'] == 5
    assert [stats[f'attr{index}'] for index in range(6)] == FROZEN_MIXED['attr']


# ---------------------------------------------------------------------------
# 5. 退休轨道（只在达成时出现，且一律显示为已完成）
# ---------------------------------------------------------------------------


def test_retired_track_appears_when_reached():
    state = _state(_save(trophy=_trophy(n={'refresh': 5})), 'refresh')
    assert state is not None
    assert state['value'] == 5 and state['reached'] == 1
    assert state['done'] is True and state['level'] == 0 and state['target'] == 5
    assert state['steps'] == [[5, 0]]              # 档位表被裁到已达成的档数
    assert state['ratio'] == 1


def test_retired_track_partial_steps():
    state = _state(_save(trophy=_trophy(n={'refresh': 20})), 'refresh')
    assert state['reached'] == 2 and state['done'] is True
    assert state['level'] == 1 and state['target'] == 20
    assert state['steps'] == [[5, 0], [20, 1]]


def test_retired_track_total_grade():
    state = _state(_save(trophy=_trophy(n={'ads': 120})), 'ads')
    assert state['reached'] == 5 and state['level'] == 4
    assert state['target'] == 120 and state['goal'] == '120 次'


def test_retired_not_counted_in_summary_when_hidden():
    hidden = trophy.summary(_save())
    shown = trophy.summary(_save(trophy=_trophy(n={'refresh': 5})))
    assert shown['total'] == hidden['total'] + 1
    assert shown['done'] == hidden['done'] + 1
    assert shown['by_grade'][0] == hidden['by_grade'][0] + 1


# ---------------------------------------------------------------------------
# 6. total 轨道：值 = 其他轨道已达档数之和
# ---------------------------------------------------------------------------


def test_total_track_depends_on_other_tracks():
    """draws=3600(5) + lv=160(5) + ten=30(4) + gold=36(5) = 19 → 差一档。"""
    save = _save(draws=3600, level={'lv': 160, 'charge': 0},
                 trophy=_trophy(n={'ten': 30, 'gold': 36}))
    state = _state(save, 'total')
    assert state['value'] == 19
    assert state['reached'] == 0
    assert state['target'] == 20
    assert state['ratio'] == pytest.approx(0.95)


def test_total_track_reached_at_twenty():
    """再多 1 个礼物（reached 1）就到 20 → 第 1 档。"""
    save = _save(draws=3600, level={'lv': 160, 'charge': 0},
                 trophy=_trophy(n={'ten': 30, 'gold': 36, 'gifts': 1}))
    state = _state(save, 'total')
    assert state['value'] == 20
    assert state['reached'] == 1
    assert state['target'] == 50


def test_total_track_counts_only_visible_states():
    """退休轨道未达成时不计入 total（原版 `rest.filter(Boolean)`）。"""
    assert _state(_save(trophy=_trophy(n={'refresh': 0, 'ads': 0})), 'total')['value'] == 0
    assert _state(_save(trophy=_trophy(n={'refresh': 5, 'ads': 3})), 'total')['value'] == 2


def test_total_track_in_mixed_save():
    """`total` 的值等于其余可见轨道已达档数之和。"""
    save = _save(keys=MIXED48)
    states = trophy.track_states(save)
    total = states[-1]
    assert total['value'] == sum(state['reached'] for state in states[:-1])
    assert total['value'] == 24                     # 见 FROZEN: r1 sr1 ssr2 ur2 rainbow1 old1 …
    assert total['reached'] == 1 and total['target'] == 50


# ---------------------------------------------------------------------------
# 7. 每条轨道的边界（注入统计值，逐条覆盖 46 条非 total 轨道）
# ---------------------------------------------------------------------------


BOUNDARY_TRACKS = [row for row in ORIGINAL_TRACKS if row[0] != 'total']
BOUNDARY_IDS = [row[0] for row in BOUNDARY_TRACKS]


def _patched(monkeypatch, track, value):
    """把某条轨道的取值固定成 `value`（其余统计全 0）。"""
    monkeypatch.setattr(trophy, 'stats_of',
                        lambda _save: _blank_stats(**{track['value_key']: value}))


@pytest.mark.parametrize('row', BOUNDARY_TRACKS, ids=BOUNDARY_IDS)
def test_boundary_one_below_first_step(row, monkeypatch):
    """差一点到第一档：reached=0、target=第一档、done=False、ratio=value/target。"""
    track_id, _name, retired, steps, template = row
    _patched(monkeypatch, trophy.TRACKS_BY_ID[track_id], steps[0][0] - 1)
    state = _state(_save(), track_id)
    if retired:
        assert state is None                     # 退休轨道未达成时整条不出现
        return
    assert state['value'] == steps[0][0] - 1
    assert state['reached'] == 0
    assert state['level'] == 0
    assert state['done'] is False
    assert state['target'] == steps[0][0]
    assert state['goal'] == template.replace('{n}', str(steps[0][0]))
    assert state['ratio'] == pytest.approx((steps[0][0] - 1) / steps[0][0])


@pytest.mark.parametrize('row', BOUNDARY_TRACKS, ids=BOUNDARY_IDS)
def test_boundary_exactly_first_step(row, monkeypatch):
    """刚好达到第一档：reached=1；只有一档或退休轨道直接算满级。"""
    track_id, _name, retired, steps, _template = row
    _patched(monkeypatch, trophy.TRACKS_BY_ID[track_id], steps[0][0])
    state = _state(_save(), track_id)
    assert state is not None
    assert state['value'] == steps[0][0]
    assert state['reached'] == 1
    if retired or len(steps) == 1:
        assert state['done'] is True
        assert state['level'] == 0
        assert state['target'] == steps[0][0]
        assert state['ratio'] == 1
        assert len(state['steps']) == 1
    else:
        assert state['done'] is False
        assert state['level'] == 1
        assert state['target'] == steps[1][0]


@pytest.mark.parametrize('row', BOUNDARY_TRACKS, ids=BOUNDARY_IDS)
def test_boundary_one_below_last_step(row, monkeypatch):
    """差一点满级：非退休轨道还差最后一档；退休轨道已按已达档数满级。"""
    track_id, _name, retired, steps, _template = row
    if len(steps) < 2:
        pytest.skip('只有一档的轨道没有"差一点满级"')
    _patched(monkeypatch, trophy.TRACKS_BY_ID[track_id], steps[-1][0] - 1)
    state = _state(_save(), track_id)
    assert state['value'] == steps[-1][0] - 1
    assert state['reached'] == len(steps) - 1
    if retired:
        assert state['done'] is True
        assert state['level'] == len(steps) - 2
        assert state['target'] == steps[-2][0]
        assert state['ratio'] == 1
        assert len(state['steps']) == len(steps) - 1
    else:
        assert state['done'] is False
        assert state['level'] == len(steps) - 1
        assert state['target'] == steps[-1][0]
        assert 0 < state['ratio'] < 1


@pytest.mark.parametrize('row', BOUNDARY_TRACKS, ids=BOUNDARY_IDS)
def test_boundary_way_over_last_step(row, monkeypatch):
    """远超最后一档：满级、level=末档、target=末档目标、ratio=1。"""
    track_id, _name, _retired, steps, _template = row
    value = steps[-1][0] + 1000
    _patched(monkeypatch, trophy.TRACKS_BY_ID[track_id], value)
    state = _state(_save(), track_id)
    assert state['value'] == value
    assert state['reached'] == len(steps)
    assert state['done'] is True
    assert state['level'] == len(steps) - 1
    assert state['target'] == steps[-1][0]
    assert state['ratio'] == 1


@pytest.mark.parametrize('row', BOUNDARY_TRACKS, ids=BOUNDARY_IDS)
def test_boundary_check_grants_all_steps(row, monkeypatch):
    """`check` 对边界值给出的新奖杯 = 该轨道的已达档数（逐档、等级色正确）。"""
    track_id, _name, _retired, steps, _template = row
    value = steps[0][0]
    _patched(monkeypatch, trophy.TRACKS_BY_ID[track_id], value)
    result = trophy.check(_save())
    mine = [item for item in result['new'] if item['track'] == track_id]
    assert [(item['level'], item['grade']) for item in mine] == [(0, steps[0][1])]
    assert mine[0]['name'] == trophy.TRACKS_BY_ID[track_id]['name']
    assert result['save']['trophy']['seen'][track_id] == 1


# ---------------------------------------------------------------------------
# 8. check：新达成写回 seen
# ---------------------------------------------------------------------------


def test_check_empty_save():
    result = trophy.check(_save())
    assert result['new'] == []
    assert result['total'] == 0
    assert result['save']['trophy'] == {'seen': {}, 'n': {}, 'kinds': [], 'day': ''}


def test_check_grants_each_step():
    result = trophy.check(_save(draws=1000))
    assert [item['track'] for item in result['new']] == ['open'] * 3
    assert [item['level'] for item in result['new']] == [0, 1, 2]
    assert [item['grade'] for item in result['new']] == [0, 1, 2]
    assert [item['goal'] for item in result['new']] == ['开启 50 包', '开启 300 包', '开启 1000 包']
    assert result['new'][0]['name'] == '开包'
    assert result['save']['trophy']['seen'] == {'open': 3}


def test_check_incremental_after_seen():
    save = _save(draws=1000, trophy=_trophy(seen={'open': 2}))
    result = trophy.check(save)
    assert [(item['track'], item['level']) for item in result['new']] == [('open', 2)]
    assert result['save']['trophy']['seen'] == {'open': 3}


def test_check_is_idempotent():
    assert trophy.check(_save(draws=1000, trophy=_trophy(seen={'open': 3})))['new'] == []


def test_check_does_not_mutate_input():
    save = _save(draws=1000)
    trophy.check(save)
    assert save['trophy'] is None


def test_check_total_is_trophy_count():
    result = trophy.check(_save(draws=1000))
    assert result['total'] == trophy.summary(result['save'])['done']
    assert result['total'] == 3


def test_check_multiple_tracks_ordered():
    """新奖杯按轨道顺序排列（同一轨道内按档位从低到高）。"""
    result = trophy.check(_save(draws=50, keys=R10))
    order = [t['id'] for t in trophy.TROPHY_TRACKS]
    tracks = [item['track'] for item in result['new']]
    assert tracks == sorted(tracks, key=order.index)
    assert (('open', 0) in [(item['track'], item['level']) for item in result['new']])
    assert (('r', 0) in [(item['track'], item['level']) for item in result['new']])
    assert 'cards' not in tracks                     # 10 张卡还没到 50


def test_check_retired_track_entries():
    result = trophy.check(_save(trophy=_trophy(n={'refresh': 20})))
    assert [(item['track'], item['level'], item['grade'], item['goal']) for item in result['new']] == [
        ('refresh', 0, 0, '刷新货架 5 次'),
        ('refresh', 1, 1, '刷新货架 20 次'),
    ]
    assert result['save']['trophy']['seen'] == {'refresh': 2}


def test_check_creates_trophy_and_keeps_counters():
    result = trophy.check(_save(draws=50, trophy=_trophy(n={'ten': 5}, kinds=['base'])))
    assert result['save']['trophy']['n'] == {'ten': 5}
    assert result['save']['trophy']['kinds'] == ['base']
    assert result['save']['trophy']['seen'] == {'open': 1, 'ten': 2}


def test_check_migrates_legacy_counters():
    result = trophy.check(_save(trophy=_trophy(legacy={'market': 120, 'gifts': 0, 'ads': 0, 'streak': 0})))
    assert 'legacy' not in result['save']['trophy']
    assert result['save']['trophy']['n'] == {'market': 120, 'gifts': 0, 'ads': 0, 'streak': 0}
    assert [item['track'] for item in result['new']] == ['market'] * 3
    assert result['new'][-1]['goal'] == '在市场领取 100 包'


def test_check_total_track_entry():
    """total 轨道跨过 20 档时也会给奖杯。"""
    save = _save(draws=3600, level={'lv': 160, 'charge': 0},
                 trophy=_trophy(n={'ten': 30, 'gold': 36, 'gifts': 1}))
    totals = [item for item in trophy.check(save)['new'] if item['track'] == 'total']
    assert [(item['level'], item['goal'], item['grade']) for item in totals] == [(0, '获得 20 个奖杯', 0)]


def test_check_two_runs_accumulate():
    first = trophy.check(_save(draws=60))
    assert [item['track'] for item in first['new']] == ['open']
    second = trophy.check({**first['save'], 'draws': 400})
    assert [(item['track'], item['level']) for item in second['new']] == [('open', 1)]


# ---------------------------------------------------------------------------
# 9. summary / ratio
# ---------------------------------------------------------------------------


def test_summary_empty_save():
    result = trophy.summary(_save())
    assert result['done'] == 0
    assert result['total'] == ALL_STEPS - 10        # 减去两条未达成的退休轨道（各 5 档）
    assert result['total'] == 204
    assert result['by_grade'] == [0, 0, 0, 0, 0]


def test_summary_total_matches_state_steps():
    save = _save(keys=MIXED48)
    states = trophy.track_states(save)
    result = trophy.summary(save)
    assert result['total'] == sum(len(state['steps']) for state in states)
    assert result['done'] == sum(state['reached'] for state in states)


def test_summary_by_grade_counts():
    save = _save(keys=MIXED48)
    result = trophy.summary(save)
    expected = [0, 0, 0, 0, 0]
    for state in trophy.track_states(save):
        for _goal, grade in state['steps'][:state['reached']]:
            expected[grade] += 1
    assert result['by_grade'] == expected
    assert sum(result['by_grade']) == result['done']


def test_summary_done_after_check():
    result = trophy.check(_save(draws=1000))
    assert trophy.summary(result['save'])['done'] == result['total']


def test_ratio_bounds():
    for state in trophy.track_states(_save(keys=MIXED48, draws=99999)):
        assert 0 <= state['ratio'] <= 1


def test_state_keys():
    state = _state(_save(keys=MIXED48), 'cards')
    assert set(state) == {'id', 'name', 'retired', 'value', 'reached', 'done', 'level',
                          'target', 'ratio', 'goal', 'steps'}
