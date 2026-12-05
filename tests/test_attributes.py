"""attributes.py 的固化验收测试（期望值取自原版引擎的黄金基准）。

样本由 dev/tools/gen_tests.py 从 /home/dsh/100cards/dev/tools/harness_s2.mjs（Node 加载原版）
导出：普通人（含"天赋位"id=1）、名人（手工 profile 与 legacy 两类）。若这些断言失败，
说明数值与原版不再一致——请用 `python dev/tools/engine_check.py` 定位第一个差异字段。
"""

import pytest

from game import attributes as AT
from game.rng import random_for  # noqa: F401  (test_luck_cap 用)

FIXTURES = [
 {
  "kind": "ordinary",
  "id": 1,
  "age": 0,
  "identity": {
   "id": 1,
   "name": "深雨·娅尼",
   "birth": -189999,
   "month": 0,
   "birthMonth": -2279988,
   "maxAge": 50,
   "life": 51,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0
  },
  "role0": "幼儿",
  "year": -189999,
  "gift": {
   "2": 5827,
   "4": 4045
  },
  "aptitude": {
   "ranks": [
    11083666725,
    11704795715,
    5827,
    3643146065,
    4045,
    64449566347
   ],
   "fitness": 89.9481031530128,
   "thinking": 80.70271129896658
  },
  "aptitudeInputs": {
   "ranks": [
    11083666725,
    11704795715,
    5827,
    3643146065,
    4045,
    64449566347
   ],
   "longevityFloor": 0,
   "physical": 87.041282085556,
   "cognitive": 80.76512779163714
  },
  "tags": [],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 10051896847,
    "score": 89,
    "tier": 0
   },
   {
    "name": "智力",
    "rank": 19297288701,
    "score": 80,
    "tier": 0
   },
   {
    "name": "幸福",
    "rank": 5827,
    "score": 151,
    "tier": 3
   },
   {
    "name": "名气",
    "rank": 21057781057,
    "score": 78,
    "tier": 0
   },
   {
    "name": "相貌",
    "rank": 4045,
    "score": 152,
    "tier": 3
   },
   {
    "name": "运气",
    "rank": 72567066347,
    "score": 27,
    "tier": 0
   }
  ],
  "x": 331705767.85271084,
  "score": 150,
  "tier": 3
 },
 {
  "kind": "ordinary",
  "id": 1,
  "age": 25,
  "identity": {
   "id": 1,
   "name": "深雨·娅尼",
   "birth": -189999,
   "month": 0,
   "birthMonth": -2279988,
   "maxAge": 50,
   "life": 51,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0
  },
  "role0": "幼儿",
  "year": -189997,
  "gift": {
   "2": 5827,
   "4": 4045
  },
  "aptitude": {
   "ranks": [
    11083666725,
    11704795715,
    5827,
    3643146065,
    4045,
    64449566347
   ],
   "fitness": 89.9481031530128,
   "thinking": 80.70271129896658
  },
  "aptitudeInputs": {
   "ranks": [
    11083666725,
    11704795715,
    5827,
    3643146065,
    4045,
    64449566347
   ],
   "longevityFloor": 0,
   "physical": 87.041282085556,
   "cognitive": 80.76512779163714
  },
  "tags": [],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 10051896847,
    "score": 89,
    "tier": 0
   },
   {
    "name": "智力",
    "rank": 19297288701,
    "score": 80,
    "tier": 0
   },
   {
    "name": "幸福",
    "rank": 5827,
    "score": 151,
    "tier": 3
   },
   {
    "name": "名气",
    "rank": 21057781057,
    "score": 78,
    "tier": 0
   },
   {
    "name": "相貌",
    "rank": 4045,
    "score": 152,
    "tier": 3
   },
   {
    "name": "运气",
    "rank": 72567066347,
    "score": 27,
    "tier": 0
   }
  ],
  "x": 331705767.85271084,
  "score": 150,
  "tier": 3
 },
 {
  "kind": "ordinary",
  "id": 1,
  "age": 50,
  "identity": {
   "id": 1,
   "name": "深雨·娅尼",
   "birth": -189999,
   "month": 0,
   "birthMonth": -2279988,
   "maxAge": 50,
   "life": 51,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0
  },
  "role0": "幼儿",
  "year": -189995,
  "gift": {
   "2": 5827,
   "4": 4045
  },
  "aptitude": {
   "ranks": [
    11083666725,
    11704795715,
    5827,
    3643146065,
    4045,
    64449566347
   ],
   "fitness": 89.9481031530128,
   "thinking": 80.70271129896658
  },
  "aptitudeInputs": {
   "ranks": [
    11083666725,
    11704795715,
    5827,
    3643146065,
    4045,
    64449566347
   ],
   "longevityFloor": 0,
   "physical": 87.041282085556,
   "cognitive": 80.76512779163714
  },
  "tags": [],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 10051896847,
    "score": 89,
    "tier": 0
   },
   {
    "name": "智力",
    "rank": 19297288701,
    "score": 80,
    "tier": 0
   },
   {
    "name": "幸福",
    "rank": 5827,
    "score": 151,
    "tier": 3
   },
   {
    "name": "名气",
    "rank": 21057781057,
    "score": 78,
    "tier": 0
   },
   {
    "name": "相貌",
    "rank": 4045,
    "score": 152,
    "tier": 3
   },
   {
    "name": "运气",
    "rank": 72567066347,
    "score": 27,
    "tier": 0
   }
  ],
  "x": 331705767.85271084,
  "score": 150,
  "tier": 3
 },
 {
  "kind": "ordinary",
  "id": 12345,
  "age": 0,
  "identity": {
   "id": 12345,
   "name": "南浪·娜达",
   "birth": -179418,
   "month": 0,
   "birthMonth": -2153016,
   "maxAge": 22,
   "life": 23,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0
  },
  "role0": "幼儿",
  "year": -179418,
  "gift": None,
  "aptitude": {
   "ranks": [
    78172748861,
    61721759323,
    12185179615,
    48395247881,
    51049576374,
    13595299971
   ],
   "fitness": 21.947530867058646,
   "thinking": 47.07491157247943
  },
  "aptitudeInputs": {
   "ranks": [
    78172748861,
    61721759323,
    12185179615,
    48395247881,
    51049576374,
    13595299971
   ],
   "longevityFloor": 0,
   "physical": 18.613776101652,
   "cognitive": 47.04339406868857
  },
  "tags": [
   {
    "i": 191,
    "rank": 846598502,
    "tier": 1
   }
  ],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 78052469133,
    "score": 21,
    "tier": 0
   },
   {
    "name": "智力",
    "rank": 52925088428,
    "score": 47,
    "tier": 0
   },
   {
    "name": "幸福",
    "rank": 16032591368,
    "score": 83,
    "tier": 0
   },
   {
    "name": "名气",
    "rank": 64200573796,
    "score": 35,
    "tier": 0
   },
   {
    "name": "相貌",
    "rank": 53153511559,
    "score": 46,
    "tier": 0
   },
   {
    "name": "运气",
    "rank": 52005907656,
    "score": 47,
    "tier": 0
   }
  ],
  "x": 30502982159.411964,
  "score": 20,
  "tier": 0
 },
 {
  "kind": "ordinary",
  "id": 12345,
  "age": 11,
  "identity": {
   "id": 12345,
   "name": "南浪·娜达",
   "birth": -179418,
   "month": 0,
   "birthMonth": -2153016,
   "maxAge": 22,
   "life": 23,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0
  },
  "role0": "幼儿",
  "year": -179418,
  "gift": None,
  "aptitude": {
   "ranks": [
    78172748861,
    61721759323,
    12185179615,
    48395247881,
    51049576374,
    13595299971
   ],
   "fitness": 21.947530867058646,
   "thinking": 47.07491157247943
  },
  "aptitudeInputs": {
   "ranks": [
    78172748861,
    61721759323,
    12185179615,
    48395247881,
    51049576374,
    13595299971
   ],
   "longevityFloor": 0,
   "physical": 18.613776101652,
   "cognitive": 47.04339406868857
  },
  "tags": [
   {
    "i": 191,
    "rank": 846598502,
    "tier": 1
   }
  ],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 78052469133,
    "score": 21,
    "tier": 0
   },
   {
    "name": "智力",
    "rank": 52925088428,
    "score": 47,
    "tier": 0
   },
   {
    "name": "幸福",
    "rank": 16032591368,
    "score": 83,
    "tier": 0
   },
   {
    "name": "名气",
    "rank": 64200573796,
    "score": 35,
    "tier": 0
   },
   {
    "name": "相貌",
    "rank": 53153511559,
    "score": 46,
    "tier": 0
   },
   {
    "name": "运气",
    "rank": 52005907656,
    "score": 47,
    "tier": 0
   }
  ],
  "x": 30502982159.411964,
  "score": 20,
  "tier": 0
 },
 {
  "kind": "ordinary",
  "id": 12345,
  "age": 22,
  "identity": {
   "id": 12345,
   "name": "南浪·娜达",
   "birth": -179418,
   "month": 0,
   "birthMonth": -2153016,
   "maxAge": 22,
   "life": 23,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0
  },
  "role0": "幼儿",
  "year": -179417,
  "gift": None,
  "aptitude": {
   "ranks": [
    78172748861,
    61721759323,
    12185179615,
    48395247881,
    51049576374,
    13595299971
   ],
   "fitness": 21.947530867058646,
   "thinking": 47.07491157247943
  },
  "aptitudeInputs": {
   "ranks": [
    78172748861,
    61721759323,
    12185179615,
    48395247881,
    51049576374,
    13595299971
   ],
   "longevityFloor": 0,
   "physical": 18.613776101652,
   "cognitive": 47.04339406868857
  },
  "tags": [
   {
    "i": 191,
    "rank": 846598502,
    "tier": 1
   }
  ],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 78052469133,
    "score": 21,
    "tier": 0
   },
   {
    "name": "智力",
    "rank": 52925088428,
    "score": 47,
    "tier": 0
   },
   {
    "name": "幸福",
    "rank": 16032591368,
    "score": 83,
    "tier": 0
   },
   {
    "name": "名气",
    "rank": 64200573796,
    "score": 35,
    "tier": 0
   },
   {
    "name": "相貌",
    "rank": 53153511559,
    "score": 46,
    "tier": 0
   },
   {
    "name": "运气",
    "rank": 52005907656,
    "score": 47,
    "tier": 0
   }
  ],
  "x": 30502982159.411964,
  "score": 20,
  "tier": 0
 },
 {
  "kind": "famous",
  "id": 19267052780,
  "age": 0,
  "identity": {
   "id": 19267052780,
   "name": "萨尔贡",
   "birth": -2299,
   "month": 6,
   "birthMonth": -27582,
   "maxAge": 1019,
   "life": 1020,
   "region": "西亚",
   "place": "伊拉克",
   "female": False,
   "profile": "westAncient",
   "historical": {
    "category": "国家或政府首脑",
    "categoryIndex": 2,
    "title": "君主",
    "originalName": "Sargon of Akkad",
    "qid": "Q199461",
    "country": "IQ",
    "birthDetail": 0,
    "birthDay": 0,
    "deathDetail": 0,
    "looksEstimate": None,
    "happyEstimate": None,
    "occupation": "POLITICIAN",
    "tags": [
     {
      "i": 217,
      "rank": 213,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 181,
      "rank": 1771,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 11,
      "rank": 16572,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 202,
      "rank": 1024082,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 19,
      "rank": 1545159,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 182,
      "rank": 13817679,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 191,
      "rank": 43705674,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 218,
      "rank": 208083825,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": [
     {
      "i": 211,
      "rank": 69781,
      "tier": 3
     },
     {
      "i": 190,
      "rank": 77700,
      "tier": 3
     },
     {
      "i": 12,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 209,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 210,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 7,
      "rank": 508817,
      "tier": 2
     },
     {
      "i": 8,
      "rank": 2004487,
      "tier": 2
     }
    ]
   }
  },
  "role0": "幼儿",
  "year": -2299,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 217,
    "rank": 213,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 181,
    "rank": 1771,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 11,
    "rank": 16572,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 202,
    "rank": 1024082,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 19,
    "rank": 1545159,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 182,
    "rank": 13817679,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 191,
    "rank": 43705674,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 218,
    "rank": 208083825,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 30750000000,
    "scoreRank": 30750000000,
    "score": 69,
    "tier": 0,
    "basis": "参考生平寿命、职业的身体要求与相关专长。",
    "source": None
   },
   {
    "name": "智力",
    "rank": 13750000000,
    "scoreRank": 13750000000,
    "score": 86,
    "tier": 0,
    "basis": "参考本人职业、公开成就与相关专长。",
    "source": None
   },
   {
    "name": "幸福",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "参考生平记载中的际遇与心境。",
    "source": None
   },
   {
    "name": "名气",
    "rank": 1043,
    "scoreRank": 1043,
    "score": 158,
    "tier": 3,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 41750000000,
    "scoreRank": 41750000000,
    "score": 58,
    "tier": 0,
    "basis": "参考画像、照片与同时代人的描述。",
    "source": None
   },
   {
    "name": "运气",
    "rank": 34750000000,
    "scoreRank": 34750000000,
    "score": 65,
    "tier": 0,
    "basis": "参考所处年代、寿命及有记录的重要际遇。",
    "source": None
   }
  ],
  "x": 441225718.476608,
  "score": 144,
  "tier": 3
 },
 {
  "kind": "famous",
  "id": 19267052780,
  "age": 509,
  "identity": {
   "id": 19267052780,
   "name": "萨尔贡",
   "birth": -2299,
   "month": 6,
   "birthMonth": -27582,
   "maxAge": 1019,
   "life": 1020,
   "region": "西亚",
   "place": "伊拉克",
   "female": False,
   "profile": "westAncient",
   "historical": {
    "category": "国家或政府首脑",
    "categoryIndex": 2,
    "title": "君主",
    "originalName": "Sargon of Akkad",
    "qid": "Q199461",
    "country": "IQ",
    "birthDetail": 0,
    "birthDay": 0,
    "deathDetail": 0,
    "looksEstimate": None,
    "happyEstimate": None,
    "occupation": "POLITICIAN",
    "tags": [
     {
      "i": 217,
      "rank": 213,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 181,
      "rank": 1771,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 11,
      "rank": 16572,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 202,
      "rank": 1024082,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 19,
      "rank": 1545159,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 182,
      "rank": 13817679,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 191,
      "rank": 43705674,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 218,
      "rank": 208083825,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": [
     {
      "i": 211,
      "rank": 69781,
      "tier": 3
     },
     {
      "i": 190,
      "rank": 77700,
      "tier": 3
     },
     {
      "i": 12,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 209,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 210,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 7,
      "rank": 508817,
      "tier": 2
     },
     {
      "i": 8,
      "rank": 2004487,
      "tier": 2
     }
    ]
   }
  },
  "role0": "君主",
  "year": -2257,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 217,
    "rank": 213,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 181,
    "rank": 1771,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 11,
    "rank": 16572,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 202,
    "rank": 1024082,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 19,
    "rank": 1545159,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 182,
    "rank": 13817679,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 191,
    "rank": 43705674,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 218,
    "rank": 208083825,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "君主",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 30750000000,
    "scoreRank": 30750000000,
    "score": 69,
    "tier": 0,
    "basis": "参考生平寿命、职业的身体要求与相关专长。",
    "source": None
   },
   {
    "name": "智力",
    "rank": 13750000000,
    "scoreRank": 13750000000,
    "score": 86,
    "tier": 0,
    "basis": "参考本人职业、公开成就与相关专长。",
    "source": None
   },
   {
    "name": "幸福",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "参考生平记载中的际遇与心境。",
    "source": None
   },
   {
    "name": "名气",
    "rank": 1043,
    "scoreRank": 1043,
    "score": 158,
    "tier": 3,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 41750000000,
    "scoreRank": 41750000000,
    "score": 58,
    "tier": 0,
    "basis": "参考画像、照片与同时代人的描述。",
    "source": None
   },
   {
    "name": "运气",
    "rank": 34750000000,
    "scoreRank": 34750000000,
    "score": 65,
    "tier": 0,
    "basis": "参考所处年代、寿命及有记录的重要际遇。",
    "source": None
   }
  ],
  "x": 441225718.476608,
  "score": 144,
  "tier": 3
 },
 {
  "kind": "famous",
  "id": 19267052780,
  "age": 1019,
  "identity": {
   "id": 19267052780,
   "name": "萨尔贡",
   "birth": -2299,
   "month": 6,
   "birthMonth": -27582,
   "maxAge": 1019,
   "life": 1020,
   "region": "西亚",
   "place": "伊拉克",
   "female": False,
   "profile": "westAncient",
   "historical": {
    "category": "国家或政府首脑",
    "categoryIndex": 2,
    "title": "君主",
    "originalName": "Sargon of Akkad",
    "qid": "Q199461",
    "country": "IQ",
    "birthDetail": 0,
    "birthDay": 0,
    "deathDetail": 0,
    "looksEstimate": None,
    "happyEstimate": None,
    "occupation": "POLITICIAN",
    "tags": [
     {
      "i": 217,
      "rank": 213,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 181,
      "rank": 1771,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 11,
      "rank": 16572,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 202,
      "rank": 1024082,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 19,
      "rank": 1545159,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 182,
      "rank": 13817679,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 191,
      "rank": 43705674,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 218,
      "rank": 208083825,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": [
     {
      "i": 211,
      "rank": 69781,
      "tier": 3
     },
     {
      "i": 190,
      "rank": 77700,
      "tier": 3
     },
     {
      "i": 12,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 209,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 210,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 7,
      "rank": 508817,
      "tier": 2
     },
     {
      "i": 8,
      "rank": 2004487,
      "tier": 2
     }
    ]
   }
  },
  "role0": "君主",
  "year": -2214,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 217,
    "rank": 213,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 181,
    "rank": 1771,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 11,
    "rank": 16572,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 202,
    "rank": 1024082,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 19,
    "rank": 1545159,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 182,
    "rank": 13817679,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 191,
    "rank": 43705674,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 218,
    "rank": 208083825,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "君主",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 30750000000,
    "scoreRank": 30750000000,
    "score": 69,
    "tier": 0,
    "basis": "参考生平寿命、职业的身体要求与相关专长。",
    "source": None
   },
   {
    "name": "智力",
    "rank": 13750000000,
    "scoreRank": 13750000000,
    "score": 86,
    "tier": 0,
    "basis": "参考本人职业、公开成就与相关专长。",
    "source": None
   },
   {
    "name": "幸福",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "参考生平记载中的际遇与心境。",
    "source": None
   },
   {
    "name": "名气",
    "rank": 1043,
    "scoreRank": 1043,
    "score": 158,
    "tier": 3,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 41750000000,
    "scoreRank": 41750000000,
    "score": 58,
    "tier": 0,
    "basis": "参考画像、照片与同时代人的描述。",
    "source": None
   },
   {
    "name": "运气",
    "rank": 34750000000,
    "scoreRank": 34750000000,
    "score": 65,
    "tier": 0,
    "basis": "参考所处年代、寿命及有记录的重要际遇。",
    "source": None
   }
  ],
  "x": 441225718.476608,
  "score": 144,
  "tier": 3
 },
 {
  "kind": "famous",
  "id": 22766129001,
  "age": 0,
  "identity": {
   "id": 22766129001,
   "name": "汉谟拉比",
   "birth": -1809,
   "month": 6,
   "birthMonth": -21702,
   "maxAge": 719,
   "life": 720,
   "region": "西亚",
   "place": "伊拉克",
   "female": False,
   "profile": "westAncient",
   "historical": {
    "category": "国家或政府首脑",
    "categoryIndex": 2,
    "title": "国王",
    "originalName": "Hammurabi",
    "qid": "Q36359",
    "country": "IQ",
    "birthDetail": 0,
    "birthDay": 0,
    "deathDetail": 0,
    "looksEstimate": None,
    "happyEstimate": None,
    "occupation": "POLITICIAN",
    "tags": [
     {
      "i": 199,
      "rank": 505,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 189,
      "rank": 927,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 216,
      "rank": 1178,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 181,
      "rank": 6210,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 219,
      "rank": 12533,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 202,
      "rank": 32298,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 203,
      "rank": 1546064,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 190,
      "rank": 5030194,
      "tier": 2,
      "fromAge": 252
     },
     {
      "i": 204,
      "rank": 5261938,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 217,
      "rank": 12110174,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 7,
      "rank": 32758447,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 19,
      "rank": 57768197,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 5,
      "rank": 216708150,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 183,
      "rank": 442354350,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 179,
      "rank": 484050132,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": [
     {
      "i": 211,
      "rank": 90002,
      "tier": 3
     },
     {
      "i": 190,
      "rank": 97921,
      "tier": 3
     },
     {
      "i": 12,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 210,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 8,
      "rank": 6185895,
      "tier": 2
     },
     {
      "i": 7,
      "rank": 6372881,
      "tier": 2
     },
     {
      "i": 209,
      "rank": 7351653,
      "tier": 2
     }
    ]
   }
  },
  "role0": "幼儿",
  "year": -1809,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 199,
    "rank": 505,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 189,
    "rank": 927,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 216,
    "rank": 1178,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 181,
    "rank": 6210,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 219,
    "rank": 12533,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 202,
    "rank": 32298,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 203,
    "rank": 1546064,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 190,
    "rank": 5030194,
    "tier": 2,
    "fromAge": 252
   },
   {
    "i": 204,
    "rank": 5261938,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 217,
    "rank": 12110174,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 7,
    "rank": 32758447,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 19,
    "rank": 57768197,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 5,
    "rank": 216708150,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 183,
    "rank": 442354350,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 179,
    "rank": 484050132,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 42750000000,
    "scoreRank": 42750000000,
    "score": 57,
    "tier": 0,
    "basis": "参考生平寿命、职业的身体要求与相关专长。",
    "source": None
   },
   {
    "name": "智力",
    "rank": 13750000000,
    "scoreRank": 13750000000,
    "score": 86,
    "tier": 0,
    "basis": "参考本人职业、公开成就与相关专长。",
    "source": None
   },
   {
    "name": "幸福",
    "rank": 49750000000,
    "scoreRank": 49750000000,
    "score": 50,
    "tier": 0,
    "basis": "参考生平记载中的际遇与心境。",
    "source": None
   },
   {
    "name": "名气",
    "rank": 128,
    "scoreRank": 128,
    "score": 167,
    "tier": 4,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 50750000000,
    "scoreRank": 50750000000,
    "score": 49,
    "tier": 0,
    "basis": "参考画像、照片与同时代人的描述。",
    "source": None
   },
   {
    "name": "运气",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "参考所处年代、寿命及有记录的重要际遇。",
    "source": None
   }
  ],
  "x": 373732256.7348408,
  "score": 148,
  "tier": 3
 },
 {
  "kind": "famous",
  "id": 22766129001,
  "age": 359,
  "identity": {
   "id": 22766129001,
   "name": "汉谟拉比",
   "birth": -1809,
   "month": 6,
   "birthMonth": -21702,
   "maxAge": 719,
   "life": 720,
   "region": "西亚",
   "place": "伊拉克",
   "female": False,
   "profile": "westAncient",
   "historical": {
    "category": "国家或政府首脑",
    "categoryIndex": 2,
    "title": "国王",
    "originalName": "Hammurabi",
    "qid": "Q36359",
    "country": "IQ",
    "birthDetail": 0,
    "birthDay": 0,
    "deathDetail": 0,
    "looksEstimate": None,
    "happyEstimate": None,
    "occupation": "POLITICIAN",
    "tags": [
     {
      "i": 199,
      "rank": 505,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 189,
      "rank": 927,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 216,
      "rank": 1178,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 181,
      "rank": 6210,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 219,
      "rank": 12533,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 202,
      "rank": 32298,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 203,
      "rank": 1546064,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 190,
      "rank": 5030194,
      "tier": 2,
      "fromAge": 252
     },
     {
      "i": 204,
      "rank": 5261938,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 217,
      "rank": 12110174,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 7,
      "rank": 32758447,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 19,
      "rank": 57768197,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 5,
      "rank": 216708150,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 183,
      "rank": 442354350,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 179,
      "rank": 484050132,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": [
     {
      "i": 211,
      "rank": 90002,
      "tier": 3
     },
     {
      "i": 190,
      "rank": 97921,
      "tier": 3
     },
     {
      "i": 12,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 210,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 8,
      "rank": 6185895,
      "tier": 2
     },
     {
      "i": 7,
      "rank": 6372881,
      "tier": 2
     },
     {
      "i": 209,
      "rank": 7351653,
      "tier": 2
     }
    ]
   }
  },
  "role0": "国王",
  "year": -1779,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 199,
    "rank": 505,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 189,
    "rank": 927,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 216,
    "rank": 1178,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 181,
    "rank": 6210,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 219,
    "rank": 12533,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 202,
    "rank": 32298,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 203,
    "rank": 1546064,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 190,
    "rank": 5030194,
    "tier": 2,
    "fromAge": 252
   },
   {
    "i": 204,
    "rank": 5261938,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 217,
    "rank": 12110174,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 7,
    "rank": 32758447,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 19,
    "rank": 57768197,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 5,
    "rank": 216708150,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 183,
    "rank": 442354350,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 179,
    "rank": 484050132,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "国王",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 42750000000,
    "scoreRank": 42750000000,
    "score": 57,
    "tier": 0,
    "basis": "参考生平寿命、职业的身体要求与相关专长。",
    "source": None
   },
   {
    "name": "智力",
    "rank": 13750000000,
    "scoreRank": 13750000000,
    "score": 86,
    "tier": 0,
    "basis": "参考本人职业、公开成就与相关专长。",
    "source": None
   },
   {
    "name": "幸福",
    "rank": 49750000000,
    "scoreRank": 49750000000,
    "score": 50,
    "tier": 0,
    "basis": "参考生平记载中的际遇与心境。",
    "source": None
   },
   {
    "name": "名气",
    "rank": 128,
    "scoreRank": 128,
    "score": 167,
    "tier": 4,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 50750000000,
    "scoreRank": 50750000000,
    "score": 49,
    "tier": 0,
    "basis": "参考画像、照片与同时代人的描述。",
    "source": None
   },
   {
    "name": "运气",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "参考所处年代、寿命及有记录的重要际遇。",
    "source": None
   }
  ],
  "x": 373732256.7348408,
  "score": 148,
  "tier": 3
 },
 {
  "kind": "famous",
  "id": 22766129001,
  "age": 719,
  "identity": {
   "id": 22766129001,
   "name": "汉谟拉比",
   "birth": -1809,
   "month": 6,
   "birthMonth": -21702,
   "maxAge": 719,
   "life": 720,
   "region": "西亚",
   "place": "伊拉克",
   "female": False,
   "profile": "westAncient",
   "historical": {
    "category": "国家或政府首脑",
    "categoryIndex": 2,
    "title": "国王",
    "originalName": "Hammurabi",
    "qid": "Q36359",
    "country": "IQ",
    "birthDetail": 0,
    "birthDay": 0,
    "deathDetail": 0,
    "looksEstimate": None,
    "happyEstimate": None,
    "occupation": "POLITICIAN",
    "tags": [
     {
      "i": 199,
      "rank": 505,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 189,
      "rank": 927,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 216,
      "rank": 1178,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 181,
      "rank": 6210,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 219,
      "rank": 12533,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 202,
      "rank": 32298,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 203,
      "rank": 1546064,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 190,
      "rank": 5030194,
      "tier": 2,
      "fromAge": 252
     },
     {
      "i": 204,
      "rank": 5261938,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 217,
      "rank": 12110174,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 7,
      "rank": 32758447,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 19,
      "rank": 57768197,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 5,
      "rank": 216708150,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 183,
      "rank": 442354350,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 179,
      "rank": 484050132,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": [
     {
      "i": 211,
      "rank": 90002,
      "tier": 3
     },
     {
      "i": 190,
      "rank": 97921,
      "tier": 3
     },
     {
      "i": 12,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 210,
      "rank": 100001,
      "tier": 2
     },
     {
      "i": 8,
      "rank": 6185895,
      "tier": 2
     },
     {
      "i": 7,
      "rank": 6372881,
      "tier": 2
     },
     {
      "i": 209,
      "rank": 7351653,
      "tier": 2
     }
    ]
   }
  },
  "role0": "国王",
  "year": -1749,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 199,
    "rank": 505,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 189,
    "rank": 927,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 216,
    "rank": 1178,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 181,
    "rank": 6210,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 219,
    "rank": 12533,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 202,
    "rank": 32298,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 203,
    "rank": 1546064,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 190,
    "rank": 5030194,
    "tier": 2,
    "fromAge": 252
   },
   {
    "i": 204,
    "rank": 5261938,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 217,
    "rank": 12110174,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 7,
    "rank": 32758447,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 19,
    "rank": 57768197,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 5,
    "rank": 216708150,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 183,
    "rank": 442354350,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 179,
    "rank": 484050132,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "国王",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 42750000000,
    "scoreRank": 42750000000,
    "score": 57,
    "tier": 0,
    "basis": "参考生平寿命、职业的身体要求与相关专长。",
    "source": None
   },
   {
    "name": "智力",
    "rank": 13750000000,
    "scoreRank": 13750000000,
    "score": 86,
    "tier": 0,
    "basis": "参考本人职业、公开成就与相关专长。",
    "source": None
   },
   {
    "name": "幸福",
    "rank": 49750000000,
    "scoreRank": 49750000000,
    "score": 50,
    "tier": 0,
    "basis": "参考生平记载中的际遇与心境。",
    "source": None
   },
   {
    "name": "名气",
    "rank": 128,
    "scoreRank": 128,
    "score": 167,
    "tier": 4,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 50750000000,
    "scoreRank": 50750000000,
    "score": 49,
    "tier": 0,
    "basis": "参考画像、照片与同时代人的描述。",
    "source": None
   },
   {
    "name": "运气",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "参考所处年代、寿命及有记录的重要际遇。",
    "source": None
   }
  ],
  "x": 373732256.7348408,
  "score": 148,
  "tier": 3
 },
 {
  "kind": "famous",
  "id": 100000000001,
  "age": 0,
  "identity": {
   "id": 100000000001,
   "name": "沃伦·巴菲特",
   "birth": 1930,
   "month": 7,
   "birthMonth": 23167,
   "maxAge": 1154,
   "life": 1155,
   "region": "美洲",
   "place": "美国",
   "female": False,
   "profile": "north",
   "historical": {
    "category": "其他历史名人",
    "categoryIndex": 6,
    "title": "投资家",
    "originalName": "Warren Buffett",
    "qid": "Q47213",
    "country": "US",
    "birthDetail": 8,
    "birthDay": 30,
    "deathDetail": 12,
    "looksEstimate": 52,
    "happyEstimate": 75,
    "occupation": "BUSINESSPERSON",
    "tags": [
     {
      "i": 89,
      "rank": 6,
      "tier": 4,
      "fromAge": 132
     },
     {
      "i": 202,
      "rank": 35,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 6,
      "rank": 102,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 91,
      "rank": 2729,
      "tier": 3,
      "fromAge": 216
     },
     {
      "i": 19,
      "rank": 8194,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 189,
      "rank": 16371,
      "tier": 3,
      "fromAge": 204
     },
     {
      "i": 86,
      "rank": 59890,
      "tier": 3,
      "fromAge": 228
     },
     {
      "i": 214,
      "rank": 217943,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 79,
      "rank": 765312,
      "tier": 2,
      "fromAge": 252
     },
     {
      "i": 217,
      "rank": 2934784,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 212,
      "rank": 29834183,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 207,
      "rank": 117462083,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": None
   }
  },
  "role0": "幼儿",
  "year": 1930,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 89,
    "rank": 6,
    "tier": 4,
    "fromAge": 132
   },
   {
    "i": 202,
    "rank": 35,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 6,
    "rank": 102,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 91,
    "rank": 2729,
    "tier": 3,
    "fromAge": 216
   },
   {
    "i": 19,
    "rank": 8194,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 189,
    "rank": 16371,
    "tier": 3,
    "fromAge": 204
   },
   {
    "i": 86,
    "rank": 59890,
    "tier": 3,
    "fromAge": 228
   },
   {
    "i": 214,
    "rank": 217943,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 79,
    "rank": 765312,
    "tier": 2,
    "fromAge": 252
   },
   {
    "i": 217,
    "rank": 2934784,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 212,
    "rank": 29834183,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 207,
    "rank": 117462083,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "幼儿",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 16750000000,
    "scoreRank": 16750000000,
    "score": 83,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "智力",
    "rank": 1995,
    "scoreRank": 1995,
    "score": 156,
    "tier": 3,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "幸福",
    "rank": 24750000000,
    "scoreRank": 24750000000,
    "score": 75,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "名气",
    "rank": 937,
    "scoreRank": 937,
    "score": 159,
    "tier": 4,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "运气",
    "rank": 100000000,
    "scoreRank": 100000000,
    "score": 109,
    "tier": 1,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   }
  ],
  "x": 145180810.05453587,
  "score": 169,
  "tier": 4
 },
 {
  "kind": "famous",
  "id": 100000000001,
  "age": 577,
  "identity": {
   "id": 100000000001,
   "name": "沃伦·巴菲特",
   "birth": 1930,
   "month": 7,
   "birthMonth": 23167,
   "maxAge": 1154,
   "life": 1155,
   "region": "美洲",
   "place": "美国",
   "female": False,
   "profile": "north",
   "historical": {
    "category": "其他历史名人",
    "categoryIndex": 6,
    "title": "投资家",
    "originalName": "Warren Buffett",
    "qid": "Q47213",
    "country": "US",
    "birthDetail": 8,
    "birthDay": 30,
    "deathDetail": 12,
    "looksEstimate": 52,
    "happyEstimate": 75,
    "occupation": "BUSINESSPERSON",
    "tags": [
     {
      "i": 89,
      "rank": 6,
      "tier": 4,
      "fromAge": 132
     },
     {
      "i": 202,
      "rank": 35,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 6,
      "rank": 102,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 91,
      "rank": 2729,
      "tier": 3,
      "fromAge": 216
     },
     {
      "i": 19,
      "rank": 8194,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 189,
      "rank": 16371,
      "tier": 3,
      "fromAge": 204
     },
     {
      "i": 86,
      "rank": 59890,
      "tier": 3,
      "fromAge": 228
     },
     {
      "i": 214,
      "rank": 217943,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 79,
      "rank": 765312,
      "tier": 2,
      "fromAge": 252
     },
     {
      "i": 217,
      "rank": 2934784,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 212,
      "rank": 29834183,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 207,
      "rank": 117462083,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": None
   }
  },
  "role0": "投资家",
  "year": 1978,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 89,
    "rank": 6,
    "tier": 4,
    "fromAge": 132
   },
   {
    "i": 202,
    "rank": 35,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 6,
    "rank": 102,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 91,
    "rank": 2729,
    "tier": 3,
    "fromAge": 216
   },
   {
    "i": 19,
    "rank": 8194,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 189,
    "rank": 16371,
    "tier": 3,
    "fromAge": 204
   },
   {
    "i": 86,
    "rank": 59890,
    "tier": 3,
    "fromAge": 228
   },
   {
    "i": 214,
    "rank": 217943,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 79,
    "rank": 765312,
    "tier": 2,
    "fromAge": 252
   },
   {
    "i": 217,
    "rank": 2934784,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 212,
    "rank": 29834183,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 207,
    "rank": 117462083,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "投资家",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 16750000000,
    "scoreRank": 16750000000,
    "score": 83,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "智力",
    "rank": 1995,
    "scoreRank": 1995,
    "score": 156,
    "tier": 3,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "幸福",
    "rank": 24750000000,
    "scoreRank": 24750000000,
    "score": 75,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "名气",
    "rank": 937,
    "scoreRank": 937,
    "score": 159,
    "tier": 4,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "运气",
    "rank": 100000000,
    "scoreRank": 100000000,
    "score": 109,
    "tier": 1,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   }
  ],
  "x": 145180810.05453587,
  "score": 169,
  "tier": 4
 },
 {
  "kind": "famous",
  "id": 100000000001,
  "age": 1154,
  "identity": {
   "id": 100000000001,
   "name": "沃伦·巴菲特",
   "birth": 1930,
   "month": 7,
   "birthMonth": 23167,
   "maxAge": 1154,
   "life": 1155,
   "region": "美洲",
   "place": "美国",
   "female": False,
   "profile": "north",
   "historical": {
    "category": "其他历史名人",
    "categoryIndex": 6,
    "title": "投资家",
    "originalName": "Warren Buffett",
    "qid": "Q47213",
    "country": "US",
    "birthDetail": 8,
    "birthDay": 30,
    "deathDetail": 12,
    "looksEstimate": 52,
    "happyEstimate": 75,
    "occupation": "BUSINESSPERSON",
    "tags": [
     {
      "i": 89,
      "rank": 6,
      "tier": 4,
      "fromAge": 132
     },
     {
      "i": 202,
      "rank": 35,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 6,
      "rank": 102,
      "tier": 4,
      "fromAge": 0
     },
     {
      "i": 91,
      "rank": 2729,
      "tier": 3,
      "fromAge": 216
     },
     {
      "i": 19,
      "rank": 8194,
      "tier": 3,
      "fromAge": 0
     },
     {
      "i": 189,
      "rank": 16371,
      "tier": 3,
      "fromAge": 204
     },
     {
      "i": 86,
      "rank": 59890,
      "tier": 3,
      "fromAge": 228
     },
     {
      "i": 214,
      "rank": 217943,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 79,
      "rank": 765312,
      "tier": 2,
      "fromAge": 252
     },
     {
      "i": 217,
      "rank": 2934784,
      "tier": 2,
      "fromAge": 0
     },
     {
      "i": 212,
      "rank": 29834183,
      "tier": 1,
      "fromAge": 0
     },
     {
      "i": 207,
      "rank": 117462083,
      "tier": 1,
      "fromAge": 0
     }
    ],
    "attributeTags": None
   }
  },
  "role0": "投资家",
  "year": 2026,
  "gift": None,
  "aptitude": None,
  "aptitudeInputs": None,
  "tags": [
   {
    "i": 89,
    "rank": 6,
    "tier": 4,
    "fromAge": 132
   },
   {
    "i": 202,
    "rank": 35,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 6,
    "rank": 102,
    "tier": 4,
    "fromAge": 0
   },
   {
    "i": 91,
    "rank": 2729,
    "tier": 3,
    "fromAge": 216
   },
   {
    "i": 19,
    "rank": 8194,
    "tier": 3,
    "fromAge": 0
   },
   {
    "i": 189,
    "rank": 16371,
    "tier": 3,
    "fromAge": 204
   },
   {
    "i": 86,
    "rank": 59890,
    "tier": 3,
    "fromAge": 228
   },
   {
    "i": 214,
    "rank": 217943,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 79,
    "rank": 765312,
    "tier": 2,
    "fromAge": 252
   },
   {
    "i": 217,
    "rank": 2934784,
    "tier": 2,
    "fromAge": 0
   },
   {
    "i": 212,
    "rank": 29834183,
    "tier": 1,
    "fromAge": 0
   },
   {
    "i": 207,
    "rank": 117462083,
    "tier": 1,
    "fromAge": 0
   }
  ],
  "career": {
   "role": "投资家",
   "urban": False
  },
  "attributes": [
   {
    "name": "体质",
    "rank": 16750000000,
    "scoreRank": 16750000000,
    "score": 83,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "智力",
    "rank": 1995,
    "scoreRank": 1995,
    "score": 156,
    "tier": 3,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "幸福",
    "rank": 24750000000,
    "scoreRank": 24750000000,
    "score": 75,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "名气",
    "rank": 937,
    "scoreRank": 937,
    "score": 159,
    "tier": 4,
    "basis": "参考 Pantheon 历史知名度及在人物卡名单中的次序。",
    "source": None
   },
   {
    "name": "相貌",
    "rank": 47750000000,
    "scoreRank": 47750000000,
    "score": 52,
    "tier": 0,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   },
   {
    "name": "运气",
    "rank": 100000000,
    "scoreRank": 100000000,
    "score": 109,
    "tier": 1,
    "basis": "结合其长期投资、经营和慈善事迹设计的游戏数值。",
    "source": "https://www.berkshirehathaway.com/news/dec0126.pdf"
   }
  ],
  "x": 145180810.05453587,
  "score": 169,
  "tier": 4
 }
]

SPECIAL = {
 "identity": {
  "id": 11451419198,
  "name": "赤松·苏都",
  "birth": -4276,
  "month": 0,
  "birthMonth": -51312,
  "maxAge": 732,
  "life": 732,
  "region": "东南亚",
  "place": "东南亚",
  "female": False,
  "profile": "early",
  "birthPeriod": 2
 },
 "spec": {
  "age": 288,
  "life": 732,
  "role": "说书人",
  "attr": [
   88,
   96,
   118,
   152,
   128,
   92
  ],
  "tags": [
   [
    "讲故事",
    4
   ],
   [
    "舞蹈",
    4
   ],
   [
    "歌唱",
    3
   ],
   [
    "运动模仿",
    3
   ],
   [
    "感染力",
    3
   ],
   [
    "口音模仿",
    2
   ],
   [
    "情绪感知",
    2
   ],
   [
    "幽默感",
    2
   ]
  ]
 },
 "expected": {
  "attributes": [
   {
    "name": "体质",
    "rank": 11750000000,
    "score": 88,
    "tier": 0,
    "scoreRank": 11750000000
   },
   {
    "name": "智力",
    "rank": 3750000000,
    "score": 96,
    "tier": 0,
    "scoreRank": 3750000000
   },
   {
    "name": "幸福",
    "rank": 12589254,
    "score": 118,
    "tier": 1,
    "scoreRank": 12589254
   },
   {
    "name": "名气",
    "rank": 5011,
    "score": 152,
    "tier": 3,
    "scoreRank": 5011
   },
   {
    "name": "相貌",
    "rank": 1258925,
    "score": 128,
    "tier": 2,
    "scoreRank": 1258925
   },
   {
    "name": "运气",
    "rank": 7750000000,
    "score": 92,
    "tier": 0,
    "scoreRank": 7750000000
   }
  ],
  "tags": [
   {
    "i": 71,
    "rank": 300,
    "tier": 4
   },
   {
    "i": 70,
    "rank": 279,
    "tier": 4
   },
   {
    "i": 69,
    "rank": 26000,
    "tier": 3
   },
   {
    "i": 23,
    "rank": 24000,
    "tier": 3
   },
   {
    "i": 213,
    "rank": 21999,
    "tier": 3
   },
   {
    "i": 193,
    "rank": 1999999,
    "tier": 2
   },
   {
    "i": 12,
    "rank": 1800000,
    "tier": 2
   },
   {
    "i": 207,
    "rank": 1599999,
    "tier": 2
   }
  ],
  "x": 87672202.83147004,
  "score": 180,
  "tier": 4
 }
}

LIFESPAN_TABLE = [
 {
  "months": 0,
  "survival": 1,
  "rank": 100000000001,
  "tier": 0,
  "placement": {
   "above": 100000000001,
   "below": -1,
   "tied": 0
  }
 },
 {
  "months": 1,
  "survival": 0.9485296330161872,
  "rank": 94852963302.61871,
  "tier": 0,
  "placement": {
   "above": 94852963404.58151,
   "below": -0.999995231628418,
   "tied": 5147036596.418483
  }
 },
 {
  "months": 12,
  "survival": 0.8217014185996413,
  "rank": 82170141860.96413,
  "tier": 0,
  "placement": {
   "above": 82170142214.17361,
   "below": 17070789171.547983,
   "tied": 759068614.2784017
  }
 },
 {
  "months": 51,
  "survival": 0.6324280579942665,
  "rank": 63242805800.42665,
  "tier": 0,
  "placement": {
   "above": 63242806528.58667,
   "below": 36395044802.42831,
   "tied": 362148668.9850255
  }
 },
 {
  "months": 120,
  "survival": 0.5504692649656273,
  "rank": 55046926497.56273,
  "tier": 0,
  "placement": {
   "above": 55046927388.083115,
   "below": 44873810504.088295,
   "tied": 79262107.8285876
  }
 },
 {
  "months": 240,
  "survival": 0.5041721499156058,
  "rank": 50417214992.56058,
  "tier": 0,
  "placement": {
   "above": 50417215967.79555,
   "below": 49575846995.56654,
   "tied": 6937036.637911258
  }
 },
 {
  "months": 480,
  "survival": 0.45404540334418214,
  "rank": 45404540335.41821,
  "tier": 0,
  "placement": {
   "above": 45404541278.95427,
   "below": 54550324771.83272,
   "tied": 45133949.213014156
  }
 },
 {
  "months": 720,
  "survival": 0.22671728747613243,
  "rank": 22671728748.613243,
  "tier": 0,
  "placement": {
   "above": 22671729656.486298,
   "below": 77192495514.56523,
   "tied": 135774828.94846827
  }
 },
 {
  "months": 900,
  "survival": 0.05096294091912987,
  "rank": 5096294092.912987,
  "tier": 0,
  "placement": {
   "above": 5096294730.9554,
   "below": 94859167930.02473,
   "tied": 44537339.019859724
  }
 },
 {
  "months": 1000,
  "survival": 0.020144645765562973,
  "rank": 2014464577.5562973,
  "tier": 0,
  "placement": {
   "above": 2014464939.649754,
   "below": 97963007486.33398,
   "tied": 22527574.016259603
  }
 },
 {
  "months": 1080,
  "survival": 0.006408854337362198,
  "rank": 640885434.7362199,
  "tier": 0,
  "placement": {
   "above": 640885591.0402794,
   "below": 99347438167.93854,
   "tied": 11676241.021179823
  }
 },
 {
  "months": 1200,
  "survival": 0.0002663746056290773,
  "rank": 26637461.562907733,
  "tier": 1,
  "placement": {
   "above": 26637477.03521964,
   "below": 99972357183.86125,
   "tied": 1005339.1035234611
  }
 },
 {
  "months": 1400,
  "survival": 1.7706612970772936e-11,
  "rank": 2.7706612970772935,
  "tier": 2,
  "placement": {
   "above": 4.770661262000493,
   "below": 99999999994.91739,
   "tied": 0.3119560543780672
  }
 },
 {
  "months": 1463,
  "survival": 5.021745373809409e-17,
  "rank": 1.0000050217453738,
  "tier": 3,
  "placement": {
   "above": 1.0000050217452743,
   "below": 99999999999,
   "tied": 8.821201598125894e-07
  }
 },
 {
  "months": 1464,
  "survival": 0,
  "rank": 1,
  "tier": 4,
  "placement": {
   "above": 0,
   "below": 99999999999,
   "tied": 1.0000050217452743
  }
 }
]

GIFT_TIERS = {
 "0": {
  "tier": 3
 },
 "1": {
  "tier": 0
 },
 "2": {
  "tier": 0
 },
 "1000": {
  "tier": 0
 },
 "220302000": {
  "tier": 0
 },
 "199999999999": {
  "tier": 0
 }
}

SHUFFLE = json_shuffle = ["数字记忆", "运动模仿", "晨间精力", "图案辨识", "听觉定位", "耐力", "情景记忆", "爆发力", "触觉分辨", "抽象思维", "语言习得", "味觉辨别", "名字记忆", "水性", "创意联想", "口音模仿", "耐痛", "逻辑推理", "方向感", "合作性", "手指灵活", "嗅觉辨别", "消化力", "语法感", "预判", "敏锐听力", "乐观", "同理心", "时间感", "专注力", "心算", "词汇量", "握力", "愈合力", "适应力", "幽默感", "数量直觉", "耐心", "耐渴", "说服力", "色彩记忆", "口才", "视觉搜索", "形状记忆", "弹跳力", "毅力", "空间推理", "类比能力", "手稳", "规律学习", "胆量", "反应速度", "审美力", "细心", "想象力", "耐寒", "投掷准度", "条理性", "感染力", "估重", "空间记忆", "自律", "好奇心", "平衡感", "节奏感", "情绪感知", "长期记忆", "抗压力", "音高辨识", "身体协调", "冷静", "领导力", "和声感", "谋略", "色彩辨别", "手眼协调", "好胜心", "面孔记忆", "夜视", "音色辨别", "工作记忆", "估距"]
SHUFFLE_POOL = ["相貌", "运气", "数字记忆", "体质", "晨间精力", "耐力", "智力", "幸福", "图案辨识", "运动模仿", "听觉定位"]
SHUFFLE_CALLS = 396


def _with_gift(identity, gift):
    """把"天赋位"覆盖表注入（原版由 giftFor 递归 snapshot 解出，依赖 identity.py）。"""
    saved = dict(AT.gift_resolved), AT.gift_index, AT.gift_overrides
    if gift:
        AT.gift_resolved[identity['id'] - 1] = {int(k): v for k, v in gift.items()}
    return saved


def _restore(saved):
    AT.gift_resolved.clear()
    AT.gift_resolved.update(saved[0])
    AT.gift_index, AT.gift_overrides = saved[1], saved[2]


def _probe(case):
    identity = case['identity']
    age = case['age']
    saved = _with_gift(identity, case['gift'])
    try:
        historical = identity.get('historical')
        aptitude = None if historical else AT.aptitude_for(identity)
        inputs = None if historical else AT.aptitude_inputs(identity)
        from game import abilities as AB
        tags = historical['tags'] if historical else AB.abilities(identity, age, case['year'], aptitude)
        career = AB.profession_context(identity, case['year'], age, case['role0'])
        talent = None if historical else AB.career_talent(tags, case['year'], age)
        from game.rng import random_for
        if talent and not talent['fits'].search(career['role'] or '') \
                and random_for(identity['id'], 0x2C1F6B3D)() < 0.4:
            career = {'role': talent['job'], 'urban': career['urban']}
        out = AT.attributes_for(identity, age, case['year'], career, tags, aptitude)
        target = getattr(out, 'targetX', None)
        x = target if target is not None else AT.card_x(out, tags, identity['life'], bool(historical))
        return {'aptitude': aptitude, 'aptitudeInputs': inputs, 'tags': tags, 'career': career,
                'attributes': [{k: item[k] for k in ('name', 'rank', 'score', 'tier')} for item in out],
                'x': x, 'score': AT.score_for_x(x), 'tier': AT.tier_for_x(x)}
    finally:
        _restore(saved)


@pytest.mark.parametrize('case', FIXTURES, ids=lambda c: f"{c['kind']}-{c['id']}-{c['age']}")
def test_probe_matches_original(case):
    got = _probe(case)
    def tag3(tag):
        return (tag['i'], tag['rank'], tag['tier'], bool(tag.get('early')))

    # 名人 tags 里还会带 fromAge（编辑字段），这里只比引擎算出来的三要素
    assert [tag3(t) for t in got['tags']] == [tag3(t) for t in case['tags']]
    assert got['career'] == case['career']
    assert got['attributes'] == [
        {'name': a['name'], 'rank': a['rank'], 'score': a['score'], 'tier': a['tier']}
        for a in case['attributes']
    ]
    assert got['x'] == case['x']
    assert got['score'] == case['score']
    assert got['tier'] == case['tier']
    if case['kind'] == 'ordinary':
        assert got['aptitude'] == case['aptitude']
        assert got['aptitudeInputs'] == case['aptitudeInputs']


def test_famous_tags_keep_fromage():
    """名人 tags 的 fromAge 来自手工编辑表（curated_talents 原样保留）。"""
    from game import abilities as AB
    tags = AB.curated_talents([['武术', 453, 240]])
    assert tags == [{'i': AB.ABILITY_INDEX_BY_NAME['武术'], 'rank': 453,
                     'tier': AT.tier_for_rank(453), 'fromAge': 240}]


def test_special_snapshot_override():
    """特殊人物的 snapshot 覆盖规则（rankForScore(attr) + 固定天赋名次 + x）。"""
    spec = SPECIAL['spec']
    identity = SPECIAL['identity']
    ranks = [AT.rank_for_score(value) for value in spec['attr']]
    assert ranks == [a['rank'] for a in SPECIAL['expected']['attributes']]
    assert [AT.tier_for_rank(rank) for rank in ranks] == [
        a['tier'] for a in SPECIAL['expected']['attributes']]
    tiers = [tier for _, tier in spec['tags']]
    ranks = [max(1, int(AT.RARITIES[tier]['threshold'] * (0.3 - k * 0.02)))
             for k, tier in enumerate(tiers)]
    assert ranks == [t['rank'] for t in SPECIAL['expected']['tags']]
    x = AT.TIER_X[4] * 0.4
    assert x == SPECIAL['expected']['x']
    assert AT.score_for_x(x) == SPECIAL['expected']['score']
    assert AT.tier_for_x(x) == 4


@pytest.mark.parametrize('row', LIFESPAN_TABLE, ids=lambda r: f"m{r['months']}")
def test_lifespan_model(row):
    assert AT.lifespan_survival(row['months']) == row['survival']
    assert AT.life_rank(row['months']) == row['rank']
    assert AT.lifespan_tier(row['months']) == row['tier']
    placement = AT.lifespan_placement(row['months'])
    assert placement['above'] == row['placement']['above']
    assert placement['below'] == row['placement']['below']
    assert placement['tied'] == row['placement']['tied']


@pytest.mark.parametrize('index,tier', [(int(k), v['tier']) for k, v in GIFT_TIERS.items()])
def test_gift_slots(index, tier):
    assert AT.gift_tier_of(index) == tier


def test_gift_slot_values():
    assert AT.gift_slot(0) == 7919
    assert AT.gift_slot(1) == (2654435761 + 7919) % AT.TOTAL
    assert AT.gift_tier_of(0) == 3            # 第一亿分之一亿里的第一个就是 SSR 天赋位


def test_natural_rank_at():
    body = AT.ATTRIBUTES[0]
    assert AT.natural_rank_at(body, 0) == 11083666725
    assert AT.natural_rank_at(body, 1) == (90348921669 + 11083666724) % AT.TOTAL + 1
    luck = AT.ATTRIBUTES[5]
    assert AT.natural_rank_at(luck, 0) == 64449566347


def test_rank_score_relation():
    # 属性分 ↔ 名次：R 线内线性，R 线外每 20 分一个数量级
    assert AT.score_for_rank(AT.TOTAL) == 0
    assert AT.score_for_rank(AT.R_THRESHOLD) == 99
    assert AT.score_for_rank(AT.R_THRESHOLD - 1) == 99
    assert AT.score_for_rank(1) == 189             # 99 + 10*log10(1e9)
    assert AT.rank_for_score(99.25) == 944060876
    assert AT.rank_for_score(100) == 794328234      # floor(1e9 * 10**(-0.1))
    assert AT.percentile_of_rank(AT.R_THRESHOLD) == 99.0
    assert AT.rank_for_percentile(99.0) == AT.R_THRESHOLD
    for rank in (1, 999, 1001, 5276, 1_000_001, 500_000_000):
        score = AT.score_for_rank(rank)
        assert isinstance(score, int)


def test_score_for_x_boundaries():
    assert AT.score_for_x(AT.SCORE_A) == 100
    assert AT.score_for_x(AT.TIER_X[4] * 0.4) == 180
    assert AT.tier_for_x(AT.TIER_X[4] * 0.4) == 4
    assert AT.tier_for_x(AT.TIER_X[3]) == 3
    assert AT.tier_for_x(AT.TIER_X[1] + 1) == 0
    assert AT.card_tier(160) == 4
    assert AT.card_tier(159) == 3
    assert AT.card_tier(0) == 0


def test_attribute_percentile():
    assert AT.attribute_percentile(0, 0) == pytest.approx(5.502884277943499)
    assert AT.attribute_percentile(0, 99) == pytest.approx(97.48686088940823)
    assert AT.attribute_percentile(0, 50) == pytest.approx(53.30110229722447)
    assert AT.attribute_percentile(1, -100) == 0
    assert AT.attribute_percentile(2, 200) == 100


def test_uniform_sum_cdf_and_score_placement():
    assert AT.uniform_sum_cdf(0) == 0
    assert AT.uniform_sum_cdf(12) == 1
    assert AT.uniform_sum_cdf(6) == pytest.approx(0.5, abs=1e-12)
    assert AT.uniform_sum_cdf(3) == pytest.approx(0.0010070008116883117)
    placement = AT.score_placement(151)
    assert placement['total'] == AT.TOTAL
    assert placement['above'] > 0


def test_luck_cap_and_capped_luck():
    assert AT.luck_cap(None) == float('inf')
    assert AT.luck_cap(35) == 50
    assert AT.luck_cap(119) == 90
    assert AT.luck_cap(239) == 99
    assert AT.luck_cap(240) == float('inf')
    # 超过上限时按原版公式回落到 cap 以下
    assert AT.capped_luck(1, 60, 50) == 50 - AT.random_for(1, 0x1AC7)() * 50 * 0.3
    assert AT.capped_luck(1, 40, 50) == 40


def test_training_adjustment():
    aptitude = {'fitness': 89.9481031530128, 'thinking': 80.70271129896658}
    assert AT.training_adjustment({'name': '足球'}, aptitude) == -18      # 体能类技能
    assert AT.training_adjustment({'name': '编程'}, aptitude) == -14      # 智力类技能
    assert AT.training_adjustment({'name': '写作'}, aptitude) == 0        # 既非体能也非智力技能


def test_card_x_geometric_mean():
    attributes = [{'name': n, 'rank': 1000, 'score': 99, 'tier': 4}
                  for n in AT.ATTRIBUTE_NAMES]
    x = AT.card_x(attributes, [], 1200)
    # 六维 + 寿命的几何平均（对数域平均）
    assert x == pytest.approx((1000.0 ** 6 * AT.life_rank(1200)) ** (1 / 7))
    assert AT.card_x(attributes, [], 1200, historical=True) == pytest.approx(1000.0)
    tagged = AT.card_x(attributes, [{'i': 0, 'rank': 10, 'tier': 1},
                                    {'i': 1, 'rank': 5, 'tier': 0}], None, True)
    # 只有 R 及以上的天赋计入；tier 0 的忽略
    assert tagged == pytest.approx((1000.0 ** 6 * 10) ** (1 / 7))
    assert AT.card_score(attributes, [], 1200) == AT.score_for_x(AT.card_x(attributes, [], 1200))


def test_v8_shuffle_matches_original():
    """`sort(() => rng() - 0.5)` 的 V8 行为复刻（普通洗牌路径，逐例对齐）。"""
    names = [ability['name'] for ability in __import__('game.abilities', fromlist=['x']).ABILITIES
             if not ability['min_age']]
    from game.rng import random_for
    rng = random_for(12345, 0x91f70000)
    first = AT.v8_shuffle(names, rng)
    assert first == SHUFFLE
    attrs = [a['name'] for a in AT._gift_candidates()['attrs']]
    pool = AT.v8_shuffle(attrs + first[:6], rng)
    assert pool == SHUFFLE_POOL
