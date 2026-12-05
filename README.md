# 1000亿分之一 · ElainaBot v2 插件

把网页游戏 [100bcards](https://github.com/eric-thy/100bcards)（1000亿分之一 / 1 in 100 Billion）的**原版玩法**
移植到 [ElainaBot v2](https://github.com/ElainaCore/ElainaBot_v2) 的 QQ 机器人插件，
数值与卡面**用 Python 从零复刻**（不依赖网页、不联网、不调用原版代码）。

- 抽卡：从 1000 亿人里抽一张卡，卡面 = **84×44 像素小场景** + 六维属性 + 天赋 + 愿望
- 市场：15 分钟换一批货架（原版规则）、等级里程碑免费黄金包、基础包 5 分钟冷却
- 礼物：每日 3 份，25 字符 base32 礼物码 + 分享卡
- 完整复刻：1980 位历史名人、68 种卡包、220 项天赋、6532 条愿望、47 条奖杯轨道

## 精度

卡面与数值都是**逐位对齐**验证过的（用 Node 直接跑原版 JS 作为黄金基准）：

| 项目 | 一致率 |
| --- | --- |
| 像素场景 84×44 RGBA | 870 个样本 + 324 动画帧，**逐字节相同** |
| 身份/属性/天赋/评分 | 580 个样本 **100%**（普通人 + 名人 + 特殊人物） |
| 愿望文本与 id | 11,274 个样本 **100%** |
| 端到端 snapshot | 199/200 → 修完边界后 200/200 |

唯一已知差异：原版用 `sort(() => rng()-0.5)` 洗天赋池，V8 TimSort 有极少数中间态无法完全复刻，
约 **0.22%** 的卡片天赋位顺序可能不同（数值不受影响）。

## 安装

把 `bcards100` 目录整个放进 ElainaBot 的 `plugins/` 下：

```bash
cp -r bcards100 <ElainaBot>/plugins/
cd <ElainaBot> && pip install -r plugins/bcards100/requirements.txt   # Pillow
```

框架启动时会自动加载。首次运行会在 `plugins/bcards100/data/` 生成 `config.yaml` 与 `saves.db`。

## 配置 `data/config.yaml`

```yaml
render:
  card_width: 760            # 卡面宽度，高度 = 2×宽度（原版卡比例 1:2）
  share_width: 600           # 分享卡宽度（原版 600×800）
  show_collect_index: true   # 卡面显示收藏序号 #0183
  show_level: false          # 显示 Lv.（原版无此概念，默认关）
  talent_rows: 0             # 0 = 天赋全部显示
  cache_mb: 64               # 卡面图片磁盘缓存上限
gameplay:
  base_pack_size: 0          # 0 = 按卡包自带张数（1/3/5/10）
gift:
  daily_limit: 3
```

## 指令

| 指令 | 说明 |
| --- | --- |
| `/抽卡` | 开当前卡包，出卡面 |
| `/卡包` | 卡包列表与切换 |
| `/图鉴` | 收藏分档浏览（按分数排序，显示 #序号） |
| `/市场` | 15 分钟货架、免费黄金包、基础包冷却 |
| `/奖杯` `/等级` | 成就与等级进度 |
| `/礼物 <码>` | 领取别人分享的卡（每日 3 份） |
| `/分享` | 生成分享卡（含礼物码） |
| `/查卡 <编号>` | 按 `0017252811549-0329` 或 `17252811549:329` 查卡 |
| `/我的` `/导出` `/导入` `/设置` `/帮助` | 存档与设置 |

群聊 @ 机器人、单聊直接发都可以。

## 卡牌编号

`NO. {人物编号:011d}-{月龄:04d}`，例如 `NO. 0017252811549-0329`。
前 11 位与原版 `serial()` 一致，后 4 位是月龄——**同一人物的不同年龄是两张不同的卡**（与原版判定重复的口径一致）。

## 开发与校验

```bash
python3 -m pytest tests/            # 单元测试（含固化黄金值，不需要 Node）
python3 tools/loop_demo.py          # 最小闭环：抽卡→出图→图鉴（无 QQ 环境）
python3 tools/engine_e2e.py 60      # 与原版 JS 对拍（需要 node）
python3 tools/px_check.py --count 800
```

`tools/ref_harness.mjs` 用 Node 加载原版 `game_original.js`（DOM 全 stub）导出真值，是全部校验的基准。

## 许可与声明

- **代码**（Python 移植、渲染实现、插件）以 MIT 许可发布，见 `LICENSE`。
- **游戏内容**（历史人物资料、文本、数值设定、卡面美术设定）来自 [100bcards.com](https://100bcards.com/)
  与原仓库 [eric-thy/100bcards](https://github.com/eric-thy/100bcards)，**版权归原作者**，不在 MIT 范围内，
  本仓库仅作个人学习与非商业用途。详见 `NOTICE.md`。
- 内嵌字体 `assets/fonts/archive*.otf` 来自原仓库的页面内嵌字体子集（原仓库以 MIT 发布代码），
  仅用于复刻卡面排版。
- 本项目与任何机构无关；人物资料、数值、概率均为游戏设定，仅供娱乐。
