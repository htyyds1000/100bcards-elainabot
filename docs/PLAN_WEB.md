# 双端方案：网页抽卡 + 机器人抽卡（共存档、共渲染）

> 目标：原版网页可以继续抽卡，机器人端也能抽；渲染统一用现在的 Python 渲染器；
> **卡面信息与图片分离**，任何一端都能按需重新渲染。

## 一、现状盘点（为什么这件事成本不高）

| 能力 | 现状 | 依据 |
| --- | --- | --- |
| 存档格式与原版一致 | ✅ 已经一致 | `game/save.py` 是原版 `load()/storeSave()` 的 1:1 移植；`export_save()` 输出的顶层键与原版 localStorage 存档同名（`keys / cardWishes / wishHistory / pity / pitySR / urPity / drama / level / market / trophy / pastLives / nameOverrides / giftDay / freeUsed / parked…`） |
| 单卡可完全还原 | ✅ | 一张卡 = `id + age` + `wishId` + `nameOverride`；`identity.load_person(key)` + `wishes.apply_wish()` 能重算出身份、六维、天赋、愿望、评分、像素场景 |
| 渲染服务 | ✅ | `render/service.render_card_png(person, width, collect_index=…, favorite=…)`；HTTP 端 `GET /api/ext/bcards100/preview?id=…&age=…&width=…&format=json` |
| Web 面板扩展 | ✅ | `handlers/web.py` 已用 `register_page` + `register_route`，页面 `assets/panel.html` |
| **缺** | ❌ | ① 网页 ↔ QQ 用户绑定；② 网页端**写接口**（抽卡/领奖）现在是只读预览；③ 与原版网页存档的一键互通入口 |

结论：核心数据模型已经是"卡面信息（record）+ 渲染（PNG）"分离的，
只差把 record 显式化、补写接口、补绑定。

## 二、三条路线

### 路线 A：存档互通（最小改动，约 1 天）
- 原版网页 `original/index.html` **一行不改**，照旧用 localStorage 玩
- 插件补两个能力：
  - `/导出网页存档`：输出**原版格式** JSON（去掉插件私有键），可直接粘进网页「存档数据 → 导入这份数据」
  - `/导入`：额外接受原版网页导出的存档（`save.normalize()` 已经是原版口径，直接可用）
- 渲染：机器人端用我们的 PNG；网页端用原版 canvas —— 因为**像素场景层是逐字节一致**的，观感一致（只有边框/排版是各自实现）

### 路线 B：后端主导，网页只做前端（推荐，约 2–3 天）
- 抽卡/市场/奖杯/等级全部仍由插件 `api.py` 负责，网页**调用**这些能力
- 新增写接口（`auth=True`）：`POST /api/ext/bcards100/draw`、`/claim`、`/favorite`
- 网页拿到的返回就是 Card Record，图片直接 `<img src="/api/ext/bcards100/preview?...">`
  → **一套玩法逻辑、一份存档、一套渲染**，永远不会两端数据打架
- 原版网页继续作为"纯单机怀旧版"独立存在

### 路线 C：完整双端实时同步（5 天+）
WebSocket 双向同步、双端同时在线、礼物流转。暂不建议。

## 三、推荐落地顺序（B 的第一步 + 保留 A）

### 阶段 1：Card Record 显式化（半天）
新增 `game/card.py`：

```python
@dataclass
class CardRecord:
    uid: str            # "17252811549:329"（= 原版 personKey）
    id: int
    age: int
    wish_id: int = 0
    collect_index: int | None = None
    favorite: bool = False
    name_override: str | None = None
    past_life: str | None = None
    pack: str | None = None          # 出自哪个卡包
    drawn_at: int | None = None      # 毫秒时间戳
    def to_person(self) -> dict: ...            # = load_person + apply_wish + 覆盖字段
    def to_dict(self) / from_dict(...)          # 存档用（紧凑）
```

- 存档新增 `records: {uid: {...}}`（与 `keys` 并存，`keys` 保持原版兼容）
- `render/service.render_card_png(record_or_person, …)` 两种入参都接受
- **图片永远不入库**：只存 record，PNG 走内存/磁盘缓存（key=`uid:width:flags`）

### 阶段 2：写接口 + 绑定（1 天）
```
POST /api/ext/bcards100/draw      {pack?: str, count?: 1|3|5|10}
POST /api/ext/bcards100/claim     {index: int}        # 市场领取
POST /api/ext/bcards100/favorite  {uid: str}
GET  /api/ext/bcards100/state                          # 存档快照（不含敏感字段）
```
QQ ↔ 网页绑定（一次性绑定码）：
1. 网页点「绑定 QQ」→ 服务端生成 6 位码（5 分钟有效，存 `bindings` 表）
2. 用户在 QQ 里发 `/绑定 123456` → 绑定表写入 `openid ↔ 网页账号`
3. 未绑定的访问只能看 `/preview` 示例卡，不能抽卡

### 阶段 3：网页抽卡页（1–2 天）
`assets/panel.html` 增加「抽卡」页：
- 卡包选择、单抽/连抽按钮、结果用后端 PNG 直接展示、收藏/翻页/礼物码
- 移动端优先（`<meta viewport>` + 单列布局），因为群里点链接多半是手机

### 阶段 4（可选）：内置原版网页 + 存档桥
把原版 `original/index.html` 作为静态资源（`assets/web/original.html`）由路由提供，
页面里加一个「与机器人同步」按钮，走 A 路线的导出/导入。

## 四、两条路线的取舍

| | 路线 A（存档互通） | 路线 B（后端主导） |
| --- | --- | --- |
| 改动量 | 小（导出格式 + 文档） | 中（record + 写接口 + 绑定 + 页面） |
| 网页玩法 | 原版完整玩法（含 3D 开包、音乐） | 我们简化版（可逐步补） |
| 数据一致性 | 手动手动同步，容易分叉 | 天然一致 |
| 渲染 | 两套（原版 canvas / 我们 Pillow） | 一套（我们的 PNG） |
| 适合 | 想保留原版手感 | 想长期维护单一数据源 |

**建议**：阶段 1+2（record + 写接口 + 绑定）先做 —— 它同时是 A 的基础（record 就是标准交换格式）；
路线 A 只需再加一个 `/导出网页存档` 命令，一天内可以并进去。

## 五、需要拍板的三个问题

1. 网页端要**能抽卡**（写操作），还是只做「图鉴浏览 + 出图」？
2. 网页是**我们自己的面板**（路线 B），还是**内置原版网页 + 存档互通**（路线 A），还是两个都要？
3. 绑定方式：一次性 6 位绑定码（推荐）/ 用户手动填 openid / 不做绑定（网页按浏览器 cookie 独立存档）？

## 六、风险

- **渲染一致性**：网页端如果也用 canvas 自己画，边框/排版会与 Pillow 版有细微差别 → 建议网页端**直接用后端 PNG**，彻底避免两套渲染。
- **写接口安全**：必须登录态 + 绑定校验 + 频率限制（抽卡会改存档）。
- **存档版本**：`records` 属于新增字段，老存档自动补空（`save.normalize` 里加迁移）；`meta` 表可存 schema 版本。
- **原版网页素材**：内置原版 HTML 属于游戏内容复刻，仅供个人学习演示。
