"""人物身份的生成（原版 baseIdentityOf / historicalIdentity / snapshot 的 1:1 移植）。

一张卡的完整数据链路：
    id ──baseIdentityOf/historicalIdentity──> identity ──snapshot(identity, age)──> person
其中 age 单位是**月**（0 … maxAge），person 就是卡面渲染与存档使用的字典。
"""

from __future__ import annotations

import math
import re

from . import data
from .attributes import (
    aptitude_for,
    attributes_for,
    card_x,
    gompertz_age,
    score_for_x,
    tier_for_x,
)
from .abilities import (
    abilities,
    career_talent,
    curated_talents,
    famous_talents,
    profession_context,
)
from .places import era_for, origin_of
from .rng import pick, random_for, weighted
from .wishes import wish_for

SPECIAL_PEOPLE = {int(k): v for k, v in data.load('special_people').items()}
SURNAME_PROFILES = set(data.load('surname_profiles')) or {
    'turkish', 'russian', 'british', 'iberian', 'italian', 'french', 'brazil', 'thai',
    'filipino', 'southasiaMuslim', 'eastafrica', 'europe', 'west', 'india', 'africa',
    'indoModern', 'mediterranean', 'spanish', 'north', 'persian', 'swahili',
}

AGRARIAN_WORK = re.compile('农|耕|牧|采集|编篮|制绳|摘果|樵|渔民|放羊')

# 原版 SURNAME_PROFILES / MODERN_JOBS 等在 data 里已是运行时结构：
#   MODERN_JOBS_RAW = [[since_year, [[weight, name], ...]], ...]（按年份从新到旧）
MODERN_JOBS = [(since, [(w, name) for w, name in table]) for since, table in data.MODERN_JOBS_RAW]
PROFILE_JOBS = {key: [(w, role) for w, role in table] for key, table in data.PROFILE_JOBS_RAW.items()}

TITLE_PREFIX = re.compile(
    '^(美国|英国|法国|德国|苏联|苏俄|日本|印度|俄罗斯帝国|俄罗斯|俄国|奥斯曼|奥地利|意大利|伊拉克|土耳其|智利|加纳|'
    '肯尼亚|坦桑尼亚|新加坡|刚果|古巴|埃及|南非|沙特阿拉伯|巴基斯坦|朝鲜|越南|伊朗|莫卧儿|清朝|明朝|唐朝|唐代|'
    '北宋|南宋|西汉|东汉末年|东汉|蜀汉|曹魏|孙吴|东吴|武周|秦朝|秦国|齐国|战国赵国|战国|春秋|雅典|马其顿|罗马|'
    '东罗马|西罗马|迦太基|阿拉伯|倭马亚王朝|阿拔斯王朝|阿拔斯|塞尔柱|法蒂玛王朝|阿尤布王朝|蒙古帝国|蒙古|'
    '帖木儿帝国|萨法维王朝|卡扎尔王朝|孔雀王朝|托勒密王朝|阿卡德王国|古巴比伦|新巴比伦|古埃及|波斯|斯巴达|'
    '本都|伊庇鲁斯|英格兰与丹麦|英格兰|苏格兰|大不列颠|威塞克斯|丹麦|瑞典|普鲁士|哈布斯堡|神圣罗马帝国|'
    '神圣罗马|西班牙|卡斯蒂利亚|夏威夷|祖鲁|阿散蒂|马里帝国|印加|阿兹特克|蒲甘王朝|吴哥|东吁王朝|阮朝|'
    '越南陈朝|陈朝|南唐|后金|高句丽|吐蕃|匈人|德意志帝国|德川家|明郑|江户幕府|日本战国|战国|明治时期|'
    '美利坚联盟国|大哥伦比亚|南美独立战争|墨西哥革命|印度起义|古巴独立战争|海地革命|胡斯派|瓦拉几亚|'
    '波兰立陶宛|波兰|扎波罗热哥萨克|恩东戈与马坦巴|拉科塔部落|拉科塔战争|阿帕奇|迈索尔|马拉塔|伊斯兰教|'
    '基督教|天主教|唐代佛教|东晋佛教|陆军|海军|亚历山大麾下|切鲁西部族|国家或|苏联对外贸易|开国|早期|伊朗|'
    '英国陆军|法兰克|法兰克军队|蜀汉|奥斯曼海军|明朝水师|朝鲜水军|雅典海军)'
)

_EMPEROR_TITLES = re.compile(
    '皇帝$|^汉高祖$|^汉武帝$|^汉光武帝$|^隋文帝$|^唐太宗$|^唐玄宗$|^宋太祖$|^元世祖$|^明太祖$|^明成祖$'
)

_POST_RULES = [
    ('天皇$', '天皇'), ('沙皇$', '沙皇'), ('法老$', '法老'), ('女王$', '女王'), ('王后$', '王后'),
    ('国王$', '国王'), ('赞普$', '赞普'), ('大汗$', '大汗'), ('苏丹$', '苏丹'), ('沙阿$', '沙阿'),
    ('哈里发$', '哈里发'), ('大公$', '大公'), ('君主$', '君主'),
]


def plain_title(title) -> str:
    """职位而非描述：「乾隆皇帝」→皇帝，「德国外交部长」→外交部长。"""
    text = str(title or '').split('、')[0]
    if _EMPEROR_TITLES.search(text):
        return '皇帝'
    for pattern, post in _POST_RULES:
        if re.search(pattern, text):
            return post
    for pattern, post in (
        (r'(创始人|创立者|开祖)$', '君主' if '王朝' in text else '宗教领袖'),
        (r'统治者$', '君主'),
        (r'核心人物$|宗教领袖$|圣徒运动领袖$', '宗教领袖'),
        (r'主席$', '主席'), (r'僧人$', '僧人'), (r'将领$', '将领'), (r'统帅$', '统帅'),
        (r'元帅$', '元帅'), (r'委员长$', '委员长'), (r'总督$', '总督'),
    ):
        if re.search(pattern, text):
            return post
    for _ in range(4):
        m = TITLE_PREFIX.match(text)
        if not m or len(m.group(0)) >= len(text) or (len(text) > len(m.group(0)) and text[len(m.group(0))] == '教'):
            break
        text = text[len(m.group(0)):]
    return text


def month_of_birth(person_id: int, epoch_index: int) -> int:
    """出生月份：按累计出生分位表反查（含月份精度）。"""
    period = data.BIRTH_PERIODS_RAW[epoch_index]
    begin, duration = period['begin'], period['duration']
    edges = data.BIRTH_ANCHORS[epoch_index]
    lo, hi = 0, len(edges) - 1
    while lo < hi:
        middle = (lo + hi) >> 1
        if edges[middle] < person_id:
            lo = middle + 1
        else:
            hi = middle
    prior = edges[lo - 1] if lo else (
        data.BIRTH_PERIODS_RAW[epoch_index - 1]['last'] if epoch_index else 0
    )
    first_month = duration * lo // len(edges)
    span = duration * (lo + 1) // len(edges) - first_month
    return begin + first_month + (person_id - prior - 1) * span // (edges[lo] - prior)


def cultural_profile(region: str, year: int, rng) -> dict:
    """把大文化区分成具体民族。"""
    if year < -3199:
        return {'key': 'early', 'place': region}
    if region == '东亚':
        if year > 600 and rng() < 0.09:
            return {'key': 'japan', 'place': '日本列岛'}
        key = 'chinaEarly' if year < 500 else ('chinaImperial' if year < 1949 else 'chinaModern')
        place = pick(_tokens('黄河流域/长江流域/关中/江淮/川盆地/珠江流域'), rng).replace('川盆地', '四川盆地')
        return {'key': key, 'place': place}
    if region == '南亚':
        if year < -1500:
            return {'key': 'early', 'place': pick(_tokens('印度河流域/恒河平原/德干高原'), rng)}
        if year >= -300 and rng() < 0.22:
            return {'key': 'tamil', 'place': pick(_tokens('南印度沿岸/德干高原南缘'), rng)}
        return {'key': 'india', 'place': pick(_tokens('恒河平原/印度河流域/德干高原'), rng)}
    if region == '西亚':
        if year >= -750 and rng() < 0.28:
            return {'key': 'iran' if year < 650 else 'persian', 'place': '伊朗高原'}
        if year < -200:
            return {'key': 'westAncient', 'place': '两河流域'}
        if year < 650:
            if rng() < 0.42:
                return {'key': 'iran', 'place': '两河流域'}
            return {'key': 'mediterranean', 'place': pick(_tokens('安纳托利亚/黎凡特'), rng)}
        return {'key': 'west', 'place': pick(_tokens('两河流域/阿拉伯半岛/黎凡特'), rng)}
    if region == '欧洲':
        if year < -900:
            key = 'early'
        else:
            key = 'mediterranean' if year < 500 else 'europe'
        places = _tokens('地中海北岸/巴尔干半岛/意大利半岛') if year < 500 else _tokens(
            '莱茵河流域/伊比利亚半岛/中欧平原/多瑙河流域/不列颠群岛/东欧平原')
        return {'key': key, 'place': pick(places, rng)}
    if region == '北非':
        if year < -3100:
            return {'key': 'early', 'place': '尼罗河流域'}
        if year < -300:
            return {'key': 'egypt', 'place': '尼罗河流域'}
        if year < 640:
            return {'key': 'nileLate', 'place': '尼罗河流域'}
        return {'key': 'west', 'place': pick(_tokens('尼罗河流域/马格里布'), rng)}
    if region == '东非':
        if year > 950 and rng() < 0.32:
            return {'key': 'swahili', 'place': '东非沿岸'}
        return {'key': 'early', 'place': pick(_tokens('东非大湖区/东非高原'), rng)}
    if region == '西非':
        return {'key': 'early' if year < 300 else 'africa',
                'place': pick(_tokens('尼日尔河流域/西非草原/几内亚湾沿岸'), rng)}
    if region == '东南亚':
        key = 'early' if year < 500 else ('southeast' if year < 1940 else 'indoModern')
        return {'key': key, 'place': pick(_tokens('中南半岛/湄公河流域/马来群岛'), rng)}
    if region == '美洲':
        if year < -1500:
            return {'key': 'early', 'place': pick(_tokens('中美洲/安第斯山地/北美大陆'), rng)}
        if year < 1500:
            if rng() < 0.54:
                return {'key': 'americaEarly', 'place': '中美洲' if year < 1300 else '墨西哥高原'}
            return {'key': 'andes', 'place': '安第斯山地'}
        if year < 1620 or rng() < 0.74:
            return {'key': 'spanish',
                    'place': pick(_tokens('墨西哥高原/中美洲/加勒比海沿岸/安第斯山地/南美大西洋沿岸'), rng)}
        return {'key': 'north', 'place': pick(_tokens('北美东岸/北美内陆/北美西岸'), rng)}
    if year < 1000:
        return {'key': 'early', 'place': '大洋洲'}
    if year < 1800 or rng() < 0.46:
        return {'key': 'ocean', 'place': pick(_tokens('澳洲东岸/波利尼西亚群岛/南太平洋沿岸'), rng)}
    return {'key': 'north', 'place': pick(_tokens('澳洲东岸/波利尼西亚群岛/南太平洋沿岸'), rng)}


def national_profile(profile: dict, region: str, year: int, extra) -> dict:
    """把大文化再拆成具体民族（用自己的随机流，不影响其他字段）。"""
    key, place = profile['key'], profile['place']
    x = extra()
    if key == 'early':
        if region == '东非' and year >= 1000:
            return {'key': 'eastafrica', 'place': place}
        return profile
    if region == '东亚' and key.startswith('china') and year > -300 and x < 0.055:
        return {'key': 'korea', 'place': '朝鲜半岛'}
    if key == 'europe':
        if place == '不列颠群岛':
            return {'key': 'british', 'place': place}
        if place == '伊比利亚半岛':
            return {'key': 'iberian', 'place': place}
        if place == '东欧平原':
            return {'key': 'russian', 'place': place}
        if x < 0.22:
            return {'key': 'italian', 'place': '意大利半岛'}
        if x < 0.46:
            return {'key': 'french', 'place': '法兰西'}
        return profile
    if key == 'spanish' and place == '南美大西洋沿岸':
        return {'key': 'brazil', 'place': place}
    if key == 'west' and year >= 1100 and x < 0.3:
        return {'key': 'turkish', 'place': '安纳托利亚'}
    if key in ('southeast', 'indoModern') and year >= 900:
        if place == '中南半岛':
            return {'key': 'vietnam', 'place': place}
        if place == '湄公河流域':
            return {'key': 'thai', 'place': place}
        if year >= 1600 and x < 0.4:
            return {'key': 'filipino', 'place': '菲律宾群岛'}
    if key == 'india' and year >= 1200 and x < 0.32:
        return {'key': 'southasiaMuslim', 'place': place}
    return profile


def profile_name_base(profile: dict, female: bool, year: int, rng, person_id: int) -> str:
    """按民族命名规则生成姓名（随机序列与原版完全一致）。"""
    key = profile['key']
    given_pool, family_pool = data.NAME_POOLS[key][1 if female else 0], data.NAME_POOLS[key][2]
    given = pick(given_pool, rng)
    suffix = pick(family_pool, rng)
    variant = random_for(person_id, 0x3C3AE271)
    if key.startswith('china') or key in ('korea', 'vietnam'):
        return suffix + given
    if key == 'russian' and female:
        tail = suffix[:-1] + '娃' if suffix.endswith('夫') else suffix
        return given + '·' + tail
    if key == 'japan':
        return given + '·' + suffix if year < 1875 and rng() < 0.8 else suffix + given
    if key == 'early':
        informal = year >= -3199 or rng() < 0.55
        return given if informal and variant() < 0.08 else suffix + '·' + given
    if key == 'west' and 650 < year < 1860 and rng() < 0.57:
        return given + ('·宾特·' if female else '·本·') + suffix.split('·')[-1]
    formal = key in SURNAME_PROFILES and (year > 1500 or rng() < 0.37)
    if formal and year >= 1650 and key in ('europe', 'spanish', 'north') and variant() < 0.42:
        second = pick(given_pool, variant)
        if second != given:
            return given + '·' + second + '·' + suffix
    return given + '·' + (suffix.split('·')[-1] if key == 'west' else suffix)


def profession_for(key: str, year: int, age: int, rng) -> str:
    """职业：按时代与年龄取样。"""
    if age < 72:
        return '幼儿'
    if age < 168:
        return '学生' if year >= 1900 and rng() < 0.8 else '孩童'
    if age < 216 and year >= 1950 and rng() < 0.73:
        return '学生'
    modern = next((job for job in MODERN_JOBS if year >= job[0]), None)
    if modern:
        return weighted(modern[1], rng)
    own = PROFILE_JOBS[key]
    if key == 'early' or year < -3000:
        return weighted(own, rng)
    scale = sum(weight for weight, _ in own) / 16
    extra_jobs = data.SETTLED_JOBS + data.EARLY_MODERN_JOBS if year >= 1500 else data.SETTLED_JOBS
    extra = [(weight * scale, role) for weight, role in extra_jobs]
    return weighted(own + extra, rng)


def _tokens(text: str):
    return text.split('/')


def base_identity_of(person_id: int) -> dict:
    """普通人的身份。"""
    row = data.PEOPLE_BY_ID.get(person_id)
    if row:
        return historical_identity(row)
    rng = random_for(person_id, 0x243F6A88)
    index = next(i for i, period in enumerate(data.BIRTH_PERIODS_RAW) if person_id <= period['last'])
    epoch = data.BIRTH_PERIODS_RAW[index]['epoch']
    under_five, young, adult_mean = epoch[5], epoch[6], epoch[7]
    birth_month = month_of_birth(person_id, index)
    birth = birth_month // 12
    month = birth_month - birth * 12
    region = weighted(
        [(weight, data.REGIONS[i]) for i, weight in enumerate(data.REGIONAL_WEIGHTS[index])], rng)
    profile = national_profile(
        cultural_profile(region, birth, rng), region, birth, random_for(person_id, 0x6E47A1C3))
    female = rng() < 0.491
    name = profile_name_base(profile, female, birth, rng, person_id)
    roll = rng()
    if roll < under_five:
        life = 1 + int(math.floor(59 * rng() ** 2))
    elif roll < under_five + young:
        r = rng()
        life = 60 + int(math.floor(120 * r * (0.8 + 0.2 * rng())))
    else:
        life = int(clamp(round(12 * gompertz_age(adult_mean + (1.8 if female else -1.8),
                                                 max(1e-12, rng()))), 180, 122 * 12))
    max_age = min(life - 1, data.PRESENT_MONTH - birth_month)
    return {
        'id': person_id, 'name': name, 'birth': birth, 'month': month, 'birthMonth': birth_month,
        'maxAge': max_age, 'life': life, 'region': region, 'place': profile['place'],
        'female': female, 'profile': profile['key'], 'birthPeriod': index, 'historical': None,
    }


def clamp(value, low, high):
    return max(low, min(high, value))


_PROFILE_BY_COUNTRY = {
    'CN': ('TW', 'HK', 'MO'), 'JP': None, 'KR': ('KP',), 'MN': ('MN',),
}


def historical_identity(row: list) -> dict:
    """名人：数据行 → 身份。"""
    if len(row) < 20:  # 原版解构缺失位为 undefined，这里补 None 保持同样的语义
        row = list(row) + [None] * (20 - len(row))
    (pid, name, category_index, title, birth_month, birth_detail, birth_day, death_month,
     death_detail, place, region, country, female, _unk, qid, talents, original_name,
     looks_estimate, happy_estimate, death_day) = row
    birth = birth_month // 12
    month = birth_month - birth * 12
    profile = national_profile(
        cultural_profile(region, birth, random_for(pid, 0x19CCFE83)), region, birth,
        random_for(pid, 0x6E47A1C3))['key']
    if country in ('CN', 'TW', 'HK', 'MO'):
        profile = 'chinaEarly' if birth < 500 else ('chinaImperial' if birth < 1949 else 'chinaModern')
    if country == 'JP':
        profile = 'japan'
    if country in ('KR', 'KP'):
        profile = 'korea'
    if country == 'MN':
        profile = 'chinaImperial'
    if region == '欧洲':
        profile = 'mediterranean' if birth < 600 else 'europe'
    if country == 'EG' and birth < 650:
        profile = 'egypt' if birth < -330 else 'nileLate'
    if country in ('US', 'CA', 'AU', 'NZ'):
        profile = 'north'
    if death_month is None:
        life = None
    else:
        life = max(1, death_month - birth_month - (
            1 if death_day is not None and death_day < birth_day else 0))
    max_age = max(0, min(data.PRESENT_MONTH - birth_month, 59 * 12)) if life is None else life - 1
    historical = {
        'category': data.HISTORICAL_CATEGORIES[category_index],
        'categoryIndex': category_index,
        'title': plain_title(title),
        'originalName': original_name,
        'qid': qid,
        'country': country,
        'birthDetail': birth_detail,
        'birthDay': birth_day,
        'deathDetail': death_detail,
        'looksEstimate': looks_estimate,
        'happyEstimate': happy_estimate,
        'occupation': data.HISTORICAL_OCCUPATIONS.get(str(pid)),
    }
    historical['tags'] = sorted(curated_talents(data.editorial_talents(pid)), key=lambda t: t['rank'])
    editorials = [{'i': i, 'rank': rank, 'tier': tier} for i, rank, tier in (talents or [])]
    if data.historical_profile(pid):
        historical['attributeTags'] = None
    else:
        occupation = FAMOUS_CRAFT.get(name) or historical['occupation']
        historical['attributeTags'] = sorted(
            famous_talents(pid, birth, category_index, occupation, editorials),
            key=lambda t: t['rank'])
    return {
        'id': pid, 'name': name, 'birth': birth, 'month': month, 'birthMonth': birth_month,
        'maxAge': max_age, 'life': life, 'region': region, 'place': place,
        'female': bool(female), 'profile': profile, 'historical': historical,
    }


# 少数人名与记录职业不一致时的额外天赋池（原版 FAMOUS_CRAFT）
FAMOUS_CRAFT = {
    '李小龙': 'MARTIAL ARTS', '迈克尔·杰克逊': 'SINGER', '弗雷迪·默丘里': 'SINGER',
    '鲍勃·马利': 'SINGER', '列奥纳多·达·芬奇': 'PAINTER', '玛丽·居里': 'CHEMIST',
    '王羲之': 'CALLIGRAPHER', '王献之': 'CALLIGRAPHER', '颜真卿': 'CALLIGRAPHER',
    '柳公权': 'CALLIGRAPHER', '欧阳询': 'CALLIGRAPHER', '怀素': 'CALLIGRAPHER',
    '米芾': 'CALLIGRAPHER', '赵孟頫': 'CALLIGRAPHER', '沃尔特·迪士尼': 'COMIC ARTIST',
}


def identity_of(person_id: int) -> dict:
    """身份，含少数手工卡（SPECIAL_PEOPLE）。"""
    base = base_identity_of(person_id)
    special = SPECIAL_PEOPLE.get(person_id)
    if not special:
        return base
    if special.get('name'):
        base['name'] = special['name']
    if 'female' in special:
        base['female'] = special['female']
    base['life'] = special['life']
    base['maxAge'] = special['life']
    return base


def special_snapshot(person: dict) -> dict:
    """手工卡的固定属性/天赋。"""
    special = SPECIAL_PEOPLE.get(person['id'])
    if not special:
        return person
    from .attributes import rank_for_score
    from .abilities import ABILITY_INDEX_BY_NAME

    attributes = []
    for i, attr in enumerate(person['attributes']):
        rank = rank_for_score(special['attr'][i])
        attributes.append({**attr, 'score': special['attr'][i], 'rank': rank,
                           'scoreRank': rank, 'tier': tier_for_rank(rank)})
    tags = []
    for k, (name, tier) in enumerate(special['tags']):
        tags.append({
            'i': ABILITY_INDEX_BY_NAME[name],
            'rank': max(1, int(math.floor(data.RARITIES[tier]['threshold'] * (0.3 - k * 0.02)))),
            'tier': tier,
        })
    x = data.TIER_X[4] * 0.4
    return {**person, 'role': special['role'], 'attributes': attributes, 'tags': tags,
            'x': x, 'score': score_for_x(x), 'tier': 4}


def tier_for_rank(rank: int) -> int:
    """rank 落在第几档稀有度（0..4）。"""
    result = 0
    for i, rarity in enumerate(data.RARITIES):
        if rank <= rarity['threshold']:
            result = i
    return result


CHIANG_ROLES = [(int(year), role) for year, role in data.CHIANG_ROLES]
WU_ZETIAN_ROLES = [(int(year), role) for year, role in data.WU_ZETIAN_ROLES]


def _find_last_roles(rows, year):
    found = None
    for since, role in rows:
        if year >= since:
            found = role
    return found


def snapshot(identity: dict, age: int) -> dict:
    """把身份 + 年龄（月）渲染成一张卡的全部数据。"""
    person_id = identity['id']
    birth, month, profile = identity['birth'], identity['month'], identity['profile']
    life = identity['life']
    year = birth + (month + age) // 12
    historical = identity.get('historical')
    if person_id == data.CHIANG_ID:
        dated_role = _find_last_roles(CHIANG_ROLES, year)
    elif historical and historical.get('qid') == 'Q9738':
        dated_role = _find_last_roles(WU_ZETIAN_ROLES, year)
    else:
        dated_role = None
    if dated_role:
        role = dated_role
    elif historical and age >= 216:
        role = historical['title']
    elif historical and age >= 168:
        role = '青少年'
    else:
        role = profession_for(profile, year, age, random_for(person_id, 0xC3194A51))
    aptitude = None if historical else aptitude_for(identity)
    tags = historical['tags'] if historical else abilities(identity, age, year, aptitude)
    career = profession_context(identity, year, age, role)
    talent = None if historical else career_talent(tags, year, age)
    if talent and not talent['fits'].search(career['role']) and random_for(person_id, 0x2C1F6B3D)() < 0.4:
        career = {**career, 'role': talent['job']}
    attributes = attributes_for(identity, age, year, career, tags, aptitude)
    wish = wish_for(identity, age, year, attributes)
    target_x = getattr(attributes, 'targetX', None)  # 原版 attributes.targetX（名人卡才有）
    x = target_x if target_x is not None else card_x(attributes, tags, life, bool(historical))
    nation, era = origin_of(identity)
    art = 'modern' if year >= 1950 else data.PROFILES[profile][3]
    person = {
        **identity,
        'nation': nation,
        'era': era,
        'year': year,
        'age': age,
        'remaining': None if life is None else life - age,
        'role': career['role'],
        'wish': wish['text'] if wish else None,
        'wishKind': wish['kind'] if wish else None,
        'wishId': wish['id'] if wish else 0,
        'attributes': attributes,
        'tags': tags,
        'x': x,
        'score': score_for_x(x),
        'tier': tier_for_x(x),
        'art': art,
    }
    return special_snapshot(person)


def person_key(person: dict) -> str:
    return f"{person['id']}:{person['age']}"


def load_person(key: str) -> dict:
    """从 `id:age` 还原一张卡（与原版 loadPerson 一致）。"""
    pid, age = (int(x) for x in key.split(':'))
    identity = identity_of(pid)
    return snapshot(identity, clamp(age, 0, identity['maxAge']))
