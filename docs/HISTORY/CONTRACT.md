# 移植契约（Python ↔ 原版 JS）

> **历史文档，最新请见 [FEATURES.md](../FEATURES.md) / [ARCHITECTURE.md](../ARCHITECTURE.md) / [DEPLOY.md](../DEPLOY.md)。**
> 本文是移植期约定，人物/存档契约（§2）与编码约定（§4）**仍然有效**，但下列三处已与本仓库现状不符：
>
> 1. **路径**：文中 `/home/dsh/100cards/analysis/game_original.js`、`/home/dsh/100cards/dev/tools/`
>    是开发机上的绝对路径。仓库里对应的校验脚本在 **`tools/`**（`ref_harness.mjs` 顶部的 `SRC`
>    常量需指向你本机的原版 `game_original.js`）。
> 2. **浮点约定**（§4 第 4 条）：文中「`Math.log/exp` 用 `math.log/math.exp`」已被推翻。
>    浏览器走的是 V8 的 fdlibm 版本，与 glibc 会差 1~2 ULP，因此 `game/attributes.py` 与
>    `game/level.py` 各自搬了一份 V8 版 `fd_exp/fd_log/fd_log10/fd_pow`，现在才是 0 ULP 一致。
> 3. **模块状态**（§1、§3）：当时「未完成」的模块全部已落地并通过验收，分工表只记录了并行开发期
>    的负责人，不再是维护边界；现行职责表见 [ARCHITECTURE.md](../ARCHITECTURE.md)。

所有 Python 模块都在 `plugins/bcards100/` 下。**原版源码**：`/home/dsh/100cards/analysis/game_original.js`
（已从 `original/index.html` 抽出，行号可直接用 `sed -n 'A,Bp'` 读）。
**数据**：`plugins/bcards100/packdata/*.json`（从原版 JS 运行时导出，已是最终结构）。

## 0. 黄金基准（必须用它验收，不要靠"看起来对"）

`/home/dsh/100cards/dev/tools/ref_harness.mjs` 用 Node 加载原版引擎（DOM 全 stub），
以 stdin/stdout JSON 行协议提供真值：

```bash
cd /home/dsh/100cards/dev/tools
printf '%s\n' '{"cmd":"snapshot","args":[1,240]}' '{"cmd":"scene","args":[1,240]}' | node ref_harness.mjs --serve
```

可用 cmd：

| cmd | args | 返回 |
| --- | --- | --- |
| `info` | – | 导出统计 / 缺失符号 |
| `identity` | `[id]` | `identityOf(id)` 全字段 |
| `snapshot` | `[id, age]` | `snapshot(identityOf(id), age)`：含 name/role/year/attributes/tags/wish/score/tier/nation/era |
| `batch` | `[[id,age],…]` | 批量 snapshot |
| `scene` | `[id, age]` | `{sha, hex}`：84×44 RGBA 的 sha256 与 hex（`pxBuild`+`pxPaint(t=0)`） |
| `figure` / `culture` | `[id, age]` | 人物模板 / 文化键 |
| `rngseq` | `[id, salt, n]` | `randomFor(id,salt)` 前 n 个值 |
| `dump` | `[NAME]` | 任意全局数据表（JSON） |
| `abilities` / `rarities` / `attributes` / `packs` / `birthperiods` | – | 数据表 |
| `people` | – | 1982 行名人原始行 |

**注意**：`snapshot` 里 `age` 单位是**月**（0…maxAge），`birth/year` 是年。

## 1. 已完成并验收

- `game/rng.py`：`random_for(id, salt)` / `pick` / `weighted`，与 `rngseq` 逐位一致。
- `game/data.py`：`packdata/*.json` 的加载器。

## 2. 人物（person）字典契约

`game/identity.py` 产出的 `identity`：

```python
{
 'id': int, 'name': str, 'birth': int, 'month': int, 'birthMonth': int,
 'maxAge': int, 'life': int|None, 'region': str, 'place': str, 'female': bool,
 'profile': str, 'birthPeriod': int,
 'historical': None | {'category','categoryIndex','title','originalName','qid','country',
                       'birthDetail','birthDay','deathDetail','looksEstimate','happyEstimate',
                       'occupation','tags','attributeTags'},
}
```

`snapshot(identity, age)` 产出的 `person`（= 原版 `snapshot()`，插件与渲染层都用它）：

```python
{
 'id','age','name','birth','month','birthMonth','maxAge','life','region','place','female',
 'profile','birthPeriod','historical',            # 同 identity
 'nation','era','year','remaining','role',
 'wish': str|None, 'wishKind': str|None, 'wishId': int,
 'attributes': [{'name','rank','score','tier'}, …6],
 'tags': [{'i': int, 'name': str, 'rank': int, 'tier': int}, …],
 'x': float, 'score': int, 'tier': int, 'art': str,
}
```

字段名/单位与原版一致（`rank` 是 1..1e11 的分位排名，越小越强；`tier` 0..4 = N/R/SR/SSR/UR）。

## 3. 模块分工（不要越界改别人的文件）

| 模块 | 负责人 | 内容 | 验收 |
| --- | --- | --- | --- |
| `game/identity.py` | 主控 | `base_identity_of` / `historical_identity` / `snapshot` 编排 | `identity` 全字段一致 |
| `game/abilities.py` | S2 | `ABILITY_INDEX_BY_NAME`、`curated_talents`、`famous_talents`、`ability_ranks`、`abilities()`、`career_talent`、`trait_floor` 等 | snapshot 的 `tags` 完全一致 |
| `game/attributes.py` | S2 | `natural_rank_at`、`rank_for_score`、`score_for_rank`、`aptitude_for`、`attributes_for`、`historical_attributes`、`card_x`、`score_for_x`、`tier_for_x`、`lifespan_*` | snapshot 的 `attributes`/`score`/`tier` 完全一致 |
| `game/wishes.py` | S3 | `wish_for`、`pick_wish`、`available_wish`、`apply_wish`、`famous_wish` | snapshot 的 `wish`/`wishKind`/`wishId` 完全一致 |
| `render/px_scene.py` | S1 | `build_scene(person) -> bytearray(84*44*4)`（= `pxBuild`）+ `paint(scene, t)`（= `pxPaint`） | `scene` 的 sha256 一致 |
| `render/card_image.py`, `render/share_card.py` | 主控 | Pillow 合成卡面 | 目视 + 常数对照 |
| `game/packs.py` 等 | 后续 | 抽卡/市场/等级/奖杯/礼物/存档 | 规则表 |

## 4. 编码约定

- 只依赖标准库（渲染层可用 Pillow）。不 print 调试信息，用 `logging` 或测试断言。
- 中文注释，函数名 `snake_case`，保留原版字段名（camelCase）在字典里。
- 数值一致性优先：**不要"优化"公式**，`Math.imul/>>>/|0` 用 `game.rng` 里的工具，
  `BigInt` 用 Python 原生 int。
  ~~`Math.log/exp` 用 `math.log/math.exp`~~ → **已推翻**：必须用 `game/attributes.py` 里的
  `fd_exp/fd_log/fd_log10/fd_pow`（V8 fdlibm 移植），`game/level.py` 同理，否则会差 1~2 ULP。
- 与原版逐字一致：随机调用**顺序和次数**必须相同（多一次 `rng()` 就全错）。
- 每个模块自带 `tests/test_<模块>.py`（pytest，可用 `python -m pytest` 跑）。

## 5. 验证脚本样例

```python
import json, subprocess
def ref(cmd, *args):
    p = subprocess.run(['node', 'ref_harness.mjs', '--serve'],
                       cwd='/home/dsh/100cards/dev/tools',
                       input=json.dumps({'cmd': cmd, 'args': list(args)}) + '\n',
                       capture_output=True, text=True)
    return json.loads(p.stdout.strip().splitlines()[-1])
```
（批量校验时建议一次进程跑多条，避免重复启动 Node。）
