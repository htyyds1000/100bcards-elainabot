"""网页存档托管：服务端 sqlite 是唯一权威来源，网页的 localStorage 只是镜像。

为什么需要 revision
-------------------
同一份存档会被两个客户端读写：网页（原版 JS 每 500ms 回写一次）和机器人
（``/抽卡`` 等指令直接写 :mod:`game.store`）。为了不让"网页上开着旧页面"的
一次回写悄悄盖掉机器人刚抽到的卡，``POST /state`` 必须带上**上次读到的
revision**，服务端做乐观锁：

* 带对了 → 写库前再做一遍 **S2 的增量校验**（:mod:`game.validate`：
  服务端账本 ``game.ledger`` 做上限、派生字段服务端重算），校验不过时按
  ``security.strict`` 决定"写修正后的存档"还是"拒绝并回权威存档"；
  通过后写回并 ``revision + 1``；
* 带错了（或 strict 下校验不过）→ 返回 ``(False, 最新存档)``，由 ``handlers/web.py``
  变成 409，bridge 收到 409 就用服务端的最新存档覆盖本地并刷新页面。

revision 存在存档库自己的 ``meta`` 表里（键 = ``web_revision:<openid>``），
因此和存档同库同事务域，不需要第二份数据。

对外 API::

    get_state(openid) -> {'save': dict, 'revision': int}
    put_authority(openid, save, revision, lease=None) -> dict
        **网页 ``POST /state`` 的唯一入口**（S3 服务端权威合并，见 :mod:`game.authority`）：
        派生字段一律以服务端为准，客户端只能改装饰项；带租约时按回放结果结算抽卡。
    put_state(openid, save, revision) -> (ok, 冲突时的最新存档 or None)
        旧的"校验 + 钳制"写回。**保留给测试 / 降级路径**：HTTP 入口已改走
        :func:`put_authority`，所以它不再是任何客户端能直接触达的写入口。
"""

from __future__ import annotations

import contextlib
import time

from .. import runtime
from . import store

try:  # 存档 schema 模块（与 store 共用同一份规则）
    from . import save as save_schema  # type: ignore
except ImportError:  # pragma: no cover - 视并行开发进度而定
    save_schema = None

#: meta 表里 revision 的键前缀
REVISION_KEY = 'web_revision:'
#: 没有记录时的起始 revision
FIRST_REVISION = 0


def _now_ms() -> int:
    return int(time.time() * 1000)


def _uid(openid) -> str:
    """和 ``store`` 保持一致的 ID 规范化，避免写出两行"同一个人"。"""
    return str(openid or '').strip() or 'unknown'


@contextlib.contextmanager
def _locked_conn():
    """拿存档库连接并串行化（复用 store 的连接与锁，保持同库同事务域）。

    ``store`` 没有公开 meta 读写接口，但它的连接对象本身是"同库入口"，
    这里只在锁内做单条 SELECT/UPDATE，不改 store 的任何行为。
    """
    holder = store.get_store()
    lock = getattr(holder, '_lock', None)
    getter = getattr(holder, '_db', None)
    if getter is None:  # 极端情况：store 实现变了，退化到重新取一次仓库
        raise RuntimeError('存档库不可用：store 缺少连接入口')
    if lock is None:
        yield getter()
        return
    with lock:
        yield getter()


def _read_revision(openid: str) -> int:
    try:
        with _locked_conn() as conn:
            row = conn.execute(
                'SELECT value FROM meta WHERE key=?', (REVISION_KEY + openid,)
            ).fetchone()
    except Exception as error:  # 存档库异常也不能让网页端直接 500 裸栈
        runtime.log.warning(f'读取 revision 失败（{openid}）: {error}')
        return FIRST_REVISION
    if row is None:
        return FIRST_REVISION
    try:
        return max(FIRST_REVISION, int(row[0]))
    except (TypeError, ValueError):
        return FIRST_REVISION


def _write_revision(openid: str, revision: int) -> None:
    with _locked_conn() as conn:
        conn.execute(
            'INSERT INTO meta(key, value) VALUES(?, ?) '
            'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
            (REVISION_KEY + openid, str(int(revision))),
        )
        conn.commit()


def _normalize(save) -> dict:
    """按存档 schema 清洗提交上来的存档（非法字段一律丢弃，永不抛错）。"""
    if save_schema is not None and hasattr(save_schema, 'normalize'):
        try:
            result = save_schema.normalize(save)
            if isinstance(result, dict):
                return result
        except Exception as error:
            runtime.log.warning(f'game.save.normalize() 失败，改用 store 的规则: {error}')
    return save if isinstance(save, dict) else {}


def get_state(openid) -> dict:
    """取某人的存档 + 当前 revision（存档不存在时 store 会建一份新档）。"""
    key = _uid(openid)
    with store.with_lock(key):
        save = store.get_save(key)
        return {'save': save, 'revision': _read_revision(key)}


# ---------------------------------------------------------------------------
# S2：上传存档的增量校验（实现在 game/validate.py，这里只负责"出错也不能连累存档"）
# ---------------------------------------------------------------------------


def _validate(key: str, incoming: dict, authoritative: dict) -> dict:
    """跑一遍 :func:`game.validate.validate_upload`；任何内部异常都退化成"原样放行"。"""
    try:
        from . import validate as validate_module
        outcome = validate_module.validate_upload(key, incoming, authoritative)
        if isinstance(outcome, dict) and isinstance(outcome.get('save'), dict):
            # 宽松模式（默认 security.strict=false）：只记录违规，**绝不修改存档**。
            # 校验规则仍在打磨期，宁可放过也不能误删玩家合法抽到的卡/包。
            try:
                strict = bool(runtime.config_get('security.strict', False))
            except Exception:
                strict = False
            if not strict and outcome.get('violations'):
                runtime.log.warning(
                    f'存档校验发现异常但未修正（strict=false）：{key} '
                    f'{_violation_text(outcome.get("violations"))}'
                )
                return {'ok': True, 'reason': None, 'save': incoming,
                        'violations': outcome.get('violations') or []}
            return outcome
        runtime.log.warning(f'存档校验返回了意外的结果（{key}），本次按原样放行')
    except Exception as error:
        runtime.log.warning(f'存档校验异常（{key}），本次按原样放行：{error}')
    return {'ok': True, 'reason': None, 'save': incoming, 'violations': []}


def _violation_text(violations) -> str:
    """把 violations 拼成一句中文说明（日志用）。"""
    try:
        from . import validate as validate_module
        return validate_module.violation_text(violations)
    except Exception:
        return str(violations)[:200]


def _clamp(key: str, incoming: dict, authoritative: dict) -> dict:
    """对"绝不可能是合法"的增量做硬钳制（实现在 ``game/clamp.py``）。

    与 :func:`_validate` 的分工：``_validate`` 是**完整**校验，宽松模式下只记
    warning、原样放行；这里的几条规则（卡包增量 / ``market.claimed`` /
    ``goldClaimLevel`` / ``baseAt``）**strict 与宽松两种模式都执行** —— strict 模式
    本来就会拒绝非法存档，这层只是兜底；宽松模式下它是"网页端改 localStorage
    白拿卡包"的唯一一道闸。

    任何异常都退化成"原样写回"，绝不能因为钳制 bug 卡死玩家的存档。
    """
    try:
        from . import clamp as clamp_module
        fixed, actions = clamp_module.clamp_illegal(key, incoming, authoritative)
        if isinstance(fixed, dict):
            return fixed
        runtime.log.warning(f'存档钳制返回了意外的结果（{key}），本次按原样写回')
    except Exception as error:
        runtime.log.warning(f'存档钳制异常（{key}），本次按原样写回：{error}')
    return incoming


def _snapshot_baseline(key: str, save: dict) -> None:
    """把刚被接受的存档记成账本基线（S2 的下一次校验从这里切时间点）。"""
    try:
        from . import ledger
        # 基线时间点取"当前秒 + 1"：账本的时间戳是**秒级**的，若直接把这一秒当作
        # 基线，那么"同一秒内记的账"（发放 → 立刻上传，线上很常见）会被下一次上传
        # 再算一遍（``grants_since`` 是 ``ts >= since`` 的闭区间），于是同一份作弊档
        # 在那一秒里连传几次能一次次多拿到发放量。往后推一秒正好切掉这一秒：
        # 这一秒里的发放要么已经体现在刚接受的存档里（delta ≤ 0），要么本来就没进
        # 存档（delta 还是 0），所以**不会误伤**任何合法增量。
        ledger.snapshot_baseline(key, save, ts=int(time.time()) + 1)
    except Exception as error:
        runtime.log.warning(f'写账本基线失败（{key}）：{error}')


def put_state(openid, save, revision) -> tuple[bool, dict | None]:
    """带乐观锁地写回存档（写库前先做 S2 的增量校验）。

    返回 ``(True, None)`` 表示写成功（revision 已 +1）；
    返回 ``(False, 最新存档)`` 表示拒绝写库，调用方应回 409 —— 两种情况：
    revision 对不上（乐观锁），或 ``security.strict=true`` 下存档增量非法。
    """
    key = _uid(openid)
    try:
        want = int(revision)
    except (TypeError, ValueError):
        raise ValueError('revision 必须是整数')
    with store.with_lock(key):
        current = _read_revision(key)
        if want != current:
            return False, store.get_save(key)
        normalized = _normalize(save)
        if not isinstance(normalized, dict):
            normalized = {}
        # ---- S2：服务端账本 + 派生字段重算的增量校验 ----
        authoritative = store.get_save(key)
        outcome = _validate(key, normalized, authoritative)
        if not outcome.get('ok'):
            # strict 模式：有 violation 就拒绝写库，把权威存档交回 HTTP 层（→ 409）
            runtime.log.warning(
                f'拒绝非法存档写回（{key}）：{outcome.get("reason")} / '
                f'{_violation_text(outcome.get("violations"))}'
            )
            return False, authoritative
        corrected = outcome.get('save')
        if not isinstance(corrected, dict):
            corrected = normalized
        # ---- B 方案硬钳制：只削"绝不可能是合法"的增量（strict / 宽松都执行）----
        corrected = _clamp(key, corrected, authoritative)
        corrected['updatedAt'] = _now_ms()  # 落库时间以服务端为准
        store.put_save(key, corrected)
        _write_revision(key, current + 1)
        _snapshot_baseline(key, corrected)
        return True, None


# ---------------------------------------------------------------------------
# S3：服务端权威写回（``POST /state`` 的唯一入口）
#
# 与 :func:`put_state` 的分工：
#   * :func:`put_authority` —— 线上入口。派生字段（卡/包/等级/奖池/市场/奖杯…）
#     **一律取服务端**，客户端只能改装饰项；抽卡必须带租约，服务端按 seed 回放结算。
#   * :func:`put_state` —— 旧的"校验 + 钳制"路径，只留给测试与降级（没有 HTTP 入口
#     能直接触达它，所以它不再是一条作弊通道）。
# ---------------------------------------------------------------------------


def require_lease_for_draw() -> bool:
    """``security.require_lease_for_draw``：抽卡不带租约是否直接不认（默认 **true**）。"""
    try:
        return bool(runtime.config_get('security.require_lease_for_draw', True))
    except Exception:
        return True


def strict_mode() -> bool:
    """``security.strict``：true 时连"有界接受"也会被拒绝（只留权威存档）。"""
    try:
        return bool(runtime.config_get('security.strict', False))
    except Exception:
        return False


def _keep_server_keys(corrected: dict, authoritative: dict) -> dict:
    """兜底：有界接受的存档里**绝不能缺少服务端已有的卡**（宁可多留也不能删）。

    卡片顺序保持客户端给的那份（原版"最近 99 张"的名字去重依赖顺序），
    服务端独有的卡按原顺序补在末尾。
    """
    try:
        from . import authority
        server_keys = authority._keys_of(authoritative)
    except Exception:      # pragma: no cover - authority 缺失时退化处理
        server_keys = [key for key in (authoritative.get('keys') or [])
                       if isinstance(key, str)]
    current = corrected.get('keys')
    if not isinstance(current, list):
        corrected['keys'] = list(server_keys)
        return corrected
    present = {key for key in current if isinstance(key, str)}
    missing = [key for key in server_keys if key not in present]
    if missing:
        corrected['keys'] = list(current) + missing
    return corrected


def _legacy_merge(key: str, incoming: dict, authoritative: dict) -> dict | None:
    """有界接受（S2 的"校验 + 钳制"）：判不了的时候用它兜底，绝不删玩家的合法卡。

    返回修正后的存档；``security.strict=true`` 且校验不过时返回 ``None``（调用方拒绝）。
    """
    normalized = _normalize(incoming)
    if not isinstance(normalized, dict):
        normalized = {}
    outcome = _validate(key, normalized, authoritative)
    if not outcome.get('ok'):
        return None
    corrected = outcome.get('save')
    if not isinstance(corrected, dict):
        corrected = normalized
    corrected = _clamp(key, corrected, authoritative)
    if not isinstance(corrected, dict):        # pragma: no cover - _clamp 已保证 dict
        corrected = normalized
    return _keep_server_keys(corrected, authoritative)


def put_authority(openid, save, revision, lease=None) -> dict:
    """服务端权威写回：返回 ``{'ok', 'save', 'revision', 'mode', 'reason', ...}``。

    流程（全部在同一个用户锁里，避免和机器人的写入打架）::

        1. 乐观锁：revision 对不上 → ok=False / reason='conflict' + 最新存档；
        2. 服务端权威合并：:func:`game.authority.plan_upload`
           （带租约 → 按 seed 回放开包；不带租约 → 派生字段取服务端原值）；
        3. 判不了的包（前世 / 同名 / 反推不出包）→ 退回"校验 + 钳制"的有界接受，
           绝不因为"服务端不会算"就删掉玩家真抽到的卡；
        4. 落库 + ``revision + 1`` + 写账本基线，把**服务端最终存档**回给调用方
           （前端拿它覆盖 localStorage，客户端从此只是显示缓存）。
    """
    key = _uid(openid)
    try:
        want = int(revision)
    except (TypeError, ValueError):
        raise ValueError('revision 必须是整数')
    from . import authority
    with store.with_lock(key):
        current = _read_revision(key)
        authoritative = store.get_save(key)
        if want != current:
            # 乐观锁：客户端拿着旧存档来的，回服务端最新一份（HTTP 层转 409）
            return {'ok': False, 'reason': 'conflict', 'save': authoritative,
                    'revision': current, 'mode': 'conflict', 'ignored': [],
                    'cosmetic': {'applied': [], 'dropped': []}}
        incoming = save if isinstance(save, dict) else {}
        try:
            plan = authority.plan_upload(key, incoming, authoritative, lease=lease)
        except Exception as error:      # 合并自己坏了：服务端那份永远是安全的
            runtime.log.warning(f'权威合并失败，按服务端原样处理（{key}）：{error}')
            plan = {'save': authoritative, 'mode': 'bare', 'reason': 'error',
                    'pack': '', 'cards': [], 'gained': [], 'ignored': [],
                    'cosmetic': {'applied': [], 'dropped': []}, 'needs_legacy': False,
                    'mismatch': None}
        merged = plan.get('save')
        if not isinstance(merged, dict):
            merged = authoritative
        mode = str(plan.get('mode') or 'bare')
        gained = [str(item) for item in (plan.get('gained') or [])]
        if plan.get('mismatch'):
            # 客户端说抽到的卡 ≠ 服务端回放出来的卡：留一条 draw_replay_mismatch
            # （默认以回放为准；``security.replay_mismatch=bounded`` 时已退回有界接受）
            authority.audit_replay_mismatch(key, plan.get('mismatch') or {},
                                            pack=str(plan.get('pack') or ''))
        require_lease = require_lease_for_draw()
        # ---- 判不了的包：有界接受（宁可放过，也不删玩家的卡）----
        if plan.get('needs_legacy') and lease:
            authority.audit_fallback(key, str(plan.get('reason') or 'no_pack'),
                                     pack=str(plan.get('pack') or ''), gained=gained)
            legacy = _legacy_merge(key, incoming, authoritative)
            if legacy is None:          # strict 模式：只留权威存档
                runtime.log.warning(f'判不了的开包在 strict 模式被拒绝（{key}）')
                return {'ok': False, 'reason': 'unverifiable',
                        'save': authoritative, 'revision': current, 'mode': 'strict',
                        'ignored': gained,
                        'cosmetic': plan.get('cosmetic') or {}}
            merged, mode = legacy, 'legacy'
        elif not require_lease and mode != 'lease':
            # 调试口径（security.require_lease_for_draw=false）：退回有界接受，
            # 只记日志、不硬性丢弃 —— 上线观察期 / 应急回滚用。
            # （带回放结果的写回仍然按回放结算：那是**更强**的验证，没必要退让。）
            legacy = _legacy_merge(key, incoming, authoritative)
            if legacy is not None:
                merged, mode = legacy, 'legacy-debug'
            if gained:
                authority.audit('draw_without_lease', key,
                                detail=(f'require_lease_for_draw=false，有界接受 {len(gained)} 张卡'),
                                count=len(gained), action='accepted-bounded')
        elif gained:
            # 默认口径：没有租约就说"抽到了卡" = 改本地数据，一律不认 + 审计
            authority.audit_draw_without_lease(key, gained, revision=want)
        # ---- 落库 ----
        final = _normalize(merged)
        if not isinstance(final, dict):     # pragma: no cover
            final = merged
        final['updatedAt'] = _now_ms()      # 落库时间以服务端为准
        saved = store.put_save(key, final)
        _write_revision(key, current + 1)
        _snapshot_baseline(key, saved)
        merged_keys = saved.get('keys')
        kept = {key for key in merged_keys if isinstance(key, str)} \
            if isinstance(merged_keys, list) else set()
        ignored = [card for card in gained if card not in kept]
        cosmetic = plan.get('cosmetic') if isinstance(plan.get('cosmetic'), dict) else {}
        if cosmetic.get('applied') or cosmetic.get('dropped'):
            runtime.log.info(f'存档 cosmetic 合并（{key}）：{authority.cosmetic_text(cosmetic)}')
        return {'ok': True, 'reason': None, 'save': saved, 'revision': current + 1,
                'mode': mode, 'lease_reason': plan.get('reason') or 'ok',
                'pack': plan.get('pack') or '', 'cards': plan.get('cards') or [],
                'ignored': ignored, 'cosmetic': cosmetic}


def peek_revision(openid) -> int:
    """只读当前 revision（测试/排查用）。"""
    return _read_revision(_uid(openid))
