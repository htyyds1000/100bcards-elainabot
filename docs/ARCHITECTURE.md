# 技术架构

面向**维护者**：每个文件干什么、数据怎么从「一个数字 id」变成「一条 Markdown 消息」、
精度是怎么验收的、校验脚本怎么跑。玩法规则看 [FEATURES.md](FEATURES.md)，装环境看 [DEPLOY.md](DEPLOY.md)。

---

## 1. 分层与依赖方向

```
handlers/            指令与按钮（只做「事件 → 调用 → 回复」）
   ↓  只调用 api.xxx()
game/api.py          玩法门面：降级、存档读写、返回值统一
   ↓
game/*               纯函数玩法引擎（packs/market/gift/level/trophy/wishes/…）
render/*             纯函数渲染（px_scene → card_image → PNG）
   ↓
packdata/*.json      原版运行时导出的数据表（无逻辑）
assets/fonts/        原版内嵌字体子集
```

三条硬性约定：

1. **handler 永远不 import 具体玩法模块**，只走 `game/api.py`。玩法模块缺失时 `api` 返回
   `{'ok': False, 'reason': 'pending'}`，插件照常加载、照常出图（这是「降级设计」，见 §7）。
2. **玩法模块里没有任何 I/O**：没有 sqlite、没有文件、没有网络，全部是
   `save(dict) → 新 save(dict)` 的纯函数。持久化只在 `game/store.py` 与 `game/api.py`。
3. **渲染全是同步函数**：Pillow 是 CPU 活，调用方一律 `asyncio.to_thread` 包一层，
   事件循环里不做同步 I/O。

---

## 2. 目录与模块职责

> 下面的表对应本仓库当前版本的代码。新增文件时请顺手补一行——这张表是维护者的唯一入口，
> 缺了它就没人知道那个文件该不该动。

### 2.1 入口与基础设施

| 文件 | 职责 |
| --- | --- |
| `main.py` | 插件入口：`__plugin_meta__`、生成配置、预热数据/字体/首卡、**清理热重载残留的子模块缓存**、显式导入 `handlers`、注册 Web 页面、`on_load`/`on_unload`、每 600 秒修剪图片缓存 |
| `runtime.py` | 运行时适配层：`ctx()`（框架内用 `PluginContext`，框架外退化成插件自带的 `data/`）、`config()`（默认值+用户配置深合并、3 秒缓存、中文字段注释）、`log`、`data_dir()`/`data_path()`/`resource_path()` |
| `requirements.txt` | 只有 `Pillow>=10`（numpy 是可选项，默认注释掉） |
| `assets/fonts/` | `archive400.otf` / `archive750.otf`：原版网页内嵌 Archive 字体子集（woff→otf 转换），卡面汉字与网页逐字形一致 |
| `assets/panel.html` | 框架面板里的预览页前端 |
| `packdata/*.json` | 53 份数据表，全部由 Node 侧 `tools/dump_data.mjs` 从原版 JS **运行时**导出（不是手抄）：`people.json`（1982 行名人）、`abilities.json`（220 项天赋）、`wish_catalog.json`（6532 条愿望）、`wish_groups.json`（219 组）、`packs.json`（89 种卡包）、`rarities.json`、`attributes.json`、`px_*.json`（像素素材）等 |
| `tests/` | 插件自带精简测试（runtime/store/commands/render_service/degraded/web_panel） |
| `tools/dev_run.py` | 无 QQ 环境自测：假 event 跑指令/按钮，图片落 `data/dev_out/*.png`，断言「图片 > 20KB」 |

### 2.2 `game/`：玩法引擎（纯函数）

| 文件 | 一句话职责 |
| --- | --- |
| `data.py` | `packdata/*.json` 的加载器（`lru_cache`，进程内只解析一次），把表暴露成模块级常量 |
| `rng.py` | 原版确定性 PRNG：`random_for(id, salt)`、`pick`、`weighted`，以及 `to_i32`/`to_u32`/`imul` 等 JS 32 位语义工具 |
| `identity.py` | `base_identity_of(id)`（普通人）/ `historical_identity(row)`（名人）/ `snapshot(identity, age)`：**id → identity → person** 的编排，`age` 单位是月 |
| `attributes.py` | 排行/分数/稀有度/资质/六维引擎：`natural_rank_at`、`score_for_rank`、`rank_for_score`、`aptitude_for`、`attributes_for`、`historical_attributes`、`card_x`/`score_for_x`/`tier_for_x`，以及 V8 版 `fd_exp/fd_log/fd_pow`（fdlibm 移植，保证逐位一致） |
| `abilities.py` | 天赋引擎：220 项天赋的 `min_age`/`multiplier`/`offset` 复现、`curated_talents`、`career_talent`、`famous_talents`、`trait_floor`、名气/职业上下文 |
| `wishes.py` | 愿望引擎：219 组 / 6532 条文本的选择逻辑（分组、可用性、历史去重、名人愿望、阶段变体），`apply_wish` 把愿望写回 person |
| `places.py` | 国家/时代标签：`nation_of`、`origin_of`、`era_for`（国籍别名、时间线表） |
| `packs.py` | 抽卡体系：卡包定义、`roll_card_tier`、名人池、剧情保底（drama）、`validKey`/`readPity`/`readUrPity`、筛选包、`draw_person`/`open_pack`（1:1 移植，随机调用顺序严格照抄） |
| `market.py` | 市场货架：`SHELF_INTERVAL=15min`、每 slot 6 报价（权重 30/12/6/2）、`claim_offer`/`claim_base`(5min,×5)/`claim_gold`（等级里程碑） |
| `gift.py` | 礼物码编解码：25 位 base32 = 125 bit（61 bit 证明 + 61 bit 密文 + 3 bit 版本），16 轮 Feistel，改一位即失效 |
| `level.py` | 等级：`LEVEL_CELLS=10`、`LEVEL_CHARGE=[1,2,5,10,50]`、`level_weights(lv)`（含 V8 `pow/exp/expm1` 复刻，1~200 级逐个浮点相等）、`apply_exp` |
| `trophy.py` | 奖杯：47 条轨道数据 + `stats_of(save)` + `trophies(save)`（达档判定、退休轨道裁剪、total 轨道最后追加） |
| `collection.py` | 图鉴与收藏统计：`save_keys`、`collect_indexes`（收藏序号 = `keys` 位置，1 起）、`binder`（分页/筛选/排序）、`tier_counts` |
| `save.py` | 存档 schema：`fresh_save` / `normalize`（= 原版 `load()` 的全套纠错，永不抛错）/ `export_save` / `import_save` |
| `store.py` | 持久化：纯标准库 sqlite3（`data/saves.db`），一用户一行 + `meta` 表；`with_lock(user_id)` 保证同一用户「读—改—写」串行 |
| `api.py` | **玩法门面**：`module()` 惰性导入 + 降级、`open_pack`/`get_market`/`claim_*`/`list_packs`/`set_current_pack`/`binder`/`trophies`/`level_info`/`profile`/`share_code`/`claim_gift`/`find_card`/`export_text`/`import_text`/`reset`/`prewarm`/`module_ready`；返回值统一 `{'ok','reason','detail','degraded',…}` |

### 2.3 `render/`：渲染（纯函数，Pillow）

| 文件 | 一句话职责 |
| --- | --- |
| `px_scene.py` | 原版像素场景 `pxBuild`/`pxPaint` 的逐行移植：`build_scene(person)` → 84×44 RGBA + 动画闭包；`paint(scene, t)` → 像素；`figure`/`culture`。与原版**位图逐字节一致** |
| `fonts.py` | 字体：CJK 走 Archive，拉丁/数字走 DejaVu 等回退字体，`split_runs` 做中英混排切分 |
| `draw.py` | Pillow 绘图原语：线性渐变（有 numpy 走向量化，无 numpy 走 64×64 采样放大，**无递归**）、斜纹、圆角、阴影文字、带字距的文本 |
| `card_image.py` | 卡牌面板（原版 `.card` 的 CSS 排版复刻）：卡纸底 → 头像窗 49cqi → 铭牌（`NO.` 编号 + 名次）→ 名字行/分数 → 出生与年代 → 三段寿命 + 进度条 → 愿望 → 六维雷达 → 天赋胶囊 → 收藏序号。设计基准 340px，`k = 宽度/340` 等比放大 |
| `share_card.py` | 分享卡（原版 `giftPicture` 移植，600×800）：稀有度渐变 + 斜纹 + 像素头像放大 6 倍 + 名字 + `稀有度 · 分数` + 12×12 位码 + 25 位礼物码 |
| `pack_image.py` | 卡包图（原版 canvas2D `paintEarth/paintSpace/paintFoil/paintLabel…` 的逐函数移植，逻辑画布 104×150）。内部自带一个极小 Canvas2D 语义层（仿射/路径/渐变/文字/裁剪/阴影） |
| `service.py` | 渲染服务：`render_card_png` / `render_share_png` / `render_pack_png` / `render_notice_png`（提示图）/ `render_tiles_png`（卡包缩略网格）/ `render_binder_png` / `render_market_png`；两级缓存（内存 LRU + `data/cache/` 磁盘 LRU，上限 `render.cache_mb`）；`prewarm`/`cache_stats`/`clear_expired`；界面字体解析（`BCARDS100_UI_FONT`）与 emoji 过滤 |

### 2.4 `handlers/`：接入

| 文件 | 一句话职责 |
| --- | --- |
| `__init__.py` | 按「底层 → 上层」显式导入所有注册项：`buttons, texts → commands → share → interactions → web`（导入即完成 `@handler` 注册） |
| `texts.py` | 所有面向用户的文案与文本排版（`card_line`/`card_table`/`market_lines`/`trophy_lines`/`level_lines`/`my_lines`/`settings_lines`/`card_meta`），改文案只改这里 |
| `buttons.py` | 键盘工厂：`main_menu`/`draw_menu`/`pack_menu`/`market_menu`/`binder_menu`/`level_menu`/`trophy_menu`/`my_menu`/`card_menu`/`help_menu`/`settings_menu`/`gift_menu`，全部经 `fit_keyboard()` 收敛到 **≤5 行 × ≤5 列**；`PACK_PER_PAGE=6`、`BINDER_PER_PAGE=8`；按钮 `data` 统一前缀 `bc:` |
| `commands.py` | 11 条中文指令 + 全部动作函数（`act_draw`/`act_packs`/`act_market`/`act_binder`/`act_trophies`/`act_level`/`act_my`/`act_find`/`act_share`/`act_gift`/`act_export`/`act_import`/`act_help`/`act_settings`/`act_reset`…）；`_run`（线程池 + 120 秒超时）、`_send`（图片 + 文本 + 键盘）、`_guard`（总开关/超时/异常）、`is_owner` |
| `share.py` | 4 条「轻」指令（礼物/分享/导出/导入）；用函数内惰性导入 `commands` 避免与 `__init__` 循环导入 |
| `interactions.py` | 按钮回调总入口：`@handler(r'^bc:', event_types=[INTERACTION_CREATE], priority=20)`，先 `set_callback_code(0)` 应答，再按 `bc:<动作>[:参数]` 分发到 `commands` 里**同一批**动作函数 |
| `web.py` | Web 预览页与接口：`register_page(key='bcards100')`、`GET /api/ext/bcards100/preview`（PNG / JSON / 批量随机）、`GET /api/ext/bcards100/status` |

---

## 3. 数据流：从 id 到一条消息

### 3.1 生成链路

```
id (int, 1 … 1e11)
  │  base_identity_of(id)                     # 普通人：随机量全部来自 random_for(id, salt)
  │  或 historical_identity(people.json row)  # 1982 位名人
  ▼
identity  {id, name, birth, month, birthMonth, maxAge, life, region, place, female, profile, historical}
  │  snapshot(identity, age)                  # age 单位=月；名人还要过专属天赋/属性/愿望
  ▼
person    {id, age, name, role, year, nation, era, remaining, wish/wishKind/wishId,
           attributes[6], tags[…], x, score, tier, art, …}
  │  build_scene(person)  ──► paint(scene, t=0) ──► 84×44 RGBA（卡面头像窗）
  │  card_image.render(person, scene, width, show_collect_index, show_level)
  ▼
PIL.Image (width × 2·width)
  │  service._png_bytes → data/cache/<sha1>.png（两级缓存）
  ▼
PNG bytes
  │  handlers/commands._send()
  │    ├─ 有 Markdown：event.sender.upload_media_image(png) → qqbot-media://…
  │    │                → event.reply("![卡面 #W #H](url)\n\n正文\n\n```列表```", msg_type=2, buttons=…)
  │    └─ 无 Markdown：event.reply_image(png, 摘要) + event.reply(正文, buttons=…)
  ▼
一条 QQ 消息（图片内联 + 正文 + 键盘）
```

关键点：

- **`age` 的单位是月**（0 … maxAge）。所有玩法/渲染代码里的 `age` 都是月，`year` 才是年。
- `person` 的字段名与原版 `snapshot()` **完全一致**（字典里保留 camelCase 的 `wishId`、`maxAge` 等），
  这样对拍时可以直接 `==` 比较，也让原版存档能导入。
- 卡面编号 `NO. {id:011d}-{age:04d}` 由 `render.card_image.card_serial()` 生成，
  `handlers/texts.serial_of()` 复用同一个函数——**消息里印的编号和卡面上的永远一致**。

### 3.2 三条出图路径

| 路径 | 入口 | 尺寸 | 说明 |
| --- | --- | --- | --- |
| 卡面 | `service.render_card_png(person, width, collect_index=…)` | 宽 × 2宽（默认 760×1520） | 抽卡/查卡/礼物结果 |
| 分享卡 | `service.render_share_png(person, code)` | 600×800 | `/分享` |
| 提示图 / 网格 | `render_notice_png` / `render_tiles_png` / `render_binder_png` / `render_market_png` | 自适应 | 帮助、市场、卡包列表、图鉴、奖杯、等级、我的、设置、所有失败提示 |

**任何一步渲染失败都不会让指令失败**：`commands.py` 里每处 `render_*` 都有 `try/except`，
失败时退回 `_notice()`（纯文字提示图），再失败则只发文字。

### 3.3 缓存

- 键：`card:{id}:{age}:{width}:{collectIndex}:ci{0|1}:lv{0|1}` → `data/cache/<sha1前24位>.png`
- 内存 LRU（`OrderedDict` + 字节上限） + 磁盘 LRU（按 mtime，总量超 `render.cache_mb` 时删最久未用）
- `main.py` 每 600 秒跑一次 `clear_expired()`；`/设置` 会显示内存/磁盘条数
- Web 预览支持 `?cache=0` 绕开缓存调试

### 3.4 并发模型

| 关注点 | 做法 |
| --- | --- |
| 同步阻塞活 | 全部 `asyncio.to_thread`（`commands._run`），单动作超时 **120 秒**（框架 handler 总上限 300 秒） |
| 同一玩家并发点按钮 | `game/store.with_lock(user_id)`：抽卡/领取/导入这类「读—改—写」串行 |
| 存档一致性 | `saves` 表一用户一行整份 JSON；`put_save` 后立刻落盘，抽卡结果里带最新 `save` |
| 市场货架 | `market_state()` 会就地 restock，`api.get_market` 负责落盘，避免每次打开都换货 |
| 按钮回调 | 先 `set_callback_code(0)` 应答平台（2 秒内必须 ACK），再做耗时工作 |

---

## 4. 精度验收

### 4.1 方法：Node 黄金基准

所有「和原版一致」的说法都不是目测的。做法是：

1. 从原版 `original/index.html` 里抽出内联 JS → `analysis/game_original.js`（约 3.7 MB，行号可 `sed` 定位）。
2. `tools/ref_harness.mjs` 用 Node 的 `vm` 加载它，把 DOM/Canvas/WebGL/localStorage 全部 stub 成空实现，
   导出 92 个确定性函数/数据表（`snapshot`、`pxBuild`、`pxPaint`、`identityOf`、`levelWeights`…），
   用 **stdin/stdout 的 JSON 行协议**提供真值（`--serve`）。
3. Python 侧把同样的输入喂给自己，逐字段/逐字节比较。

```bash
printf '%s\n' '{"cmd":"snapshot","args":[1,240]}' '{"cmd":"scene","args":[1,240]}' \
  | node ref_harness.mjs --serve
```

可用 `cmd`：`info` / `identity` / `snapshot` / `batch` / `scene`（84×44 的 sha256+hex）/
`figure` / `culture` / `rngseq` / `dump` / `abilities` / `rarities` / `attributes` / `packs` / `people`。
另有专用 harness：`wish_ref.mjs`（愿望）、`misc_ref.mjs`（礼物码/等级/存档）、
`trophy_ref.mjs`（奖杯）、`pack_ref.mjs`（卡包规则）、`packart_ref.mjs`（卡包图元流，
**不在本仓库**，做 `--compare` 时需要自己补）、`harness_s2.mjs`（天赋/属性）。

### 4.2 结果

| 项目 | 样本量 | 结果 |
| --- | --- | --- |
| 像素场景 84×44 RGBA | 870 个 (id, age) 样本 + 324 个动画帧 | **逐字节相同**（sha256 全等） |
| 身份 / 属性 / 天赋 / 评分（`snapshot`） | 580 个样本（普通人 + 名人 + 特殊人物） | **100%** 一致；端到端 200/200（早期版本 199/200，边界修完后 200/200） |
| 愿望文本与 id | 11,274 个样本 | **100%** 一致（含 17 处 U+FFFD 乱码修正） |
| 礼物码 | 3,000 个 (id, age, wish) | 逐字符一致；改一位必被拒 |
| 等级权重 | 1~200 级 × 5 档 = 1,000 个浮点 | **0 ULP**（按 IEEE-754 bit 位比较） |
| 奖杯文案 | 47 条轨道 / 454 个文案片段 | **454/454** 一致 |
| 卡包图元 | 89 种卡包 × 每图元的颜色/透明度/线宽/外接矩形 | 与原版 canvas 指令流配对一致 |
| 抽卡分布 | 分级权重与保底（pity / UR pity / drama） | 与原版规则表逐项一致 |

本地可复现的实测（开发机上跑出来的真实输出）：

```
python3 engine_e2e.py 200        →  snapshot: 200/200 一致    scene: 40/40 一致
python3 px_check.py --count 200  →  样本 270：位图一致 270/270 = 100.00%   全部一致 ✔
python3 wish_check.py            →  [wishFor] 样本 841：一致 841，不一致 0，一致率 100.00%
python3 engine_check.py          →  样本 392 个（另加 40 位名人的天赋链）
                                    ordinary 186/186 · famous 200/200 · special 6/6 · 40/40  全部一致 ✓
python3 gift_check.py            →  [gift] encode 3000/3000；decode 回环 3000/3000；改一位被拒 600/600
                                    [level] level_weights(1..200) 逐浮点 1000/1000；apply_exp 500/500
                                    [save] 脏存档逐字段 29/29                                  全部一致 ✔
python3 loop_demo.py             →  抽卡 5 张 → 5 张卡面 → 图鉴分页正常（无 QQ 环境闭环）
```

（`gift` 里「原版按愿望目录拒绝 623 个」是原版 `decode` 自身的规则：愿望 id 不在目录内就判非法，
两边行为一致，不是差异。）

### 4.3 已知差异（就一条）

原版洗天赋池用的是 `array.sort(() => rng() - 0.5)`，即**依赖 V8 TimSort 的具体比较序列**。
V8 的排序实现对短数组走二分插入、对长数组走归并，比较序列无法脱离实现复刻；
Python 侧按「同样的比较函数 + 同样的初始顺序」尽量逼近，仍有约 **0.22%** 的卡片
天赋**位顺序**可能与浏览器不同（天赋集合、等级、数值全部相同，只是排列顺序）。
这是唯一已知的非一致性，不影响任何分数/稀有度/愿望。

另有一个「看起来像差异但其实是刻意为之」的地方：权重公式里的 `**` 在浏览器走 V8 的
`ieee754::pow`（fdlibm 移植，非正确舍入），与 glibc 的 `pow` 会在末位差 1~2 ULP。
`level.py` / `attributes.py` 因此各自搬了一份 V8 版 `pow/exp/log/log10/expm1`，
所以现在是 0 ULP 一致——**改这些函数前请先跑 `tests/test_level.py`**。

---

## 5. 怎么跑校验

### 5.1 前置

| 需要 | 说明 |
| --- | --- |
| 已安装的插件 | 工具里的路径常量默认指向「ElainaBot 的 `plugins/bcards100`」 |
| Node ≥ 18 | 只有 Node 基准类工具需要；`tests/` 不需要（黄金值已固化） |
| `acorn` | `transform.mjs` 用它解析原版 JS：在 tools 目录 `npm init -y && npm install acorn`（`node_modules/` 已在 `.gitignore`） |
| 原版 `game_original.js` | 由原版单文件网页 `index.html` 里抽出的内联 JS（约 3.7 MB）；`ref_harness.mjs` 顶部 `SRC` 常量默认指向开发机路径，改成你的即可 |

### 5.2 脚本一览

| 脚本 | 作用 | 依赖 | 典型输出 |
| --- | --- | --- | --- |
| `tools/ref_harness.mjs` | Node 加载原版引擎，作为**所有校验的黄金基准** | node + acorn + 原版 JS | `{"ok":true,"found":92,…,"packs":89,"abilities":220,"rows":1982}` |
| `tools/engine_e2e.py` | 端到端对拍：Python `snapshot` + 像素场景 vs 原版 | node（+ 上面两个） | `snapshot: 200/200 一致` / `scene: 40/40 一致` |
| `tools/px_check.py` | 像素场景全量抽样（特殊 id + 每个文化键定点样本 + 名人 + 随机普通人 × 寿命 0.3/0.5/0.7/0.9） | node | 按文化键统计一致率，`全部一致 ✔` |
| `tools/engine_check.py` | 属性/天赋中间量逐字段对拍（`--count` 调样本数） | node | 按类别打印一致数 |
| `tools/wish_check.py` | 愿望对拍（`--dense` 加样本，`--rewrite` 额外校验 apply/available） | node | `样本 841：一致 841 … 100.00%` |
| `tools/gift_check.py` | 礼物码 / 等级权重 / 存档纠错三项（`gift|level|save`，`--emit` 打印测试黄金值） | node | 三项各自的一致率 |
| `tools/pack_image_check.py` | 89 种卡包批量导出；`--compare` 与原版 canvas 指令流逐图元对照；`--timing` 冷渲染耗时 | node（`--compare` 还需要仓库外的 `packart_ref.mjs`） | `dev/preview/packs/*.png` + 总览图 |
| `tools/loop_demo.py` | 最小闭环：抽卡 → 出卡面 → 图鉴（不需要 QQ） | 只要插件 | 5 张卡面 + contact sheet |
| `tools/py_card.py` / `make_card_preview.py` | 单张卡/分享卡预览图 | 只要插件 | PNG |
| `bcards100/tools/dev_run.py` | 假 event 跑指令与按钮回调（**装完就能用，最推荐**） | 只要插件 | 每条例子的通过/失败 + 出图路径 |

### 5.3 路径常量（移植到别的机器时要改）

这些工具是开发机上的脚本，路径写成常量，克隆到新机器后按需改：

| 脚本 | 常量 |
| --- | --- |
| `engine_e2e.py` | `PLUGIN = Path('…/elainabot/plugins/bcards100')`、`HD = '…/dev/tools'`（harness 所在目录） |
| `px_check.py` | `ROOT` → `PLUGIN = ROOT/elainabot/plugins/bcards100`；`HARNESS = tools/ref_harness.mjs` |
| `pack_image_check.py` | `PLUGIN = ROOT/elainabot/plugins/bcards100`，产物写到 `dev/preview/packs/` |
| `loop_demo.py` | `ROOT = '…/elainabot'`、`OUT = '…/dev/preview/loop'` |
| `ref_harness.mjs` | `SRC`（原版 `game_original.js` 路径） |

### 5.4 单元测试

两套测试，性质不同：

**① 插件自带 `bcards100/tests/`（开箱即跑，不需要 Node）**

```bash
cd <ElainaBot>
python3 -m pytest plugins/bcards100/tests -q
```

它必须在 ElainaBot 根目录跑（`conftest.py` 用 `plugins.bcards100` 布局 import，
还自带 `data_dir`、`sample_person` 夹具把存档指到临时目录）。

**② 仓库根 `tests/`：全量黄金基准用例（期望值固化自 `ref_harness.mjs`，跑测试不需要 Node）**

纯引擎用例在「`plugins/bcards100` 布局」下直接可跑（实测通过）：

```bash
cp -r <repo>/tests <ElainaBot>/tests
cd <ElainaBot>
python3 -m pytest tests/test_level.py tests/test_trophy.py tests/test_wishes.py \
                 tests/test_px_scene.py tests/test_save.py tests/test_gift.py -q
```

三个已知的布局依赖（不是逻辑失败，跑不起来时按下面处理）：

| 文件 | 依赖 | 处理 |
| --- | --- | --- |
| `test_abilities.py` / `test_attributes.py` | 仍用开发机布局 `from game import …` | `PYTHONPATH=plugins/bcards100 python3 -m pytest tests/test_attributes.py -q` |
| `test_store.py` / `test_commands.py` / `test_render_service.py` / `test_degraded.py` / `test_runtime.py` | 需要 `data_dir` / `sample_person` 夹具，而根 `tests/conftest.py` 里没有（夹具在 `bcards100/tests/conftest.py`） | 直接跑插件自带那套（①），或把夹具补进根 `conftest.py` |
| `test_web_panel.py` | 需要框架 `core.*`（aiohttp / web_pages） | 在装好框架的环境里跑 |

---

## 6. 常见改动怎么做

| 想改的东西 | 改哪里 |
| --- | --- |
| 文案 / 排版文字 | `handlers/texts.py` |
| 按钮布局 | `handlers/buttons.py`（记得最终过 `fit_keyboard`） |
| 新增一条指令 | `handlers/commands.py` 加 `act_*` + `@handler(...)`，再在 `handlers/__init__.py` 确认模块已导入（`commands` 已导入） |
| 新增按钮动作 | `handlers/buttons.py` 造按钮（`data` 以 `bc:` 开头）+ `handlers/interactions.py` 的 `_dispatch` 加一个分支 |
| 新增配置项 | `runtime.py` 的 `DEFAULT_CONFIG` + `CONFIG_COMMENTS`；读取用 `runtime.config_get('a.b')`；写回用 `runtime.set_config` |
| 卡面排版 | `render/card_image.py`（`k = 宽度/340` 的等比坐标，别写死像素） |
| 像素场景 | **不要改** `render/px_scene.py`（逐字节对拍过），改素材请改 `packdata/px_*.json` |
| 玩法数值 | 对应 `game/*.py`，改完必须重跑对拍（§5.2） |
| 渲染缓存策略 | `render/service.py` |

---

## 7. 降级设计（为什么玩法模块缺了也能跑）

`game/api.py` 的 `module(name)` 用 `importlib` **惰性**导入 `packs/market/gift/level/wishes/trophy/collection/save`：

- 导入失败 → 返回 `None`，每个模块只记一次 warning，**不缓存失败结果**（模块文件后来出现，下一次调用就能拿到）；
- 调用方拿到 `None` 时返回 `{'ok': False, 'reason': 'pending', 'degraded': True, …}`；
- `handlers` 只认 `ok`/`reason`，于是回复「🚧 这个功能还在接入中」，图照出、插件照跑；
- 抽卡还有一条**降级实现**（`_degraded_draw`）：直接随机生成 person 并写进存档，
  数值是真的，只是保底/剧情没接上，回复里会附一句说明。

`/设置` 与 `GET /api/ext/bcards100/status` 都会列出 `module_ready()` 的逐模块就绪状态，
排障时先看这里。
