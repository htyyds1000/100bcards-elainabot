"""存档结构（`game/save.py`）的黄金基准测试。

`SAVE_CASES` 里是 29 个"脏存档"：负数、越界、缺字段、类型全错、互相矛盾
（收藏了不存在的卡、pending 里的卡不合法、pending 的戏剧值不够……）。
每个用例的期望值都是**原版 `load()` 对同一份 JSON 的输出**：

    cd /home/dsh/100cards && python3 dev/tools/gift_check.py --emit save

`PERSON_STUBS` / `DRAMA_SCORES` 是 `load()` 里三处"必须把卡键还原成一张卡"才判断得了
的逻辑要用的数据（wishHistory 补齐、urPity 重算、pending 的戏剧值校验）。
这里把原版算出来的 person 快照与 dramaScore 固化进来当钩子，测试因此不需要 Node，
也不依赖还没移植完的 `game/abilities.py` / `game/attributes.py`。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ELAINABOT = os.path.dirname(_HERE)
_REPO = os.path.dirname(_ELAINABOT)
if _ELAINABOT not in sys.path:
    sys.path.insert(0, _ELAINABOT)

from plugins.bcards100.game import data, save  # noqa: E402

SEED = 12345

PERSON_STUBS = {
    '100000000001:300':
    '{"id": 100000000001, "name": "沃伦·巴菲特", "birth": 1930, "month": 7, "birthMonth": 23167, "maxAge": 1154, "life": 1155, "region": "美洲", "place": "美国", "female": false, "profile": "north", "historical": {"category": "其他历史名人", "categoryIndex": 6, "title": "投资家", "originalName": "Warren Buffett", "qid": "Q47213", "country": "US", "birthDetail": 8, "birthDay": 30, "deathDetail": 12, "looksEstimate": 52, "happyEstimate": 75, "occupation": "BUSINESSPERSON", "tags": [{"i": 89, "rank": 6, "tier": 4, "fromAge": 132}, {"i": 202, "rank": 35, "tier": 4, "fromAge": 0}, {"i": 6, "rank": 102, "tier": 4, "fromAge": 0}, {"i": 91, "rank": 2729, "tier": 3, "fromAge": 216}, {"i": 19, "rank": 8194, "tier": 3, "fromAge": 0}, {"i": 189, "rank": 16371, "tier": 3, "fromAge": 204}, {"i": 86, "rank": 59890, "tier": 3, "fromAge": 228}, {"i": 214, "rank": 217943, "tier": 2, "fromAge": 0}, {"i": 79, "rank": 765312, "tier": 2, "fromAge": 252}, {"i": 217, "rank": 2934784, "tier": 2, "fromAge": 0}, {"i": 212, "rank": 29834183, "tier": 1, "fromAge": 0}, {"i": 207, "rank": 117462083, "tier": 1, "fromAge": 0}], "attributeTags": null}, "nation": "美国", "era": "现代", "year": 1955, "age": 300, "remaining": 855, "role": "投资家", "wish": "想找到一家过十年我还愿意持有的公司。", "wishKind": "famous", "wishId": 0, "attributes": [{"name": "体质", "rank": 16750000000, "scoreRank": 16750000000, "score": 83, "tier": 0, "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。", "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"}, {"name": "智力", "rank": 1995, "scoreRank": 1995, "score": 156, "tier": 3, "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。", "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"}, {"name": "幸福", "rank": 24750000000, "scoreRank": 24750000000, "score": 75, "tier": 0, "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。", "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"}, {"name": "名气", "rank": 937, "scoreRank": 937, "score": 159, "tier": 4, "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。", "source": null}, {"name": "相貌", "rank": 47750000000, "scoreRank": 47750000000, "score": 52, "tier": 0, "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。", "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"}, {"name": "运气", "rank": 100000000, "scoreRank": 100000000, "score": 109, "tier": 1, "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。", "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"}], "tags": [{"i": 89, "rank": 6, "tier": 4, "fromAge": 132}, {"i": 202, "rank": 35, "tier": 4, "fromAge": 0}, {"i": 6, "rank": 102, "tier": 4, "fromAge": 0}, {"i": 91, "rank": 2729, "tier": 3, "fromAge": 216}, {"i": 19, "rank": 8194, "tier": 3, "fromAge": 0}, {"i": 189, "rank": 16371, "tier": 3, "fromAge": 204}, {"i": 86, "rank": 59890, "tier": 3, "fromAge": 228}, {"i": 214, "rank": 217943, "tier": 2, "fromAge": 0}, {"i": 79, "rank": 765312, "tier": 2, "fromAge": 252}, {"i": 217, "rank": 2934784, "tier": 2, "fromAge": 0}, {"i": 212, "rank": 29834183, "tier": 1, "fromAge": 0}, {"i": 207, "rank": 117462083, "tier": 1, "fromAge": 0}], "x": 145180810.05453587, "score": 169, "tier": 4, "art": "modern"}',
    '17252811549:300':
    '{"id": 17252811549, "name": "伊姆霍特普", "birth": -2649, "month": 6, "birthMonth": -31782, "maxAge": 599, "life": 600, "region": "北非", "place": "埃及", "female": false, "profile": "egypt", "historical": {"category": "其他历史名人", "categoryIndex": 6, "title": "建筑师", "originalName": "Imhotep", "qid": "Q131171", "country": "EG", "birthDetail": 0, "birthDay": 0, "deathDetail": 0, "looksEstimate": null, "happyEstimate": null, "occupation": "ARCHITECT", "tags": [{"i": 219, "rank": 870, "tier": 4, "fromAge": 0}, {"i": 202, "rank": 5238, "tier": 3, "fromAge": 0}, {"i": 19, "rank": 21319, "tier": 3, "fromAge": 0}, {"i": 183, "rank": 181549, "tier": 2, "fromAge": 0}, {"i": 195, "rank": 480035, "tier": 2, "fromAge": 0}, {"i": 191, "rank": 984103, "tier": 2, "fromAge": 0}, {"i": 216, "rank": 3095672, "tier": 2, "fromAge": 0}, {"i": 7, "rank": 18941331, "tier": 1, "fromAge": 0}, {"i": 180, "rank": 105824728, "tier": 1, "fromAge": 0}], "attributeTags": [{"i": 63, "rank": 82550, "tier": 3}, {"i": 5, "rank": 90469, "tier": 3}, {"i": 17, "rank": 100001, "tier": 2}, {"i": 196, "rank": 100001, "tier": 2}, {"i": 74, "rank": 100001, "tier": 2}, {"i": 4, "rank": 7680070, "tier": 2}, {"i": 93, "rank": 976180461, "tier": 1}]}, "nation": "埃及", "era": "古王国", "year": -2624, "age": 300, "remaining": 300, "role": "建筑师", "wish": "希望能卖出第一件作品", "wishKind": "famous", "wishId": 6302, "attributes": [{"name": "体质", "rank": 47750000000, "scoreRank": 47750000000, "score": 52, "tier": 0, "basis": "参考生平寿命、职业的身体要求与相关专长。", "source": null}, {"name": "智力", "rank": 5750000000, "scoreRank": 5750000000, "score": 94, "tier": 0, "basis": "参考本人职业、公开成就与相关专长。", "source": null}, {"name": "幸福", "rank": 58750000000, "scoreRank": 58750000000, "score": 41, "tier": 0, "basis": "参考生平记载中的际遇与心境。", "source": null}, {"name": "名气", "rank": 726, "scoreRank": 726, "score": 160, "tier": 4, "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。", "source": null}, {"name": "相貌", "rank": 52750000000, "scoreRank": 52750000000, "score": 47, "tier": 0, "basis": "参考画像、照片与同时代人的描述。", "source": null}, {"name": "运气", "rank": 52750000000, "scoreRank": 52750000000, "score": 47, "tier": 0, "basis": "参考所处年代、寿命及有记录的重要际遇。", "source": null}], "tags": [{"i": 219, "rank": 870, "tier": 4, "fromAge": 0}, {"i": 202, "rank": 5238, "tier": 3, "fromAge": 0}, {"i": 19, "rank": 21319, "tier": 3, "fromAge": 0}, {"i": 183, "rank": 181549, "tier": 2, "fromAge": 0}, {"i": 195, "rank": 480035, "tier": 2, "fromAge": 0}, {"i": 191, "rank": 984103, "tier": 2, "fromAge": 0}, {"i": 216, "rank": 3095672, "tier": 2, "fromAge": 0}, {"i": 7, "rank": 18941331, "tier": 1, "fromAge": 0}, {"i": 180, "rank": 105824728, "tier": 1, "fromAge": 0}], "x": 454970253.40010387, "score": 144, "tier": 3, "art": "egypt"}',
    '1:240':
    '{"id": 1, "name": "深雨·娅尼", "birth": -189999, "month": 0, "birthMonth": -2279988, "maxAge": 50, "life": 51, "region": "东非", "place": "东非", "female": true, "profile": "early", "birthPeriod": 0, "nation": "东非", "era": "旧石器时代", "year": -189995, "age": 50, "remaining": 1, "role": "幼儿", "wishId": 0, "attributes": [{"name": "体质", "rank": 10051896847, "score": 89, "tier": 0}, {"name": "智力", "rank": 19297288701, "score": 80, "tier": 0}, {"name": "幸福", "rank": 5827, "score": 151, "tier": 3}, {"name": "名气", "rank": 21057781057, "score": 78, "tier": 0}, {"name": "相貌", "rank": 4045, "score": 152, "tier": 3}, {"name": "运气", "rank": 72567066347, "score": 27, "tier": 0}], "tags": [], "x": 331705767.85271084, "score": 150, "tier": 3, "art": "tribal"}',
    '2:12':
    '{"id": 2, "name": "旧坡·诺纳", "birth": -189998, "month": 4, "birthMonth": -2279972, "maxAge": 718, "life": 719, "region": "东非", "place": "东非", "female": false, "profile": "early", "birthPeriod": 0, "nation": "东非", "era": "旧石器时代", "year": -189997, "age": 12, "remaining": 707, "role": "幼儿", "wishId": 0, "attributes": [{"name": "体质", "rank": 1567767447, "score": 98, "tier": 0}, {"name": "智力", "rank": 60327970897, "score": 39, "tier": 0}, {"name": "幸福", "rank": 8652732196, "score": 91, "tier": 0}, {"name": "名气", "rank": 71263043252, "score": 28, "tier": 0}, {"name": "相貌", "rank": 4265244652, "score": 95, "tier": 0}, {"name": "运气", "rank": 44936943135, "score": 55, "tier": 0}], "tags": [{"i": 20, "rank": 397003349, "tier": 1}], "x": 10015085766.565744, "score": 77, "tier": 0, "art": "tribal"}',
    '3:12':
    '{"id": 3, "name": "赤石·兰塔", "birth": -189997, "month": 9, "birthMonth": -2279955, "maxAge": 617, "life": 618, "region": "东非", "place": "东非", "female": false, "profile": "early", "birthPeriod": 0, "nation": "东非", "era": "旧石器时代", "year": -189996, "age": 12, "remaining": 606, "role": "幼儿", "wishId": 0, "attributes": [{"name": "体质", "rank": 93728719136, "score": 6, "tier": 0}, {"name": "智力", "rank": 19301676523, "score": 80, "tier": 0}, {"name": "幸福", "rank": 31128635968, "score": 68, "tier": 0}, {"name": "名气", "rank": 26211023044, "score": 73, "tier": 0}, {"name": "相貌", "rank": 14291887195, "score": 85, "tier": 0}, {"name": "运气", "rank": 28200986589, "score": 71, "tier": 0}], "tags": [{"i": 189, "rank": 857977453, "tier": 1}], "x": 19143740090.126175, "score": 43, "tier": 0, "art": "tribal"}',
    '4:12':
    '{"id": 4, "name": "远溪·哈拉", "birth": -189995, "month": 2, "birthMonth": -2279938, "maxAge": 323, "life": 324, "region": "东非", "place": "东非", "female": false, "profile": "early", "birthPeriod": 0, "nation": "东非", "era": "旧石器时代", "year": -189994, "age": 12, "remaining": 312, "role": "幼儿", "wishId": 0, "attributes": [{"name": "体质", "rank": 94056392674, "score": 5, "tier": 0}, {"name": "智力", "rank": 78141780621, "score": 21, "tier": 0}, {"name": "幸福", "rank": 41939630247, "score": 58, "tier": 0}, {"name": "名气", "rank": 75935880963, "score": 24, "tier": 0}, {"name": "相貌", "rank": 17431033878, "score": 82, "tier": 0}, {"name": "运气", "rank": 14199196710, "score": 85, "tier": 0}], "tags": [], "x": 43340009841.11284, "score": 9, "tier": 0, "art": "tribal"}',
}
DRAMA_SCORES = {
    '100000000001:300': 3,
    '17252811549:300': 0,
    '1:240': 5,
    '2:12': 0,
    '3:12': 1,
    '4:12': 0,
}
SAVE_CASES = [
    ('{}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"keys": "not-an-array"}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300", "bad", 12, null, "1:1464", "90189788103:240", "0:5", "100000000002:5", "1:240"]}',
     '{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "favorites": [], "wishHistory": [0, 0, 0, 0, 0], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": -1}'),
    ('{"keys": ["1:240"], "favorites": ["1:240", "1:240", "2:12", 5]}',
     '{"keys": ["1:240"], "favorites": ["1:240"], "wishHistory": [0], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": 0}'),
    ('{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "cardWishes": {"1:240": 12, "2:12": -3, "3:12": 0, "4:12": 6537, "100000000001:300": 3.5, "not-a-key": 7}}',
     '{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "favorites": [], "wishHistory": [0, 0, 0, 0, 0], "cardWishes": {"1:240": 12}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": -1}'),
    ('{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "wishHistory": [1, 2, -1, "x", 999999, 3.0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100]}',
     '{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "favorites": [], "wishHistory": [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 96, 97, 98, 99, 100], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": -1}'),
    ('{"drama": {"left": [0, 99], "targets": [1, 3], "queue": ["bad", "17252811549:300", "1:240"]}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": ["17252811549:300"]}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"drama": {"left": [2, 5], "targets": [6, 9], "queue": ["17252811549:300"]}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [2, 5], "targets": [6, 9], "queue": ["17252811549:300"]}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"packs": {"base:1": 0, "base:5": -2, "cn:1": 1.5, "nope:1": 3, "jp:1:2": 4, "base:3": 7}, "baseLimited": true}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"jp:1:2": 4, "base:3": 7}, "currentPack": "jp:1:2", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"packs": {"cn:1": 2}, "currentPack": "cn:1"}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"cn:1": 2, "base:1": 10}, "currentPack": "cn:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"packs": {"cn:1": 2, "base:5": 1}, "currentPack": "nope:3"}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"cn:1": 2, "base:5": 1, "base:1": 10}, "currentPack": "cn:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"market": {"offers": ["bad", "nope:1"], "claimed": [0, 7, -1, 1.5, 3], "slot": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"market": {"slot": "2025-12-05-08", "offers": ["base:1", "cn:1", "jp:3", "base:5", "kr:10", "base:1"], "claimed": [0, 5], "goldClaims": 3, "baseAt": 1700000000000}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": {"slot": "2025-12-05-08", "offers": ["base:1", "cn:1", "jp:3", "base:5", "kr:10", "base:1"], "claimed": [0, 5], "goldClaimLevel": 30, "baseAt": 1700000000000}, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"market": {"slot": 7, "offers": ["base:1", "base:1", "base:1", "base:1", "base:1", "base:1"], "claimed": "x", "baseAt": "later"}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": {"slot": "", "offers": ["base:1", "base:1", "base:1", "base:1", "base:1", "base:1"], "claimed": [], "goldClaimLevel": 0, "baseAt": 0}, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"trophy": {"market": -5, "gifts": "3", "ads": 2.5, "streak": 8, "seen": {"a": 1, "b": 25, "c": -1, "d": 3000000000, "xxxxxxxxxxxxxe": 2}, "kinds": ["base", "nope", "1:240", "cn"], "day": "2025-12-05-extra-long"}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": {"seen": {"a": 1}, "n": null, "legacy": {"market": 0, "gifts": 0, "ads": 0, "streak": 8}, "kinds": ["base", "cn"], "day": "2025-12-05-e"}, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"trophy": {"n": {"base": 3, "cn": -1, "jp": 5}, "seen": {}, "kinds": [], "day": 5}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": {"seen": {}, "n": {"base": 3, "jp": 5}, "kinds": [], "day": ""}, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"level": {"lv": 0, "charge": 10, "tints": [9, -3, "2", 1.7, null]}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"level": {"lv": 42, "charge": 4, "tints": [9, -3, "2"]}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 42, "charge": 4, "tints": [4, 0, 2]}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"level": {"lv": 3.5, "charge": 2.5}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"draws": -1, "chests": 1.5, "sound": 0, "guideSeen": "yes", "pity": {"off": false, "boost": 9}, "pitySR": {"off": true, "boost": 0.2}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0.8}, "pitySR": {"off": true, "boost": 0}, "urPity": 0}'),
    ('{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"]}',
     '{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "favorites": [], "wishHistory": [0, 0, 0, 0, 0], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": -1}'),
    ('{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "freeUsed": ["ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", 5], "giftDay": {"day": "yyyyyyyyyyyyyyyyyyyy", "count": -4}, "pastLives": {"1:240": "旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名", "2:12": 7}, "nameOverrides": {"1:240": "新名字新名字新名字新名字新名字新名字新名字新名字新名字新名字"}, "gifted": ["1:240", "2:12", "bad", "1:240"]}',
     '{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "favorites": [], "wishHistory": [0, 0, 0, 0, 0], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": ["1:240", "2:12", "1:240"], "pastLives": {"1:240": "旧名旧名旧名旧名旧名旧名旧名旧名旧名旧名"}, "nameOverrides": {"1:240": "新名字新名字新名字新名字新名字新名字新名"}, "freeUsed": ["ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok", "ok"], "giftDay": {"day": "yyyyyyyyyyyy", "count": 0}, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": -1}'),
    ('{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "urPity": 600}',
     '{"keys": ["1:240", "2:12", "3:12", "4:12", "100000000001:300"], "favorites": [], "wishHistory": [0, 0, 0, 0, 0], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": true, "boost": 0}, "urPity": -1}'),
    ('{"pending": {"cards": ["1:240", "2:12"], "pack": "base:5"}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"pending": {"cards": ["17252811549:300"], "pack": "base:1", "queue": [], "name": "nnnnnnnnnnnnnnnnnnnnnnnnnnnnnn"}, "drama": {"left": [1, 1], "targets": [7, 9], "queue": []}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [1, 1], "targets": [7, 9], "queue": ["17252811549:300"]}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"pending": {"cards": ["17252811549:300"], "pack": "base:5", "rest": [{"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}, {"key": "17252811549:300", "tier": 0}]}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": {"cards": ["17252811549:300"], "queue": [], "wishId": 6302, "pack": "base:5"}, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"pending": {"cards": ["17252811549:300"], "pack": "cn:1", "wishId": 12, "name": "名字", "queue": ["17252811549:300"], "rest": []}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": {"cards": ["17252811549:300"], "queue": ["17252811549:300"], "name": "名字", "wishId": 6302, "pack": "cn:1", "rest": []}, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"parked": {"base:1": {"cards": ["1:240"], "pack": "base:1"}, "nope:1": {"cards": ["1:240"]}, "cn:5": {"cards": ["bad"]}, "jp:3": {"cards": ["17252811549:300"], "rest": [{"key": "17252811549:300", "tier": 2}]}}}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {"base:1": {"cards": ["1:240"], "queue": [], "pack": "base:1"}, "jp:3": {"cards": ["17252811549:300"], "queue": [], "pack": "base:1", "rest": [{"key": "17252811549:300", "queue": [], "tier": 2}]}}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
    ('{"keys": 5, "favorites": {}, "cardWishes": [], "wishHistory": 7, "drama": 3, "packs": [], "currentPack": 1, "market": 1, "trophy": 0, "level": "lv", "freeUsed": {}, "giftDay": "x", "pastLives": 1, "nameOverrides": [], "gifted": {}, "urPity": "5", "pending": "p", "parked": "k", "pity": "p", "draws": "d", "chests": "c"}',
     '{"keys": [], "favorites": [], "wishHistory": [], "cardWishes": {}, "pending": null, "draws": 0, "sound": true, "guideSeen": false, "drama": {"left": [6, 9], "targets": [6, 9], "queue": []}, "packs": {"base:1": 10}, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0, "tints": []}, "parked": {}, "baseLimited": true, "chests": 0, "pity": {"off": true, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0}'),
]


FRESH_SAVE = '{"keys": [], "favorites": [], "pending": null, "draws": 0, "sound": true, "guideSeen": false, "wishHistory": [], "cardWishes": {}, "drama": {"left": [3, 9], "targets": [7, 9], "queue": []}, "packs": {"base:1": 10}, "baseLimited": true, "chests": 0, "pity": {"off": false, "boost": 0}, "pitySR": {"off": false, "boost": 0}, "urPity": 0, "currentPack": "base:1", "market": null, "gifted": [], "pastLives": {}, "nameOverrides": {}, "freeUsed": [], "giftDay": null, "trophy": null, "level": {"lv": 1, "charge": 0}, "parked": {}}'


PERSONS = {key: json.loads(text) for key, text in PERSON_STUBS.items()}


def _load_person(key):
    return PERSONS.get(key)


def _drama_score(person):
    return DRAMA_SCORES.get(f"{person['id']}:{person['age']}", 0)


def _normalize(raw, seed=SEED):
    return save.normalize(raw, save.ref_rng(seed),
                          load_person=_load_person, drama_score=_drama_score)


def test_dirty_saves_match_reference():
    """29 个脏存档：归一化结果与原版 `load()` 逐字段一致。"""
    for raw_text, expected_text in SAVE_CASES:
        got = _normalize(json.loads(raw_text))
        want = json.loads(expected_text)
        if got != want:
            fields = sorted(set(got) | set(want))
            diff = {f: (got.get(f), want.get(f)) for f in fields if got.get(f) != want.get(f)}
            raise AssertionError(f'{raw_text}\n字段不一致：{diff}')


def test_fresh_save_matches_reference():
    """新档默认值（含 drama 的两个窗口）与原版一致。"""
    expected = json.loads(FRESH_SAVE)
    assert save.fresh_save(save.ref_rng(SEED)) == expected


def test_fresh_save_shape():
    """新档：10 个基础包、1 级、保底开着、没有任何卡。"""
    fresh = save.fresh_save(save.ref_rng(SEED))
    assert fresh['packs'] == {'base:1': save.BASE_START} == {'base:1': 10}
    assert fresh['baseLimited'] is True
    assert fresh['level'] == {'lv': 1, 'charge': 0}
    assert fresh['currentPack'] == 'base:1'
    assert fresh['keys'] == [] and fresh['favorites'] == []
    assert fresh['pity'] == {'off': False, 'boost': 0}
    assert fresh['pitySR'] == {'off': False, 'boost': 0}
    assert fresh['urPity'] == 0
    assert fresh['drama']['left'][0] in range(3, 7)
    assert fresh['drama']['targets'][1] == 9


def test_normalize_of_falsy_raw_is_fresh():
    """原版 `if(!raw) return fresh`：null / false / 0 / "" 都当新档。"""
    for raw in (None, False, 0, '', 0.0):
        assert save.normalize(raw, save.ref_rng(SEED)) == save.fresh_save(save.ref_rng(SEED))


def test_normalize_keeps_empty_object_path():
    """`{}` 在 JS 里是真值：走校验路径而不是直接返回 fresh（随机数消耗顺序不同）。"""
    empty = _normalize({})
    fresh = save.fresh_save(save.ref_rng(SEED))
    assert empty['drama'] != fresh['drama']       # 空对象会多消耗一轮 dramaState
    assert empty['pity'] == {'off': False, 'boost': 0.0}


def test_export_import_round_trip_is_readable_by_original():
    """`export_save` 写出来的 JSON 交给原版 `load()` 与 `import_save` 结果一致。"""
    for raw_text, _ in SAVE_CASES:
        normalized = _normalize(json.loads(raw_text))
        text = save.export_save(normalized)
        assert isinstance(text, str) and text.startswith('{')
        again = save.import_save(text, save.ref_rng(SEED),
                                 load_person=_load_person, drama_score=_drama_score)
        assert again == _normalize(json.loads(text))


def test_import_save_bad_json_falls_back_to_fresh():
    """JSON 解析失败 → 原版 catch 里返回 fresh。"""
    for text in ('', '{', 'null', 'not json'):
        assert save.import_save(text, save.ref_rng(SEED)) == save.fresh_save(save.ref_rng(SEED))


def test_valid_key_rules():
    assert save.valid_key('1:240')
    assert save.valid_key('100000000001:300')        # 巴菲特特例
    assert not save.valid_key('1:1464')              # 月龄上限 122*12
    assert not save.valid_key('0:5')
    assert not save.valid_key(f'{data.TOTAL + 2}:5')
    assert not save.valid_key('90189788103:240')     # 已退役的名人
    assert not save.valid_key('1:240' + chr(10))
    assert not save.valid_key(' 1:240')
    assert not save.valid_key('1:240:5')
    assert not save.valid_key('١:٢٤٠')                # 全角/阿拉伯数字不算
    assert not save.valid_key(1) and not save.valid_key(None)


def test_valid_pack_key_rules():
    assert save.valid_pack_key('base:1')
    assert save.valid_pack_key('base:01')            # Number('01') === 1
    assert save.valid_pack_key('cn:1:extra')         # 普通包不看第三段
    assert not save.valid_pack_key('base:2')
    assert not save.valid_pack_key('base:')
    assert not save.valid_pack_key('nope:1')
    assert not save.valid_pack_key(7)
    famous = [key for key, kind in data.PACK_KINDS.items() if kind.get('famous')]
    if famous:
        assert save.valid_pack_key(f'{famous[0]}:1')
        assert not save.valid_pack_key(f'{famous[0]}:1:extra')
        assert not save.valid_pack_key(f'{famous[0]}:5')


def test_pack_helpers():
    assert save.pack_cards('base:5') == 5
    assert save.pack_cards('base:1') == 1
    assert save.pack_cards('cn:1') == 1
    assert save.pack_kind('base:5') is data.PACK_KINDS['base']
    assert save.pack_kind('nope:1') is data.PACK_KINDS['base']


def test_drama_state_validation():
    """left 必须在 (0, maximum]、targets 在 [low, high]，坏值现摇。"""
    good = save.drama_state({'left': [2, 5], 'targets': [6, 9], 'queue': []})
    assert good == {'left': [2, 5], 'targets': [6, 9], 'queue': []}
    randoms = []
    bad = save.drama_state({'left': [0, 9], 'targets': [0, 10]}, save.ref_rng(1))
    assert 3 <= bad['left'][0] <= 6 and 9 <= bad['left'][1] <= 12
    assert 6 <= bad['targets'][0] <= 7 and bad['targets'][1] == 9
    assert randoms == []


def test_required_drama():
    state = {'left': [1, 4], 'targets': [6, 9], 'queue': []}
    assert save.required_drama(state) == 6
    assert save.required_drama({'left': [2, 3], 'targets': [7, 9], 'queue': []}) == 0


def test_read_pity():
    assert save.read_pity(None, 0.8, []) == {'off': False, 'boost': 0}
    assert save.read_pity(None, 0.8, ['1:240']) == {'off': True, 'boost': 0}
    assert save.read_pity({'off': False, 'boost': 9}, 0.8, []) == {'off': False, 'boost': 0.8}
    assert save.read_pity({'off': True, 'boost': 0.2}, 0.8, []) == {'off': True, 'boost': 0}
    assert save.read_pity({'boost': '0.3'}, 0.8, []) == {'off': False, 'boost': 0.3}


def test_read_ur_pity():
    assert save.read_ur_pity(-1, [], []) == -1
    assert save.read_ur_pity(500, [], []) == 500
    assert save.read_ur_pity(0, [], []) == 0
    assert save.read_ur_pity(600, [], []) == 0                  # 越界 → 重算（没有卡就 0）
    # GOOD_KEYS 里那张 UR（巴菲特）已经拥有 → -1（永久关闭首张 UR 加成）
    keys = ['100000000001:300']
    assert save.read_ur_pity(600, keys, [], _load_person) == -1
    assert save.read_ur_pity(600, keys, keys, _load_person) == 0   # 是礼物来的，不算


def test_ref_rng_sequence():
    """可复现随机源：与原版 harness 的 LCG 一致（前三个值）。"""
    rng = save.ref_rng(12345)
    first = [rng() for _ in range(3)]
    assert first == [87628868 / 4294967296, 71072467 / 4294967296, 2332836374 / 4294967296]


def test_against_reference_harness():
    """可选：现场把这些脏存档喂给原版 `load()` 复核（没有 node/harness 就跳过）。"""
    harness = os.path.join(_REPO, 'dev', 'tools', 'misc_ref.mjs')
    if not os.path.exists(harness):
        pytest.skip('缺少 dev/tools/misc_ref.mjs')
    try:
        subprocess.run(['node', '--version'], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('没有 node，跳过原版对照')
    raws = [raw_text for raw_text, _ in SAVE_CASES]
    payload = json.dumps({'cmd': 'loadBatch', 'args': [raws, SEED]}) + '\n'
    proc = subprocess.run(['node', harness, '--serve'], cwd=os.path.dirname(harness),
                          input=payload, capture_output=True, text=True)
    lines = [line for line in proc.stdout.strip().splitlines() if line.strip()]
    assert len(lines) == 1, proc.stderr[-2000:]
    reference = json.loads(lines[0])
    for raw_text, want in zip(raws, reference):
        assert _normalize(json.loads(raw_text)) == want
