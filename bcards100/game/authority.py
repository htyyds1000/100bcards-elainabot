"""服务端权威合并：网页上传的存档只当「显示缓存」，一个字段都不许变成真相。

为什么还要这一层
----------------
``game/validate.py``（S2）是**增量校验**：它拿服务端账本 ``game.ledger`` 给
"多出来的卡 / 包 / 等级"算一个上限，超了就削。但根子上它仍然相信客户端：
只要客户端改得"不太多"（比如把 ``draws`` 加 50，或者把 ``level.lv`` 改成正好
上限值），校验就会放过，于是那份被人为编造的存档就变成了**服务端存档**。

本模块把方向反过来 —— **服务端存档是唯一基线**：

* :data:`DERIVED_KEYS`（卡、包、开包数、等级、宝箱、保底、剧情、市场、奖杯、
  已赠、待开、停放、基础包额度）**一律以服务端为准**，客户端传什么都不采信；
* :data:`COSMETIC_KEYS`（音效开关、引导已读、当前卡包、语言、改名、前世、收藏夹、
  卡片愿望、愿望历史、免费额度、礼物日计数）**采信客户端**，但每一个都要过形状 /
  归属校验：指向的卡必须真的在图鉴里、愿望必须是合法 id、当前卡包必须真的存在；
* 带**抽卡租约**的写回（``lease`` 非空）不再采信客户端给的结果，而是拿租约里的
  seed 在服务端存档上**重放**这次开包（:func:`game.lease.replay`），把回放结果
  （``keys / packs / draws / pity / drama / wishHistory``）当成新基线，再叠加 cosmetic。

一句话：**客户端改本地数据除了"音效开关"这类装饰项，什么也改不动。**

两档兜底（绝不误伤正常玩家）
---------------------------
服务端回放做不出来的时候（前世 / 同名包没法 1:1 复现，或者连开的是哪个包都反推
不出来），本模块**不会**简单地把客户端多出来的卡丢掉 —— 那会把玩家真抽到的卡
删掉。这时 :func:`plan_upload` 把 ``needs_legacy`` 置真，由调用方退回
``game.validate`` + ``game.clamp`` 的**有界接受**路径（宽松时修正后收下）。
``security.drift`` 一类的"我判不了"永远走这条宽容路径。

对外 API::

    merge_upload(openid, incoming_save, server_save, *, lease=None) -> dict
    plan_upload(openid, incoming_save, server_save, *, lease=None) -> dict
    keys_gained(incoming_save, server_save) -> list[str]
    cosmetic_text(state) -> str

``server_save`` 传 ``store.get_save()`` 的结果；本模块**不写库、不改入参、
绝不抛异常**（内部异常一律退化到"服务端原样"，因为服务端那份永远是安全的）。
"""

from __future__ import annotations

import copy
import json
import time

from .. import runtime
from . import lease as lease_module

try:      # 存档 schema（和 store / webstate / validate 用同一份规则）
    from . import save as save_schema  # type: ignore
except Exception:      # pragma: no cover - save.py 是随包发布的，正常不会缺席
    save_schema = None

#: **采信客户端**的装饰性字段（改它们不会凭空多出任何游戏资产）
COSMETIC_KEYS = ('sound', 'guideSeen', 'currentPack', 'lang', 'nameOverrides',
                 'pastLives', 'favorites', 'cardWishes', 'wishHistory',
                 'freeUsed', 'giftDay')
#: **只认服务端**的派生字段（客户端传什么都不采信）
DERIVED_KEYS = ('keys', 'packs', 'draws', 'level', 'chests', 'pity', 'pitySR', 'urPity',
                'drama', 'market', 'trophy', 'gifted', 'pending', 'parked',
                'baseLimited')

#: 愿望历史最多留多少条（与原版 ``RECENT_WISH_LIMIT`` 一致）
WISH_HISTORY_LIMIT = 99
#: ``freeUsed`` 最多留多少条 / 单条最长多少字符（原版 ``load()`` 的规则）
FREE_USED_LIMIT = 20
FREE_USED_TEXT = 20
#: 收藏夹最多多少张（防"一个大数组把存档撑爆"）
FAVORITES_LIMIT = 500
#: 改名 / 前世名 / 语言标签的最大长度
NAME_TEXT_LIMIT = 24
LANG_TEXT_LIMIT = 12
#: ``giftDay.day`` 的最长长度（原版 ``slice(0, 12)``）
GIFT_DAY_TEXT = 12
#: ``giftDay.count`` 的合理上限（每天最多领几份，给足余量）
GIFT_COUNT_LIMIT = 999

#: 客户端"多出来的卡"最多记多少条进审计明细（防大存档把日志撑爆）
AUDIT_CARDS_LIMIT = 40


# ---------------------------------------------------------------------------
# 小工具（一律不抛异常）
# ---------------------------------------------------------------------------


def _uid(openid) -> str:
    """和 ``store`` / ``webstate`` / ``ledger`` 保持一致的 ID 规范化。"""
    return str(openid or '').strip() or 'unknown'


def _now_ms() -> int:
    return int(time.time() * 1000)


def _as_bool(value, default: bool = False) -> bool:
    """任意值 → 布尔（只认明确的真 / 假，其它按 ``default``）。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ('true', '1', 'yes', 'on'):
            return True
        if text in ('false', '0', 'no', 'off', ''):
            return False
    return default


def _as_int(value, default: int = 0) -> int:
    """任意值 → 整数（``bool`` / 转不动 → ``default``）。"""
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def valid_key(key) -> bool:
    """卡键是否合法（``id:age``；规则复用 ``game.save.valid_key``）。"""
    if save_schema is not None and hasattr(save_schema, 'valid_key'):
        try:
            return bool(save_schema.valid_key(key))
        except Exception:
            return False
    if not isinstance(key, str) or ':' not in key:
        return False
    left, _, right = key.partition(':')
    return left.isdigit() and right.isdigit()


def valid_pack_key(key) -> bool:
    """卡包键是否合法（规则复用 ``game.save.valid_pack_key``）。"""
    if save_schema is not None and hasattr(save_schema, 'valid_pack_key'):
        try:
            return bool(save_schema.valid_pack_key(key))
        except Exception:
            return False
    return isinstance(key, str) and ':' in key


def wish_count() -> int:
    """合法愿望 id 的上界（``0 <= id < wish_count()``，与原版 ``WISH_BY_ID.length`` 一致）。"""
    try:
        return int(getattr(save_schema, 'WISH_COUNT', 0) or 0)
    except Exception:      # pragma: no cover
        return 0


def _valid_wish(value) -> int:
    """合法愿望 id → 整数；非法返回 ``-1``。"""
    if isinstance(value, bool):
        return -1
    number = _as_int(value, -1)
    if number < 0:
        return -1
    limit = wish_count()
    if limit and number >= limit:
        return -1
    return number


def _keys_of(save) -> list[str]:
    """存档 ``keys`` → 合法卡键列表（去重保序，非法项丢弃）。"""
    result: list[str] = []
    seen = set()
    values = (save or {}).get('keys')
    if not isinstance(values, (list, tuple)):
        return result
    for item in values:
        if not isinstance(item, str) or item in seen or not valid_key(item):
            continue
        seen.add(item)
        result.append(item)
    return result


def _packs_of(save) -> dict:
    """存档 ``packs`` → ``{包键: 正整数}``。"""
    result: dict[str, int] = {}
    values = (save or {}).get('packs')
    if not isinstance(values, dict):
        return result
    for key, value in values.items():
        if not isinstance(key, str) or not valid_pack_key(key):
            continue
        count = _as_int(value, 0)
        if count > 0:
            result[key] = count
    return result


def _normalize(save) -> dict:
    """按存档 schema 清洗（形状与默认值）；schema 不可用时原样浅拷贝。"""
    if not isinstance(save, dict):
        return {}
    if save_schema is not None and hasattr(save_schema, 'normalize'):
        try:
            result = save_schema.normalize(save)
            if isinstance(result, dict):
                return result
        except Exception as error:
            runtime.log.warning(f'game.save.normalize() 失败（authority 退化处理）：{error}')
    return copy.deepcopy(save)


# ---------------------------------------------------------------------------
# cosmetic 校验：每一个装饰项都要能对得上服务端真相
# ---------------------------------------------------------------------------


def _clean_text_table(value, owned: set, *, limit: int = NAME_TEXT_LIMIT):
    """``{卡键: 短文本}`` 形状（改名 / 前世名）：只留"自己的卡 + 合法短文本"。"""
    if not isinstance(value, dict):
        return None
    table: dict[str, str] = {}
    for key, text in value.items():
        if not isinstance(key, str) or key not in owned:
            continue                     # 指向不存在的卡：剔除
        if not isinstance(text, str):
            continue
        text = text.strip()
        if not text or len(text) > limit:
            continue
        table[key] = text
    return table


def _clean_wish_table(value, owned: set):
    """``cardWishes``：``{卡键: 愿望 id}``，卡必须拥有、愿望必须合法且非 0。"""
    if not isinstance(value, dict):
        return None
    table: dict[str, int] = {}
    for key, wish in value.items():
        if not isinstance(key, str) or key not in owned:
            continue
        wish_id = _valid_wish(wish)
        if wish_id > 0:
            table[key] = wish_id
    return table


def _clean_favorites(value, owned: set):
    """``favorites``：只能是"自己图鉴里有的卡"，去重保序。"""
    if not isinstance(value, (list, tuple)):
        return None
    result: list[str] = []
    seen = set()
    for item in value:
        if not isinstance(item, str) or item in seen or item not in owned:
            continue
        seen.add(item)
        result.append(item)
        if len(result) >= FAVORITES_LIMIT:
            break
    return result


def _clean_wish_history(value):
    """``wishHistory``：裁到 99 条，非法愿望 id 落成 0（与原版 ``load()`` 同口径）。"""
    if not isinstance(value, (list, tuple)):
        return None
    history = []
    for item in list(value)[-WISH_HISTORY_LIMIT:]:
        wish_id = _valid_wish(item)
        history.append(wish_id if wish_id >= 0 else 0)
    return history


def _clean_free_used(value):
    """``freeUsed``：字符串短标签数组（原版：``length < 20``、最多 20 条）。"""
    if not isinstance(value, (list, tuple)):
        return None
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item or len(item) >= FREE_USED_TEXT:
            continue
        if item in result:
            continue
        result.append(item)
        if len(result) >= FREE_USED_LIMIT:
            break
    return result


def _clean_gift_day(value, server_day):
    """``giftDay``：``{day: 'YYYY-MM-DD', count: n}``，**只认服务端当天，且只增不减**。

    每日礼物上限（``gift.daily_limit``）就是靠这个字段算的，所以这里比别的装饰项严格：

    * 只接受 ``day`` == **服务端今天**（换成未来日期就能把"今天已领 3 份"重置成 0；
      换成历史日期则等于什么都没写 —— ``api.claim_gift`` 遇到非今天的日期本来就会清零）；
    * 同一天的 ``count`` 取 ``max(客户端, 服务端)``：既不能把计数改小再领一次，
      也不会误伤"客户端比服务端记的多"这种正常时序。
    """
    if not isinstance(value, dict):
        return None
    day = value.get('day')
    if not isinstance(day, str):
        return None
    day = day.strip()[:GIFT_DAY_TEXT]
    today = time.strftime('%Y-%m-%d')
    if day != today:
        return None                      # 只认同一天：别的日期一律不采信
    count = max(0, min(GIFT_COUNT_LIMIT, _as_int(value.get('count'), 0)))
    if isinstance(server_day, dict) and str(server_day.get('day') or '')[:GIFT_DAY_TEXT] == day:
        count = max(count, max(0, min(GIFT_COUNT_LIMIT, _as_int(server_day.get('count'), 0))))
    return {'day': day, 'count': count}


def _cosmetic(field: str, incoming: dict, result: dict) -> tuple[bool, object]:
    """校验一个 cosmetic 字段。返回 ``(采信?, 值)``；``False`` 表示保留服务端原值。"""
    if field not in incoming:
        return False, None
    value = incoming.get(field)
    owned = set(_keys_of(result))
    server = result.get(field)
    if field == 'sound':
        return True, _as_bool(value, True)
    if field == 'guideSeen':
        return True, _as_bool(value, False)
    if field == 'currentPack':
        # 只接受"存档里真的有这个包"的键：否则网页会切到一个不存在的卡包上
        packs = _packs_of(result)
        if isinstance(value, str) and value in packs:
            return True, value
        return False, None
    if field == 'lang':
        if isinstance(value, str):
            text = value.strip()[:LANG_TEXT_LIMIT]
            if text and all(char.isascii() and (char.isalnum() or char in '-_') for char in text):
                return True, text
        return False, None
    if field == 'favorites':
        cleaned = _clean_favorites(value, owned)
        return (cleaned is not None), cleaned
    if field in ('nameOverrides', 'pastLives'):
        cleaned = _clean_text_table(value, owned)
        return (cleaned is not None), cleaned
    if field == 'cardWishes':
        cleaned = _clean_wish_table(value, owned)
        return (cleaned is not None), cleaned
    if field == 'wishHistory':
        cleaned = _clean_wish_history(value)
        return (cleaned is not None), cleaned
    if field == 'freeUsed':
        cleaned = _clean_free_used(value)
        return (cleaned is not None), cleaned
    if field == 'giftDay':
        cleaned = _clean_gift_day(value, server)
        return (cleaned is not None), cleaned
    return False, None


def _apply_cosmetics(incoming: dict, result: dict) -> dict:
    """把客户端传上来的 cosmetic 字段校验后叠加到权威存档上，返回叠加报告。

    返回 ``{'applied': [...], 'dropped': [...]}``：``dropped`` 里是"传了但校验不过"
    的字段名（记日志 / 审计用）。
    """
    report = {'applied': [], 'dropped': []}
    for field in COSMETIC_KEYS:
        if field in incoming and incoming[field] is None and result.get(field) is None:
            # 两边都是空（例如新档的 giftDay / market）：不算"被剔除"，
            # 免得上传一次存档就往日志里写一行没意义的东西。
            continue
        accept, value = _cosmetic(field, incoming, result)
        if accept:
            result[field] = value
            report['applied'].append(field)
        elif field in incoming:
            report['dropped'].append(field)
    return report


# ---------------------------------------------------------------------------
# 租约回放
# ---------------------------------------------------------------------------


def replay_lease(server_save: dict, incoming: dict, lease: dict):
    """按租约在服务端存档上重放一次开包，返回 ``(回放后的存档 | None, 原因, 卡包键)``。

    原因取值：

    * ``'ok'``          —— 重放成功，存档可用；
    * ``'no_pack'``     —— 连开的是哪个包都判不出来（不给种子判罪，交给宽容路径）；
    * ``'unverifiable'``—— 前世 / 同名包没法 1:1 复现（同上）；
    * ``'no_stock'``    —— 服务端存档里压根没有这个包（客户端在空手上开包）；
    * ``'error'``       —— 重放内部异常（照样交给宽容路径）。
    """
    if not isinstance(lease, dict):
        return None, 'no_pack', ''
    pack = str(lease.get('pack') or '').strip()
    if not pack:
        try:
            pack = str(lease_module.infer_pack(server_save, incoming) or '')
        except Exception as error:
            runtime.log.warning(f'反推抽卡卡包失败（按"判不了"处理）：{error}')
            pack = ''
    if not pack:
        return None, 'no_pack', ''
    if lease_module.unverifiable_pack(pack):
        return None, 'unverifiable', pack
    # 服务端存档里必须真有这个包：没有就是"空手开包"，一个字节都不能给
    if _as_int(_packs_of(server_save).get(pack), 0) <= 0:
        return None, 'no_stock', pack
    try:
        replayed = lease_module.replay(server_save, pack, lease.get('seed'))
    except Exception as error:
        runtime.log.warning(f'抽卡回放失败（按"判不了"处理）：{error}')
        return None, 'error', pack
    if not isinstance(replayed, dict):
        return None, 'error', pack
    return replayed, 'ok', pack


def mismatch_policy() -> str:
    """回放结果与客户端所报不一致时怎么办（``security.replay_mismatch``）。

    * ``'replay'``（默认）—— 以**服务端回放结果**为准：改本地数据加的卡一张都不算；
    * ``'bounded'`` —— 退回 :mod:`game.validate` + :mod:`game.clamp` 的**有界接受**：
      万一 Python 版抽卡与浏览器逐位不一致（现阶段观测到的极少数高稀有度卡包），
      玩家不会因此丢掉自己真抽到的卡；代价是"改得不多"的作弊也能蒙过去一点。
      线上发现"回放与我看到的不一样"的比例异常时，把这个值改掉即可立刻止血。
    """
    try:
        value = str(runtime.config_get('security.replay_mismatch', 'replay') or '').strip().lower()
    except Exception:
        return 'replay'
    return 'bounded' if value == 'bounded' else 'replay'


def audit_replay_mismatch(openid, mismatch: dict, *, pack: str = '') -> None:
    """「客户端报的卡与服务端回放不一致」：留一条审计（含两边的卡），便于定位真 bug。"""
    detail = json.dumps({'pack': pack,
                         'client': list((mismatch or {}).get('client') or [])[:AUDIT_CARDS_LIMIT],
                         'server': list((mismatch or {}).get('server') or [])[:AUDIT_CARDS_LIMIT],
                         'policy': mismatch_policy()}, ensure_ascii=False)
    audit('draw_replay_mismatch', openid, detail=detail, pack=pack)
    try:
        runtime.log.warning(f'抽卡回放与客户端所报不一致（{_uid(openid)}）：pack={pack} '
                            f'client={(mismatch or {}).get("client")} '
                            f'server={(mismatch or {}).get("server")}')
    except Exception:      # pragma: no cover
        pass


def keys_gained(incoming_save, server_save) -> list[str]:
    """客户端声称"新抽到"的卡键（相对服务端存档的差集，只留合法卡键）。"""
    before = set(_keys_of(server_save))
    return [key for key in _keys_of(incoming_save) if key not in before]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def plan_upload(openid, incoming_save, server_save, *, lease=None) -> dict:
    """算出"这次上传最终该落库的存档"，并给出一份结算报告（**不写库**）。

    返回::

        {
          'save': 最终存档,          # 永远可用：最差情况就是服务端原样
          'mode': 'bare' | 'lease' | 'fallback',
          'reason': 'ok' | 'no_pack' | 'unverifiable' | 'no_stock' | 'error',
          'pack': 本次回放的卡包键,
          'cards': 回放新增的卡,
          'gained': 客户端声称新增的卡,
          'ignored': 被忽略的客户端新增卡,
          'cosmetic': {'applied': [...], 'dropped': [...]},
          'needs_legacy': 是否应该退回 validate+clamp 的宽容路径,
        }

    ``mode`` 的含义：

    * ``'lease'``：带租约且回放成功 —— 派生字段全部来自回放结果；
    * ``'bare'``：没带租约 —— 派生字段全部来自服务端存档本身；
    * ``'fallback'``：带了租约但服务端判不了（前世/同名/反推不出包）——
      ``needs_legacy=True``，由调用方决定是否退回有界接受，避免删掉玩家的卡。
    """
    uid = _uid(openid)
    incoming = incoming_save if isinstance(incoming_save, dict) else {}
    server = server_save if isinstance(server_save, dict) else {}
    report = {'save': {}, 'mode': 'bare', 'reason': 'ok', 'pack': '', 'cards': [],
              'gained': [], 'ignored': [], 'cosmetic': {'applied': [], 'dropped': []},
              'needs_legacy': False, 'mismatch': None}
    try:
        # ---- ① 权威基线：服务端存档（带租约时换成回放结果）----
        base = copy.deepcopy(server)
        report['mode'] = 'bare'
        if lease:
            replayed, reason, pack = replay_lease(server, incoming, lease)
            report['reason'] = reason
            report['pack'] = pack
            if replayed is not None:
                base = replayed
                report['mode'] = 'lease'
                before = set(_keys_of(server))
                report['cards'] = [key for key in _keys_of(replayed) if key not in before]
                # 客户端"说"自己抽到的卡 vs 服务端回放出来的卡：不一致 = 改过本地数据，
                # 或者（极少数）Python 版抽卡与浏览器逐位不一致。两种都留痕，交给运维判断
                # （切换 ``security.replay_mismatch`` 见 :func:`mismatch_policy`）。
                claimed = [key for key in _keys_of(incoming) if key not in before]
                if sorted(claimed) != sorted(report['cards']):
                    report['mismatch'] = {'client': claimed, 'server': list(report['cards'])}
                    if mismatch_policy() == 'bounded':
                        # 兜底口径：不回放结果，退回有界接受 —— 宁可放过也不删玩家的卡
                        report['mode'] = 'fallback'
                        report['needs_legacy'] = True
            else:
                # 判不了：既不删玩家的卡，也不让客户端说了算 —— 交给调用方走有界路径
                report['mode'] = 'fallback'
                report['needs_legacy'] = True
        # ---- ② 形状清洗（schema 兜底：缺字段 / 类型不对一律修回默认值）----
        result = _normalize(base)
        if not isinstance(result, dict):      # pragma: no cover - _normalize 已保证 dict
            result = copy.deepcopy(server)
        # ---- ③ cosmetic 叠加（唯一采信客户端的地方）----
        report['cosmetic'] = _apply_cosmetics(incoming, result)
        # ---- ④ 客户端"多出来的卡"一律忽略（这就是"改本地数据没用"那条）----
        gained = keys_gained(incoming, server)
        report['gained'] = gained
        report['ignored'] = list(gained)
        report['save'] = result
        return report
    except Exception as error:      # 合并自己坏了：绝不能连累正常存档
        runtime.log.warning(f'权威合并内部异常，按服务端原样处理（{uid}）：{error}')
        report['save'] = copy.deepcopy(server) if isinstance(server, dict) else {}
        report['mode'] = 'bare'
        report['needs_legacy'] = False
        return report


def merge_upload(openid, incoming_save, server_save, *, lease=None) -> dict:
    """返回最终要落库的存档（:func:`plan_upload` 的薄封装，签名保持稳定）。

    * ``DERIVED_KEYS`` 一律以 ``server_save`` 为准（带租约时以回放结果为准）；
    * ``COSMETIC_KEYS`` 采信客户端，但要过形状 / 归属校验（指向不存在的卡就剔除）；
    * 本函数**不写库**，也**绝不抛异常**。
    """
    return plan_upload(openid, incoming_save, server_save, lease=lease)['save']


# ---------------------------------------------------------------------------
# 审计 / 日志
# ---------------------------------------------------------------------------


def audit(kind: str, openid, detail: str = '', **meta) -> None:
    """记一条审计日志（绝不抛异常；写不进去只留一行 warning）。"""
    try:
        from . import audit as audit_module
        audit_module.log(kind, actor=_uid(openid), detail=detail, **meta)
    except Exception as error:
        runtime.log.warning(f'写审计日志失败（{kind} / {openid}）：{error}')


def audit_draw_without_lease(openid, gained, *, revision=None) -> None:
    """「客户端说抽到了卡，但没有有效租约」：忽略增量 + 记一条 ``draw_without_lease``。"""
    cards = list(gained or [])[:AUDIT_CARDS_LIMIT]
    detail = json.dumps({'cards': cards, 'count': len(gained or []),
                         'revision': revision, 'action': 'ignored'},
                        ensure_ascii=False)
    audit('draw_without_lease', openid, detail=detail, count=len(gained or []))
    try:
        runtime.log.warning(
            f'无租约的抽卡写回已忽略（{_uid(openid)}）：疑似改本地数据加了 '
            f'{len(gained or [])} 张卡（{", ".join(cards[:5])}{"…" if len(cards) > 5 else ""}）')
    except Exception:      # pragma: no cover - 连日志都坏了也不能抛
        pass


def audit_fallback(openid, reason: str, *, pack: str = '', gained=None) -> None:
    """「带租约但服务端判不了」：前世 / 同名包走宽容路径时留痕，便于事后排查。"""
    detail = json.dumps({'reason': reason, 'pack': pack,
                         'cards': list(gained or [])[:AUDIT_CARDS_LIMIT],
                         'count': len(gained or [])}, ensure_ascii=False)
    audit('draw_unverifiable', openid, detail=detail, reason=reason, pack=pack)
    try:
        runtime.log.warning(f'租约无法回放，按有界接受处理（{_uid(openid)}）：'
                            f'reason={reason} pack={pack}')
    except Exception:      # pragma: no cover
        pass


def cosmetic_text(cosmetic: dict) -> str:
    """把 cosmetic 报告拼成一句中文（日志 / 调试用）。"""
    if not isinstance(cosmetic, dict):
        return ''
    parts = []
    applied = cosmetic.get('applied') or []
    dropped = cosmetic.get('dropped') or []
    if applied:
        parts.append('采纳 ' + '/'.join(str(item) for item in applied[:8]))
    if dropped:
        parts.append('剔除 ' + '/'.join(str(item) for item in dropped[:8]))
    return '；'.join(parts)
