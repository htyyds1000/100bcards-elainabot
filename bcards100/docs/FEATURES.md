# 交互功能清单（与原版的差异记录）

本文件记录**本轮补齐的交互功能**，以及每一项「原版行为 ↔ 本插件行为」的口径差异。
只写差异与调用方式，玩法数值一律以 `game/` 里的模块为准（它们逐位对齐原版）。

原版源码：`/home/dsh/100cards/analysis/game_original.js`（行号可直接 `sed -n 'A,Bp'` 对照）。

---

## 1. 收藏夹（原版 `save.favorites`）

| | 原版 | 本插件 |
| --- | --- | --- |
| 数据结构 | `save.favorites = ['id:age', …]`（`normalize` 时只留还在收藏里的卡） | **完全一致**，仍是 `keys` 里的 `id:age` 列表，顺序即收藏顺序 |
| 切换方式 | 卡面右上角 ♥ 按钮（`toggleFav`，`favorites.push/splice`） | 指令 `/收藏 <编号或uid>`（每次调用切换一次） |
| 查看 | 图鉴里的「收藏」筛选页签（`favoritesTab`） | `/收藏`（无参数）→ 收藏夹网格图 + 文字列表；按钮 `bc:fav:<页码>` 翻页 |
| 视觉标记 | 图鉴卡片带 ♥ 边框 | 卡面右下角 `#序号` 前画 **♥**（`render/service.render_card_png(..., favorite=True)`）；图鉴/收藏夹网格图的右下角角标前加 **◆** |

调用方式：

```
/收藏                        # 打开收藏夹（分页）
/收藏 17252811549-0329       # 收藏 / 取消收藏（编号、id:age、纯人物编号都认）
```

代码位置：`game/collection.toggle_favorite(save, key) -> bool`、`game/collection.favorites(save) -> list[person]`
（`favorites()` 返回的 person 带 `favorite=True` 与 `collectIndex`）。

差异：

* 原版 ♥ 是**卡面按钮**；QQ 富媒体消息里的按钮不能绑定"当前这张卡"，所以收藏走指令。
  卡面图右下角仍会画出 ♥（收藏状态由存档决定），并且单卡页键盘里有「♥ 收藏」输入按钮。
* 原版图鉴有独立的"收藏"筛选页签；本插件用独立的收藏夹列表（`/收藏` / `bc:fav`）代替，
  图鉴里则用 ◆ 角标标出已收藏的卡。
* 网格图角标用 ◆ 而不是 ♥/★：提示图用的中文字体（如 LXGW/LXGWGB）没有 ♥ 字形，
  而 `render/service._clean_ui_text` 会把 `U+2600–U+27BF`（含 ♥ ★ ☆）当 emoji 清掉，
  画出来会缺字。卡面图用的是 Archive + DejaVu Bold，♥ 有字形，所以卡面保留了 ♥。

## 2. 图片 → 礼物码（原版「从相册导入」）

原版：网页里点「从相册导入」选一张别人发来的分享卡图片 → `readGiftPicture()` 扫 12×12 水印
→ 解出礼物码 → 走 `redeemGift` 领卡。

本插件：**直接把图片发进聊天**（群里 @ 我，或单聊）。

```
（发一张分享卡图片）  →  自动识别 → 等价于 /礼物 <码>
```

实现：`handlers/image.py::on_image_message`

* 正则 `.*`、`priority=-10`、`event_types=[群@ / 群全量 / 单聊 / 频道单聊消息]`，
  只在"消息里真的有图片"时干活，其它消息立刻返回 `None`；
* 图片来源：`event.image_url`，退回 `event.attachments[*].content_type == image/*`；
* 下载用 `aiohttp`，**总超时 8 秒**、体积上限 8MB；
* 解码（纯 CPU 洪泛扫描）走 `asyncio.to_thread(gift.read_gift_picture)`；
* 解出码之后直接调用 `handlers/commands.act_gift()` —— 与 `/礼物` **同一套领取逻辑**
  （每日上限、重复卡、愿望、等级充能都不变）；
* **解不出来完全静默**（没有图片 / 没有水印 / 校验不过 / 下载失败 / 超时都只写日志），
  绝不刷屏；真出了异常才由 `commands.guard` 回一句友好提示。

差异：

* 原版是"选一张本地图片"，本插件是"收一张聊天图片"（QQ 没有相册选择器）。
* 原版解码在浏览器主线程；这里放线程池，并且加了超时与体积上限。
* 相机拍的巨图（> 8MB）会被直接放弃（原版无上限，但内存不受限的场景不一样）。

## 3. 分享 = 转移（原版「分享卡」只是复制一张）

**口径变了：分享就是送出。** 原版 `giftSeal()` 生成礼物码之后，分享者的收藏一张不少
（同一张卡可以被无限复制出去）；本插件的 `/分享` 是**转移**——码生成的那一刻，
这张卡就离开分享者的图鉴了，对方领到之后才归他。

```
/分享 0017252811549-0329     # 编号 / id:age 都认
/分享                        # 不带参数只回用法（不会自动挑卡，避免误送）
```

成功回复固定是这几行（验收要求"已从图鉴移出"必须出现）：

```
💌 分享卡（送出这张卡）
⚠️ 这张卡已经从你的图鉴移出，把礼物码/图片发给对方后，他将获得这张卡
把图片发出去，或者把下面的礼物码发给朋友。
礼物码：DW83F-D9H8U-K6G5T-AXWRZ-K2U5U
你的图鉴还剩 N 张
```

| 项 | 原版 | 本插件 |
| --- | --- | --- |
| 分享后分享者的卡 | 还在（只是复制一份） | **立刻移出图鉴**（`save['keys']` 删掉这个 `id:age`） |
| 连带清理 | — | `cardWishes` / `nameOverrides` / `favorites` / `pastLives` 里同一卡键的条目一起删（否则以后重新抽到同一张卡会继承上一个主人的标签） |
| 领取方 | `redeemGift` 把卡加进自己收藏 | **完全一致**（`api.claim_gift`；每日上限 / 重复卡 / 愿望 / 等级充能都不变） |
| 码没人领 | 无所谓（分享者的卡还在） | 这张卡就**悬空消失**——语义上确实已经送出去了，不做回收 |
| 拍卖中的卡 | 原版没有拍卖行 | **拒绝分享**（`reason='auctioning'`）：卡已经交给拍卖行，不能同时又送人 |
| 有效期 | 码里只有卡的身份信息，不含时间戳 | **礼物码 30 天内有效**（约定口径；服务端不记过期也不回收，超期的码对方仍可能领成功，所以别把码长期挂在公开群里） |

### 3.1 网页端（原版页面里的「分享」按钮）也是转移

网页是原版页面 + 内联 `bridge.js` 合成的（`tools/build_site.py`），原版那个
`shareButton` 的 click 原本**只出码出图、不改存档**。现在由构建期 PATCHES
（哨兵 `// bcards-share-transfer`）在分享动作所在的作用域里注入一个
`removeCardAfterShare(key)`，并在「码/图片已经交给用户之后」调用它：

* 删 `save.keys` 里的这个 `id:age`，连带清 `cardWishes` / `nameOverrides` /
  `pastLives`（同一卡键）与 `favorites` 数组里的同一卡键；
* 接着调原版 `storeSave()` 写档 → `bridge.js` 拦截这次 `localStorage.setItem`，
  防抖 500ms 后 `POST /state` 把整份存档传上去（服务端只钳制 `packs`、**不碰 `keys`**，
  所以网页上删掉的卡能真的同步走）；
* 然后 `showBinder()`（原版 = `renderBinder()` + `show('binder')`）：这张卡正在被查看时
  直接回图鉴并刷新，`viewed` 一并清空。

没有确认弹窗（原版没有这个流程，加了会打乱分享的动画节奏），改成**分享即移出 + 明确提示**：
对话框底部与分享按钮的 `title` 都写着「⚠️ 分享后这张卡会从你的图鉴移出，对方领取后归他所有」，
而礼物码/分享图就在同一张对话框里（先保存图片或复制代码再关）。

> 网页端**不做拍卖校验**（网页拿不到拍卖状态），这条只在服务端 `game/api.py` 那一侧。
> 原版「只能分享自己打开卡包获得的卡片」（`save.gifted`）的限制原样保留。
> 唯一的分享入口就是这个 `shareButton`（`giftSeal.encode` 的另一处调用在 `redeemGift`，
> 那是领取方校验，不产生转移），所以只挂了这一处。


一致性（`game/api.share_card`）：

* 生成礼物码与移除分享者的卡在**同一个** `store.with_lock(sender)` 里完成，
  并发点击不会出现"码生成了、卡还在"；
* **写库失败必定回滚**：`put_save()` 抛异常时用 `collection.restore_card()` 把卡按原
  位置放回（连同愿望/改名/收藏/前世），返回 `reason='store'`，用户看到的是
  「礼物码没能保存成功，这张卡已经放回你的图鉴了」；
* 失败原因码：`invalid`（编号认不出）/ `not_owned`（图鉴里没有这张卡）/
  `auctioning`（正在拍卖）/ `pending`（礼物码模块未就绪）/ `encode`（编码失败）/
  `store`（落库失败已回滚）/ `error`（收藏模块缺失，整条分享取消，卡不动）。
  文案全在 `handlers/texts.py` 的 `SHARE_*` 常量里。

代码位置：

* `game/api.py::share_card(user_id, uid) -> dict` —— 「转移」的唯一入口
  （`share_code()` 保留为旧接口，只返回码字符串，**同样是送出**）；
* `game/collection.py::remove_card(save, key) -> undo` / `restore_card(save, undo)` ——
  移出与回滚的一对纯函数（`undo` 记着原位置，回滚后收藏顺序不变）；
* `handlers/commands.py::act_share` —— 出分享图 + 文案；`handlers/share.py` 只管正则。

> `/分享` 不带参数**不会**再自动挑一张卡（旧版会拿分数最高的那张），免得手滑把
> 最好的卡送出去；礼物/分享按钮 `bc:share` 走的也是这条恒定口径。

## 4. 前世回忆 / 同名之缘（原版 `save.pastLives` / `save.nameOverrides`）

原版口径（源码 10899~11030、11190~11210 行）：

1. 当前卡包是 `past`（前世回忆包）或 `namesake`（同名之缘包）时，**撕包前**弹窗让玩家输入名字
   （`maxlength=20`）；
2. 撕包时：
   * `past` → `save.pastLives[卡键] = 输入的名字`；
   * `namesake` → `save.nameOverrides[卡键] = 输入的名字`，并且**卡面显示名换成这个名字**；
3. 卡面（中文）显示 `pastLives[卡键] + '的前世是：'`（`pastLine` 元素）。

本插件：**最小可用语义**（不弹窗、不消耗卡包）

```
/回忆             # 列出已记录的前世（网格图 + 文字）
/回忆 小明        # 把"最近收录的一张卡"记成 小明 的前世
/同名             # 列出已记录的同名之缘
/同名 张三        # 把"最近收录的一张卡"的显示名改成 张三（写 nameOverrides）
```

差异（**重要**）：

| 项 | 原版 | 本插件 |
| --- | --- | --- |
| 输入时机 | 撕包前的模态弹窗 | 独立的 `/回忆`、`/同名` 指令（可随时补记） |
| 作用的卡 | 这次撕包抽到的那张 | **最近收录的一张卡**（`save.keys` 末尾；通常是刚抽到的那张） |
| 是否必须是对应卡包 | 是（`past` / `namesake` 包） | 否，任何卡包都能记录；回复里会提示当前卡包，并建议去「前世回忆包」体验原版流程 |
| 是否消耗卡包 | 是（撕一个包） | 否 |
| 前世卡的生成 | `pastLife(名字)`：名字哈希 → 决定性抽一张前世卡 | 不生成新卡，只给已有卡贴"前世"标签 |
| 同名卡的生成 | `namesake(名字)`：按名字的语种文化挑一个同名的人 | 不生成新卡，只改已有卡的显示名 |
| 展示 | 卡面上方一行 `xxx的前世是：` | 卡面底部左侧 `前世:xxx`；回复正文 `xxx 的前世是：<稀有度> <卡名> · <分数>`；`/查卡` 详情里也有一行 |
| 名字长度 | `slice(0,20)` | 同（`game/collection.NAME_LIMIT = 20`） |
| 存档清洗 | `normalize` 只留"卡还在 + 值是字符串 + 截 20 字" | 同（`game/save.py` 已实现，本插件只负责写入） |

> 踩过的坑：`render_card_png` 的两级缓存键以前只有 `id:age`，同名之缘改名后会命中旧卡面
> （正文已经叫「张三」，卡面还印着原名）。现在缓存键带上了显示名，
> 分享卡的缓存键也一并带上（`render/service.py`）。

想升级成完整语义（决定性生成前世卡 / 同名卡）时，改动点只有
`game/collection.py` 的 `_record_name` 调用处与 `handlers/commands.act_recall/act_namesake`，
存档格式不用动（`pastLives` / `nameOverrides` 字段名与原版一致）。

## 5. 图鉴排序与筛选

原版图鉴：稀有度筛选（全部 / N / R / SR / SSR / UR）+ 收藏筛选 + 滚动浏览。

本插件：

```
/图鉴                 # 全部 · 按分数
/图鉴 SR 2            # 稀有度 SR 的第 2 页
bc:tier:SR:index      # 按钮：筛选 SR，保留排序 index
bc:sort:index:SR      # 按钮：换排序（保留筛选）
bc:pg:2:SR:time       # 按钮：翻页（保留筛选 + 排序）
bc:fav:1              # 按钮：收藏夹第 2 页
```

* 排序键：`score`（分数高→低，默认）/ `index`（收录顺序）/ `time`（收录时间倒序）；
* 键盘固定 **5 行 × 3 列**（第 1~2 行稀有度、第 3 行排序、第 4 行翻页、第 5 行动作），
  `handlers/buttons.fit_keyboard` 仍然全局兜底到 ≤5 行 × ≤5 列；
* 排序/筛选/翻页三个按钮的 data 里都带齐了状态（`bc:sort:<排序>:<稀有度>`、
  `bc:pg:<页>:<稀有度>:<排序>`），所以服务端不需要额外记"当前排序"。

差异 / 实现说明：

* `api.binder()` 目前签名里**没有** `sort` 参数（该文件不在本轮可改范围内）。
  `handlers/commands._binder_page()` 的策略是：先检测 `api.binder` 是否已经接受 `sort`
  （`inspect.signature`），支持了就自动走 api；否则直接调
  `game/collection.binder(save, tier, page, size, sort)`（同一份存档、同一套分页与统计），
  失败再退回 `api.binder()`（排序退化成分数）。等 `api.binder` 补上 `sort` 之后，
  handler 一行都不用改就会切回 api 通路。
* `bc:tier` / `bc:sort` / `bc:pg` / `bc:fav` 由 `handlers/commands.on_binder_interaction`
  用更高的 priority + `block=True` 接管，`handlers/interactions.py` 保持原样
  （否则总入口会把 `bc:sort:…` 当成"未知按钮"回一句"参数格式不对"）。
* 原版没有"排序"UI（只有稀有度筛选 + 收藏筛选）；排序是本插件为"卡多了以后怎么翻"补的。

## 6. 校验方式

```bash
cd /home/dsh/100cards/elainabot

# 指令（含新指令）
python3 plugins/bcards100/tools/dev_run.py --uid dev-feat \
  --cmd "/抽卡" --cmd "/收藏" --cmd "/收藏 00048227159826-0000" \
  --cmd "/回忆 小明" --cmd "/同名 张三" --cmd "/图鉴"

# 按钮（含新的排序 / 收藏夹按钮）
python3 plugins/bcards100/tools/dev_run.py --uid dev-feat \
  --btn "bc:sort:index" --btn "bc:sort:time" --btn "bc:sort:score" \
  --btn "bc:fav" --btn "bc:pg:1:all:time" --btn "bc:tier:SR:index"

# 自动化用例（含图片 → 礼物码的整条链路，34 条）
PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_features.py -q

# 分享 = 转移（11 条：移除 + 连带清理 / 拍卖中拒绝 / 对方领取 / 重复领 / 非法编号 / 回滚）
PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_share_transfer.py -q

# 手动验一遍"分享后图鉴少一张"（用临时数据目录，别污染真实存档）
python3 plugins/bcards100/tools/dev_run.py --uid dev-share --data-dir /tmp/devrun_share \
  --cmd "/抽卡"          # 先记下抽到的编号
python3 plugins/bcards100/tools/dev_run.py --uid dev-share --data-dir /tmp/devrun_share \
  --cmd "/分享 <编号>" --cmd "/图鉴"    # 回复里有"已从图鉴移出"，图鉴数量 -1

# 手动验网页端（分享按钮也是转移）
cd plugins/bcards100 && python3 tools/build_site.py /home/dsh/100cards/original_100bcards/original/index.html
grep -c 'bcards-share-transfer' assets/web/index.html   # ≥1：注入的哨兵
grep -c '会从你的图鉴移出' assets/web/index.html        # ≥1：明确提示文案
# 浏览器里：图鉴 → 点开一张卡 → 分享 → 记下礼物码 → 关掉对话框
#   期望：回到图鉴、这张卡消失、图鉴计数 -1；刷新页面后仍然消失（= 已同步到服务端）
```

## 7. 已知遗留（都不在本轮可改的文件里）

1. **`api.binder()` 还没有 `sort` 参数**：本轮不让改 `game/api.py`，所以
   `handlers/commands._binder_page()` 用 `inspect.signature` 探测 + 直连
   `game.collection.binder()` 绕过；等 `api.binder` 补上 `sort` 并把它透传给
   `collection.binder` 之后，handler 不用改就会自动切回 api 通路。
2. **`bc:tier` / `bc:sort` / `bc:pg` / `bc:fav` 由 `handlers/commands` 接管**（`block=True`），
   没有改 `handlers/interactions.py`（不在本轮可改范围）。如果以后想把按钮统一回
   `interactions.py`，把 `on_binder_interaction` 里的四个分支搬过去即可，
   data 格式已经固定为 `bc:<动作>:<参数…>`。
3. **网页端三处「隐藏」已改成「构建期真删」**：`aboutButton` / `dataButton` /
   `marketButton` 现在是 `tools/build_site.py` 在合成时从原版页面源码里切掉的（连同
   引用它们的那几行 JS），不再是 bridge 用 `display:none!important` 藏起来——
   所以在开发者工具里也翻不出来。旧的 `tests/test_web_auth.py::test_site_page_hides_about_and_data_entries`
   与 `tests/test_web_shop.py::test_bridge_hides_native_market_and_links_shop` 断言的正是
   "CSS 隐藏 + 节点还在"，与现在的口径相反（测试文件不在本轮可改范围），需要改成
   "页面里查不到这三个 id"。详见下面第 8 节。

4. **测试隔离的一个既有坑**（与本轮改动无关，改动前已如此）：`main.py` 导入时会把
   `plugins.bcards100.*` 从 `sys.modules` 里清掉重新导入；如果**收集阶段**已经有别的
   用例导入过 `plugins.bcards100.handlers`（如 `test_web_panel.py` 顶部的 import），
   handler 注册表里会同时有"旧模块 / 新模块"两批，`tools/dev_run.py` 取第一个时可能
   拿到旧那一批，于是它写存档用的 store 和用例读到的不是同一个 →
   `plugins/bcards100/tests/test_commands.py::test_gift_and_share_flow` 在全量跑时会失败
   （单跑该文件则通过）。`tests/test_features.py` 里的 `_keep_only_live_handlers()`
   就是绕过它的写法；若要彻底修好，把同样这段逻辑放进 `tests/conftest.py` 的
   `dev_run` 夹具即可。

## 8. 网页端：三个原版入口「真删 + 市场改成每天 00:00」

**口径变了**：`#aboutButton`（说明）、`#dataButton`（存档数据）、`#marketButton`（市场）
这三个入口以前是 `assets/web/bridge.js` 用 CSS `display:none!important` + 把节点搬进隐藏
容器藏起来的——用户按 F12 就能翻出来、删掉那行 style 就能点。现在改成**构建期从页面
源码里彻底删除**（`tools/build_site.py`），DOM 里根本没有这些节点。

| | 改之前 | 现在 |
| --- | --- | --- |
| 元素 | 原版页面里有，bridge 运行时藏 | **合成时切掉**（`_remove_element` 按 `id=` 定位、配对同名标签整段删除） |
| 引用它们的 JS | 照旧跑（照着隐藏的按钮改 innerHTML / 加角标） | 引用点逐条删掉（见 `PATCHES`），删完的页面里这三个 id 出现 **0 次** |
| 兜底 | `injectHideStyle()` / `parkEntries()` | `hideNativeEntries()` 只剩"重画自己的浮层"，幂等 no-op |
| 市场刷新 | 每 15 分钟一批货；免费基础包 5 分钟冷却 | **每天 00:00（本地时区）一批货；基础包每天一次**，与后端 `game/market.py` 同规则 |

要点：

* 元素删除是**幂等**的（元素不在就跳过），补丁也是（原文不在而替换文本已在 → 视为已打）；
  重复跑 `build_site.py` 结果字节级一致。
* 补丁全部走 `build_site.py` 里的 `PATCHES = [(为什么, 原文, 替换), …]`，不手改 7MB 的
  `assets/web/index.html`；原文必须逐字节等于原版页面里的片段，匹配不到就**构建失败**
  （宁可失败，也不要发布一页白屏）。
* 删除函数后剩下的**裸调用**是这种改动最阴的坑：`paintAboutButton();` 少删一行就是
  `ReferenceError` → 整页白屏。`build_site.py` 因此有两条构建期自检：
  ① 三个 id 必须 0 次、且不允许残留 `byId('…').xxx` 裸解引用；② 被删函数
  （`REMOVED_SYMBOLS`）不允许还有任何引用。另外每段内联 `<script>` 都过一遍
  `node --check`（没装 node 时只警告）。
* 免费基础包用 `baseAt` 落在哪个本地日期来判定"今天领过没有"（同后端
  `base_claimed_today` / `base_left`）；Web 端已经没有领取入口，`baseLeft()` 目前是留档用的。
* 市场口径按**本地时区零点**算（`localMidnight` / `nextMidnight` 用 `setHours(0,0,0,0)`
  与 `setDate(+1)`，不能用 `now - now % 86400000`，那是 UTC 零点）；货架 slot 键改成
  `'daily#YYYY-MM-DD'`，与后端 `game/market.slot_key()` 完全一致，否则网页和后端会
  各换各的货、互相把对方刚摇出来的报价冲掉。

### 8.1 市场：整个视图 + 领取逻辑一起删（后端 clamp 上线后必须这么干）

后端 `game/clamp.py` 会把"卡包增量超过服务端记账"的部分直接削掉。网页端的市场领取
（`claimGoldPack()`、`[data-base]`、`[data-claim]`）是**纯客户端**改 localStorage 再整份上传，
服务端账本里没有这笔发放 → 玩家在网页上领到的包会被静默删掉（等于白领）。所以整块拿掉：

| | 处理方式 |
| --- | --- |
| `<section id="marketView">…</section>` | 按 id 配对标签**整段删除**（含 marketFree / marketBar / marketGrid），页面里连"市场"这一屏都没有 |
| `claimGoldPack` / `tickMarket` / `renderBaseOffer` / `renderMarket` / `showMarket` | **保留函数名、函数体换成空桩**（不是删函数：残留调用变成 no-op，绝不会变 ReferenceError 白屏）。桩里都写了为什么 |
| `[data-claim]` / `[data-base]` / `[data-free]` 的点击领取分支 | 整条 `byId('marketView').addEventListener('click', …)` 删掉（视图没了，这行在启动时就是 `null.addEventListener` → 白屏） |
| `views={…,market:byId('marketView'),…}` | 去掉 market 键（否则每次 `show()` 切屏都对着 null 写 `.hidden`） |
| `tabIds` / `renderDock` / `.home-entries` 列数 | 去掉市场格子，导航固定 3 列 |
| `let marketTimer=0` | 唯一读写点在 `showMarket()` 里，一并删掉 |
| `save.market` 字段 | **保留读写**：`marketState()` 照旧维护 slot/offers/claimed 并 `storeSave()`（后端还要用它），只是没人能领了 |
| `#marketView …` / `#baseOffer{…}` 等 CSS 规则 | 保留（选择器匹配不到任何节点，无害；删了反而可能误伤共用的 `.offer` / `.claim` 样式） |

`_neutralize_market()` 圈定函数的方式：从行首的 `function NAME(` 到其后第一个行首 `}`，
再用三道校验证明没圈错（片段里只能有 1 个顶层 `function`、必须以 `\n}` 结尾、必须含原函数体
独有的指纹片段），最后整页每段 `<script>` 过 `node --check`。圈错就让构建立刻失败。

验收（必须逐条通过）：

```bash
cd /home/dsh/100cards/elainabot/plugins/bcards100
python3 tools/build_site.py /home/dsh/100cards/original_100bcards/original/index.html
grep -c 'aboutButton\|dataButton\|marketButton' assets/web/index.html      # 期望 0
grep -c '15 \* 60 \* 1000\|每 15 分钟' assets/web/index.html               # 期望 0
grep -c '每天 00:00' assets/web/index.html                                 # 期望 ≥1
grep -c 'bcards:inline-bridge' assets/web/index.html                       # 期望 1
grep -c 'bcards-dock' assets/web/index.html                                # 期望 ≥1
grep -c 'shop.html' assets/web/index.html                                  # 期望 ≥1
# 市场视图与领取路径（本轮新增）
grep -c 'id="marketView"' assets/web/index.html                            # 期望 0
grep -c 'claimGoldPack' assets/web/index.html                              # 期望 1（只剩安全化空桩）
grep -c 'data-claim' assets/web/index.html                                 # 期望 0
grep -c 'data-base\|data-free' assets/web/index.html                        # 期望 0
```
