"""abilities.py 的固化验收测试（期望值取自原版引擎的黄金基准）。

名人的天赋链（curatedTalents / famousMerit / signatureRank / famousPool / famousTalents /
historicalAgeBoundaries / historicalCardTarget）由 dev/tools/harness_s2.mjs 的 `famous`
命令直接从原版导出；其余中间量取自与本模块一起验收过的实现（整卡数值已 500+ 样本对照原版，
见 dev/tools/engine_check.py）。
"""

import pytest

from game import abilities as AB
from game import attributes as AT
from game import data


FIXTURE = {
 "famous": {
  "19267052780": {
   "identity_id": 19267052780,
   "name": "萨尔贡",
   "birth": -2299,
   "merit": 3,
   "order": 942,
   "signature": [
    69781,
    77700
   ],
   "pool": [
    211,
    190,
    209,
    210,
    189,
    204,
    217,
    86,
    213,
    183,
    184,
    205,
    214,
    216,
    203,
    19,
    180,
    204,
    216,
    195,
    210,
    214,
    182,
    218
   ],
   "curated": [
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
   "famous": [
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
     "i": 7,
     "rank": 508817,
     "tier": 2
    },
    {
     "i": 8,
     "rank": 2004487,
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
    }
   ],
   "skillIndex": None,
   "boundaries": [
    0,
    1020
   ],
   "cardTarget": 441225718.476608,
   "categoryIndex": 2,
   "occupation": "POLITICIAN",
   "qid": "Q199461",
   "title": "君主",
   "maxAge": 1019,
   "birthMonth": -27582,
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
  },
  "22766129001": {
   "identity_id": 22766129001,
   "name": "汉谟拉比",
   "birth": -1809,
   "merit": 3,
   "order": 127,
   "signature": [
    90002,
    97921
   ],
   "pool": [
    211,
    190,
    209,
    210,
    189,
    204,
    217,
    86,
    213,
    183,
    184,
    205,
    214,
    216,
    203,
    19,
    180,
    204,
    216,
    195,
    210,
    214,
    182,
    218
   ],
   "curated": [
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
   "famous": [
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
     "i": 7,
     "rank": 6372881,
     "tier": 2
    },
    {
     "i": 8,
     "rank": 6185895,
     "tier": 2
    },
    {
     "i": 209,
     "rank": 7351653,
     "tier": 2
    },
    {
     "i": 210,
     "rank": 100001,
     "tier": 2
    }
   ],
   "skillIndex": None,
   "boundaries": [
    0,
    720
   ],
   "cardTarget": 373732256.7348408,
   "categoryIndex": 2,
   "occupation": "POLITICIAN",
   "qid": "Q36359",
   "title": "国王",
   "maxAge": 719,
   "birthMonth": -21702,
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
  },
  "100000000001": {
   "identity_id": 100000000001,
   "name": "沃伦·巴菲特",
   "birth": 1930,
   "merit": 4,
   "order": 1982,
   "signature": [
    2,
    921
   ],
   "pool": [
    89,
    190,
    189,
    209,
    211,
    86,
    91,
    203,
    19,
    180,
    204,
    216,
    195,
    210,
    214,
    182,
    218
   ],
   "curated": [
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
   "famous": [
    {
     "i": 89,
     "rank": 2,
     "tier": 4
    },
    {
     "i": 190,
     "rank": 921,
     "tier": 4
    },
    {
     "i": 189,
     "rank": 669449283,
     "tier": 1
    },
    {
     "i": 209,
     "rank": 99958,
     "tier": 3
    },
    {
     "i": 211,
     "rank": 196823231,
     "tier": 1
    },
    {
     "i": 86,
     "rank": 2540,
     "tier": 3
    }
   ],
   "skillIndex": None,
   "boundaries": [
    0,
    132,
    204,
    216,
    228,
    252,
    900,
    1155
   ],
   "cardTarget": 145180810.05453587,
   "categoryIndex": 6,
   "occupation": "BUSINESSPERSON",
   "qid": "Q47213",
   "title": "投资家",
   "maxAge": 1154,
   "birthMonth": 23167,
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
  },
  "88202537867": {
   "identity_id": 88202537867,
   "name": "蒋介石",
   "birth": 1887,
   "merit": 4,
   "order": 1980,
   "signature": [
    868,
    787
   ],
   "pool": [
    190,
    211,
    189,
    205,
    204,
    18,
    217,
    0,
    67,
    118,
    187,
    215,
    216,
    203,
    19,
    180,
    204,
    216,
    195,
    210,
    214,
    182,
    218
   ],
   "curated": [
    {
     "i": 214,
     "rank": 639,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 203,
     "rank": 887,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 219,
     "rank": 3350,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 211,
     "rank": 5469,
     "tier": 3,
     "fromAge": 360
    },
    {
     "i": 190,
     "rank": 7121,
     "tier": 3,
     "fromAge": 276
    },
    {
     "i": 218,
     "rank": 68561,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 7,
     "rank": 2047794,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 191,
     "rank": 2207101,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 202,
     "rank": 4265915,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 212,
     "rank": 57588582,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 19,
     "rank": 759062604,
     "tier": 1,
     "fromAge": 0
    }
   ],
   "famous": [
    {
     "i": 190,
     "rank": 787,
     "tier": 4
    },
    {
     "i": 211,
     "rank": 868,
     "tier": 4
    },
    {
     "i": 214,
     "rank": 1083,
     "tier": 3
    },
    {
     "i": 203,
     "rank": 1072,
     "tier": 3
    },
    {
     "i": 215,
     "rank": 2137486,
     "tier": 2
    },
    {
     "i": 217,
     "rank": 3864219,
     "tier": 2
    }
   ],
   "skillIndex": None,
   "boundaries": [
    0,
    72,
    216,
    276,
    360,
    432,
    588,
    744,
    912,
    1050
   ],
   "cardTarget": 200008287.48224494,
   "categoryIndex": 3,
   "occupation": "MILITARY PERSONNEL",
   "qid": "Q16574",
   "title": "统帅",
   "maxAge": 1049,
   "birthMonth": 22653,
   "tags": [
    {
     "i": 214,
     "rank": 639,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 203,
     "rank": 887,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 219,
     "rank": 3350,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 211,
     "rank": 5469,
     "tier": 3,
     "fromAge": 360
    },
    {
     "i": 190,
     "rank": 7121,
     "tier": 3,
     "fromAge": 276
    },
    {
     "i": 218,
     "rank": 68561,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 7,
     "rank": 2047794,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 191,
     "rank": 2207101,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 202,
     "rank": 4265915,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 212,
     "rank": 57588582,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 19,
     "rank": 759062604,
     "tier": 1,
     "fromAge": 0
    }
   ],
   "attributeTags": None
  },
  "37991931670": {
   "identity_id": 37991931670,
   "name": "菲狄亚斯",
   "birth": -489,
   "merit": 3,
   "order": 566,
   "signature": [
    88671,
    96590
   ],
   "pool": [
    40,
    5,
    174,
    196,
    198,
    203,
    203,
    19,
    180,
    204,
    216,
    195,
    210,
    214,
    182,
    218
   ],
   "curated": [
    {
     "i": 7,
     "rank": 737,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 217,
     "rank": 795,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 183,
     "rank": 28335,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 214,
     "rank": 274917,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 216,
     "rank": 8437274,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 204,
     "rank": 183664350,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 180,
     "rank": 184839924,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 203,
     "rank": 200186508,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 182,
     "rank": 498389526,
     "tier": 1,
     "fromAge": 0
    }
   ],
   "famous": [
    {
     "i": 40,
     "rank": 88671,
     "tier": 3
    },
    {
     "i": 5,
     "rank": 96590,
     "tier": 3
    },
    {
     "i": 17,
     "rank": 100001,
     "tier": 2
    },
    {
     "i": 4,
     "rank": 5258588,
     "tier": 2
    },
    {
     "i": 174,
     "rank": 759785,
     "tier": 2
    },
    {
     "i": 196,
     "rank": 477338693,
     "tier": 1
    },
    {
     "i": 198,
     "rank": 5039409,
     "tier": 2
    }
   ],
   "skillIndex": 40,
   "boundaries": [
    0,
    192,
    720
   ],
   "cardTarget": 413002481.1562811,
   "categoryIndex": 6,
   "occupation": "SCULPTOR",
   "qid": "Q177302",
   "title": "雕塑家",
   "maxAge": 719,
   "birthMonth": -5862,
   "tags": [
    {
     "i": 7,
     "rank": 737,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 217,
     "rank": 795,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 183,
     "rank": 28335,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 214,
     "rank": 274917,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 216,
     "rank": 8437274,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 204,
     "rank": 183664350,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 180,
     "rank": 184839924,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 203,
     "rank": 200186508,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 182,
     "rank": 498389526,
     "tier": 1,
     "fromAge": 0
    }
   ],
   "attributeTags": [
    {
     "i": 40,
     "rank": 88671,
     "tier": 3
    },
    {
     "i": 5,
     "rank": 96590,
     "tier": 3
    },
    {
     "i": 17,
     "rank": 100001,
     "tier": 2
    },
    {
     "i": 174,
     "rank": 759785,
     "tier": 2
    },
    {
     "i": 198,
     "rank": 5039409,
     "tier": 2
    },
    {
     "i": 4,
     "rank": 5258588,
     "tier": 2
    },
    {
     "i": 196,
     "rank": 477338693,
     "tier": 1
    }
   ]
  },
  "41969444829": {
   "identity_id": 41969444829,
   "name": "普劳图斯",
   "birth": -253,
   "merit": 3,
   "order": 1518,
   "signature": [
    78830,
    86749
   ],
   "pool": [
    79,
    71,
    194,
    195,
    192,
    77,
    12,
    182,
    203,
    19,
    180,
    204,
    216,
    195,
    210,
    214,
    182,
    218
   ],
   "curated": [
    {
     "i": 194,
     "rank": 373,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 196,
     "rank": 647,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 192,
     "rank": 842,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 195,
     "rank": 1125,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 13,
     "rank": 300216,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 71,
     "rank": 827762,
     "tier": 2,
     "fromAge": 120
    },
    {
     "i": 182,
     "rank": 17034805,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 12,
     "rank": 47781619,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 19,
     "rank": 210554560,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 10,
     "rank": 311905459,
     "tier": 1,
     "fromAge": 0
    }
   ],
   "famous": [
    {
     "i": 79,
     "rank": 78830,
     "tier": 3
    },
    {
     "i": 71,
     "rank": 86749,
     "tier": 3
    },
    {
     "i": 13,
     "rank": 100001,
     "tier": 2
    },
    {
     "i": 8,
     "rank": 5367046,
     "tier": 2
    },
    {
     "i": 7,
     "rank": 2045651,
     "tier": 2
    },
    {
     "i": 194,
     "rank": 731815576,
     "tier": 1
    },
    {
     "i": 195,
     "rank": 34879162,
     "tier": 1
    }
   ],
   "skillIndex": 79,
   "boundaries": [
    0,
    228,
    840
   ],
   "cardTarget": 453681158.2092125,
   "categoryIndex": 6,
   "occupation": "WRITER",
   "qid": "Q47160",
   "title": "作家",
   "maxAge": 839,
   "birthMonth": -3030,
   "tags": [
    {
     "i": 194,
     "rank": 373,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 196,
     "rank": 647,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 192,
     "rank": 842,
     "tier": 4,
     "fromAge": 0
    },
    {
     "i": 195,
     "rank": 1125,
     "tier": 3,
     "fromAge": 0
    },
    {
     "i": 13,
     "rank": 300216,
     "tier": 2,
     "fromAge": 0
    },
    {
     "i": 71,
     "rank": 827762,
     "tier": 2,
     "fromAge": 120
    },
    {
     "i": 182,
     "rank": 17034805,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 12,
     "rank": 47781619,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 19,
     "rank": 210554560,
     "tier": 1,
     "fromAge": 0
    },
    {
     "i": 10,
     "rank": 311905459,
     "tier": 1,
     "fromAge": 0
    }
   ],
   "attributeTags": [
    {
     "i": 79,
     "rank": 78830,
     "tier": 3
    },
    {
     "i": 71,
     "rank": 86749,
     "tier": 3
    },
    {
     "i": 13,
     "rank": 100001,
     "tier": 2
    },
    {
     "i": 7,
     "rank": 2045651,
     "tier": 2
    },
    {
     "i": 8,
     "rank": 5367046,
     "tier": 2
    },
    {
     "i": 195,
     "rank": 34879162,
     "tier": 1
    },
    {
     "i": 194,
     "rank": 731815576,
     "tier": 1
    }
   ]
  }
 },
 "extra": {
  "trait_floor_physical": 97.39,
  "trait_floor_cognitive": 0,
  "trait_floor_seed": 97.7799037037116,
  "profession_context_urban": {
   "role": "农民",
   "urban": False
  },
  "profession_context_farm": {
   "role": "农民",
   "urban": False
  },
  "profession_context_hist": {
   "role": "铁匠",
   "urban": False
  },
  "profession_context_city": {
   "role": "教师",
   "urban": True
  },
  "fame_exposure": {
   "score": 136.51639999999998,
   "publicRole": True,
   "largeAudience": False,
   "isolated": False
  },
  "ordinary_fame_rank": 5001981,
  "ordinary_fame_rank_small": 2581,
  "career_talent": {
   "i": 79,
   "job": "作家",
   "tag": {
    "i": 79,
    "rank": 90,
    "tier": 4
   }
  },
  "ability_meta_sample": {
   "耐力": {
    "since": None,
    "min_age": None,
    "multiplier": 80596536677,
    "offset": 50936079956
   },
   "写作": {
    "since": -4000,
    "min_age": 156,
    "multiplier": 64626846837,
    "offset": 12510395026
   },
   "编程": {
    "since": 1945,
    "min_age": 192,
    "multiplier": 40752450773,
    "offset": 55514151998
   },
   "机械维修": {
    "since": 1800,
    "min_age": 180,
    "multiplier": 56050836437,
    "offset": 52132638241
   }
  },
  "ability_index_sample": {
   "耐力": 0,
   "写作": 79,
   "编程": 109,
   "机械维修": 100
  },
  "plain_identity": {
   "id": 12345,
   "birth": -179418,
   "month": 0,
   "birthMonth": -2153016,
   "maxAge": 22,
   "life": 23,
   "region": "东非",
   "place": "东非",
   "female": True,
   "profile": "early",
   "birthPeriod": 0,
   "historical": None
  },
  "plain_aptitude": {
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
  "plain_tags": [
   {
    "i": 191,
    "rank": 846598502,
    "tier": 1
   }
  ],
  "plain_ranks": [
   {
    "i": 0,
    "rank": 34584820845
   },
   {
    "i": 1,
    "rank": 21760174299
   },
   {
    "i": 2,
    "rank": 36702457023
   },
   {
    "i": 3,
    "rank": 95394596822
   },
   {
    "i": 4,
    "rank": 84104860966
   },
   {
    "i": 5,
    "rank": 84064521969
   },
   {
    "i": 6,
    "rank": 21965327469
   },
   {
    "i": 7,
    "rank": 1824039603
   },
   {
    "i": 8,
    "rank": 83191110057
   },
   {
    "i": 9,
    "rank": 50022685198
   },
   {
    "i": 10,
    "rank": 10768963387
   },
   {
    "i": 11,
    "rank": 2038809794
   },
   {
    "i": 12,
    "rank": 94539862097
   },
   {
    "i": 13,
    "rank": 38972718998
   },
   {
    "i": 14,
    "rank": 34144035218
   },
   {
    "i": 15,
    "rank": 9019109315
   },
   {
    "i": 16,
    "rank": 41695058606
   },
   {
    "i": 17,
    "rank": 85823665859
   },
   {
    "i": 18,
    "rank": 28379129632
   },
   {
    "i": 19,
    "rank": 18982062849
   },
   {
    "i": 20,
    "rank": 84385668648
   },
   {
    "i": 21,
    "rank": 8587914175
   },
   {
    "i": 22,
    "rank": 85904580198
   },
   {
    "i": 23,
    "rank": 11735254134
   },
   {
    "i": 24,
    "rank": 53333766889
   },
   {
    "i": 25,
    "rank": 60619545469
   },
   {
    "i": 28,
    "rank": 57475119379
   },
   {
    "i": 29,
    "rank": 56466075019
   },
   {
    "i": 30,
    "rank": 13860182551
   },
   {
    "i": 31,
    "rank": 19693406237
   },
   {
    "i": 32,
    "rank": 68556539971
   },
   {
    "i": 39,
    "rank": 60723414234
   },
   {
    "i": 40,
    "rank": 56938266830
   },
   {
    "i": 41,
    "rank": 88293109929
   },
   {
    "i": 42,
    "rank": 28009114157
   },
   {
    "i": 43,
    "rank": 94709608420
   },
   {
    "i": 44,
    "rank": 43425275143
   },
   {
    "i": 56,
    "rank": 55505564867
   },
   {
    "i": 57,
    "rank": 39245857515
   },
   {
    "i": 58,
    "rank": 14941430611
   },
   {
    "i": 59,
    "rank": 68512056213
   },
   {
    "i": 60,
    "rank": 47897204630
   },
   {
    "i": 61,
    "rank": 72484364096
   },
   {
    "i": 62,
    "rank": 53782238782
   },
   {
    "i": 69,
    "rank": 39983286606
   },
   {
    "i": 70,
    "rank": 37990084415
   },
   {
    "i": 71,
    "rank": 73294392276
   },
   {
    "i": 72,
    "rank": 97853038255
   },
   {
    "i": 73,
    "rank": 75851090275
   },
   {
    "i": 74,
    "rank": 41326149111
   },
   {
    "i": 82,
    "rank": 65054797728
   },
   {
    "i": 83,
    "rank": 80310244058
   },
   {
    "i": 84,
    "rank": 15419190172
   },
   {
    "i": 85,
    "rank": 13723958596
   },
   {
    "i": 86,
    "rank": 79885938967
   },
   {
    "i": 87,
    "rank": 10453173508
   },
   {
    "i": 88,
    "rank": 67977744017
   },
   {
    "i": 114,
    "rank": 3037024561
   },
   {
    "i": 162,
    "rank": 77679145383
   },
   {
    "i": 163,
    "rank": 40522159400
   },
   {
    "i": 164,
    "rank": 85855062496
   },
   {
    "i": 165,
    "rank": 5510410278
   },
   {
    "i": 166,
    "rank": 45871485845
   },
   {
    "i": 167,
    "rank": 91103674839
   },
   {
    "i": 168,
    "rank": 63004191210
   },
   {
    "i": 169,
    "rank": 92640783924
   },
   {
    "i": 170,
    "rank": 25309146889
   },
   {
    "i": 171,
    "rank": 94280347099
   },
   {
    "i": 172,
    "rank": 98285284799
   },
   {
    "i": 173,
    "rank": 40235504731
   },
   {
    "i": 174,
    "rank": 57772180292
   },
   {
    "i": 175,
    "rank": 33741907633
   },
   {
    "i": 176,
    "rank": 41381701243
   },
   {
    "i": 177,
    "rank": 85904115066
   },
   {
    "i": 178,
    "rank": 95001203184
   },
   {
    "i": 179,
    "rank": 33131269990
   },
   {
    "i": 180,
    "rank": 46191056356
   },
   {
    "i": 181,
    "rank": 80815464756
   },
   {
    "i": 182,
    "rank": 17134344848
   },
   {
    "i": 183,
    "rank": 65395986350
   },
   {
    "i": 184,
    "rank": 24168977856
   },
   {
    "i": 185,
    "rank": 9152526191
   },
   {
    "i": 186,
    "rank": 38950053290
   },
   {
    "i": 187,
    "rank": 78277348502
   },
   {
    "i": 188,
    "rank": 14180835325
   },
   {
    "i": 189,
    "rank": 70474725335
   },
   {
    "i": 190,
    "rank": 38866118723
   },
   {
    "i": 191,
    "rank": 846598502
   },
   {
    "i": 192,
    "rank": 77837350062
   },
   {
    "i": 193,
    "rank": 25514741228
   },
   {
    "i": 194,
    "rank": 12559820032
   },
   {
    "i": 195,
    "rank": 25251783182
   },
   {
    "i": 196,
    "rank": 70109242829
   },
   {
    "i": 197,
    "rank": 77049409471
   },
   {
    "i": 198,
    "rank": 41378823677
   },
   {
    "i": 199,
    "rank": 93461095229
   },
   {
    "i": 200,
    "rank": 4712847136
   },
   {
    "i": 201,
    "rank": 37015497750
   },
   {
    "i": 202,
    "rank": 4096288800
   },
   {
    "i": 203,
    "rank": 81902627960
   },
   {
    "i": 204,
    "rank": 60214347534
   },
   {
    "i": 205,
    "rank": 34799343598
   },
   {
    "i": 206,
    "rank": 67993394505
   },
   {
    "i": 207,
    "rank": 18664274551
   },
   {
    "i": 208,
    "rank": 90499907865
   },
   {
    "i": 209,
    "rank": 82628289450
   },
   {
    "i": 210,
    "rank": 3583383415
   },
   {
    "i": 211,
    "rank": 59301820874
   },
   {
    "i": 212,
    "rank": 27641379547
   },
   {
    "i": 213,
    "rank": 32390940466
   },
   {
    "i": 214,
    "rank": 93853155473
   },
   {
    "i": 215,
    "rank": 77708520369
   },
   {
    "i": 216,
    "rank": 71397722384
   },
   {
    "i": 217,
    "rank": 51082106942
   },
   {
    "i": 218,
    "rank": 35563992034
   },
   {
    "i": 219,
    "rank": 24264315527
   }
  ]
 }
}


def _tag3(tags):
    return [(t['i'], t['rank'], t['tier'], bool(t.get('early'))) for t in tags]


def _row_talents(person_id):
    row = data.PEOPLE_BY_ID[person_id]
    return [{'i': item[0], 'rank': item[1], 'tier': item[2]} for item in (row[15] or [])]


# ---------------------------------------------------------------- 天赋表构建

def test_ability_table_built_from_packdata():
    assert len(AB.ABILITIES) == 220
    assert AB.ABILITY_INDEX_BY_NAME['耐力'] == 0
    assert len(AB.ABILITY_ERAS) == 47
    assert len(AB.MODERN_TALENTS) == 50
    assert len(AB.PHYSICAL_ABILITY_INDICES) == 17
    assert sorted(AB.ABILITY_ERAS) == AB.ABILITY_ERAS
    era = AB.ABILITY_ERAS[0]
    assert AB.ABILITY_POOLS[0] == [
        i for i, a in enumerate(AB.ABILITIES)
        if not a['min_age'] or (era >= a['since'] and era < a['until'])
    ]


@pytest.mark.parametrize('name', list(FIXTURE['extra']['ability_meta_sample']))
def test_ability_meta_matches_original(name):
    """minAge 在 packdata 里缺失、multiplier/offset 由 seed 复现，都要与原版一致。"""
    want = FIXTURE['extra']['ability_meta_sample'][name]
    got = AB.ABILITIES[AB.ABILITY_INDEX_BY_NAME[name]]
    assert got['since'] == want['since']
    assert got['min_age'] == want['min_age']
    assert got['multiplier'] == want['multiplier']
    assert got['offset'] == want['offset']
    assert AT.natural_rank_at(got, 123456789) == (
        (want['multiplier'] * 123456789 + want['offset']) % AT.TOTAL + 1)


def test_ability_index_sample():
    assert FIXTURE['extra']['ability_index_sample'] == {
        name: AB.ABILITY_INDEX_BY_NAME[name] for name in FIXTURE['extra']['ability_index_sample']
    }


# ---------------------------------------------------------------- 名人天赋链

@pytest.mark.parametrize('pid', list(FIXTURE['famous']))
def test_famous_chain_matches_original(pid):
    want = FIXTURE['famous'][pid]
    person_id = int(pid)
    assert AB.famous_merit(person_id) == want['merit']
    assert AB.famous_order(person_id) == want['order']
    assert [AB.signature_rank(person_id, want['order'], 0),
            AB.signature_rank(person_id, want['order'], 1)] == want['signature']
    assert AB.famous_pool(want['categoryIndex'], want['occupation']) == want['pool']
    got = AB.famous_talents(person_id, want['birth'], want['categoryIndex'],
                            want['occupation'], _row_talents(person_id))
    assert _tag3(got) == _tag3(want['famous'])
    assert AB.historical_card_target(person_id, want['merit']) == want['cardTarget']


@pytest.mark.parametrize('pid', list(FIXTURE['famous']))
def test_curated_talents_matches_original(pid):
    want = FIXTURE['famous'][pid]
    editorial = data.HISTORICAL_EDITORIAL_TALENTS.get(pid) or []
    got = AB.curated_talents(editorial)
    assert [(t['i'], t['rank'], t['tier'], t['fromAge']) for t in got] == [
        (t['i'], t['rank'], t['tier'], t.get('fromAge')) for t in want['curated']]


@pytest.mark.parametrize('pid', list(FIXTURE['famous']))
def test_historical_age_boundaries(pid):
    want = FIXTURE['famous'][pid]
    identity = {'id': int(pid), 'birthMonth': want['birthMonth'], 'maxAge': want['maxAge'],
                'historical': {'title': want['title'], 'occupation': want['occupation'],
                               'qid': want['qid'], 'categoryIndex': want['categoryIndex'],
                               'attributeTags': want['attributeTags']}}
    assert AB.historicalAgeBoundaries(identity) == want['boundaries']
    assert AB.historical_skill_index(identity['historical']) == want['skillIndex']


@pytest.mark.parametrize('pid', list(FIXTURE['famous']))
def test_historical_talents_identity(pid):
    want = FIXTURE['famous'][pid]
    identity = {'id': int(pid), 'historical': {
        'title': want['title'], 'occupation': want['occupation'], 'qid': want['qid'],
        'categoryIndex': want['categoryIndex'], 'attributeTags': want['attributeTags'],
        'tags': want['tags']}}
    got = AB.historical_talents(identity)
    assert _tag3(got['tags']) == _tag3(want['tags'])
    if want['attributeTags'] is None:
        assert got['attributeTags'] is None
    else:
        assert _tag3(got['attributeTags']) == _tag3(want['attributeTags'])


# ---------------------------------------------------------------- 普通天赋 / 职业

def test_trait_floor():
    tags = [{'i': AB.ABILITY_INDEX_BY_NAME['耐力'], 'rank': 500, 'tier': 3},
            {'i': AB.ABILITY_INDEX_BY_NAME['爆发力'], 'rank': 2_000_000, 'tier': 1},
            {'i': AB.ABILITY_INDEX_BY_NAME['写作'], 'rank': 4_000_000, 'tier': 1}]
    assert AB.trait_floor(tags, AB.PHYSICAL_TRAITS, AB.PHYSICAL_SKILLS, True) == \
        pytest.approx(FIXTURE['extra']['trait_floor_physical'])
    assert AB.trait_floor(tags, AB.COGNITIVE_TRAITS, AB.COGNITIVE_SKILLS, False) == \
        pytest.approx(FIXTURE['extra']['trait_floor_cognitive'])
    assert AB.trait_floor(tags, AB.PHYSICAL_TRAITS, AB.PHYSICAL_SKILLS, True, 12345678) == \
        pytest.approx(FIXTURE['extra']['trait_floor_seed'])
    assert AB.trait_floor([], AB.PHYSICAL_TRAITS, AB.PHYSICAL_SKILLS, True) == 0


def test_profession_context():
    identity = {'id': 987654321, 'historical': None, 'profile': 'chinaModern', 'birth': 1950}
    assert AB.profession_context(identity, 1990, 480, '农民') == \
        FIXTURE['extra']['profession_context_urban']
    identity2 = {'id': 123456789, 'historical': None, 'profile': 'chinaModern', 'birth': 1600}
    assert AB.profession_context(identity2, 1700, 480, '农民') == \
        FIXTURE['extra']['profession_context_farm']
    historical = {'id': 1, 'historical': {'title': 'x'}, 'profile': 'early'}
    assert AB.profession_context(historical, 1500, 480, '铁匠') == \
        FIXTURE['extra']['profession_context_hist']
    city = AB.profession_context({'id': 55555, 'historical': None, 'profile': 'chinaModern',
                                 'birth': 1980}, 2020, 480, '教师')
    assert city == FIXTURE['extra']['profession_context_city']


def test_fame_functions():
    expo = AB.fame_exposure(2020, 480, FIXTURE['extra']['profession_context_city'], 5_000_000, 60.0)
    assert expo == FIXTURE['extra']['fame_exposure']
    assert AB.ordinary_fame_rank(5_000_000, 2020, 480, expo) == \
        FIXTURE['extra']['ordinary_fame_rank']
    rural = AB.fame_exposure(1900, 300, {'role': '农民', 'urban': False}, 50, 50.0)
    assert AB.ordinary_fame_rank(50, 1900, 300, rural) == \
        FIXTURE['extra']['ordinary_fame_rank_small']


def test_career_talent():
    tags = [{'i': AB.ABILITY_INDEX_BY_NAME['编程'], 'rank': 5000, 'tier': 3},
            {'i': AB.ABILITY_INDEX_BY_NAME['写作'], 'rank': 90, 'tier': 4}]
    got = AB.career_talent(tags, 2000, 300)
    assert got['i'] == FIXTURE['extra']['career_talent']['i']
    assert got['job'] == FIXTURE['extra']['career_talent']['job']
    assert {'i': got['tag']['i'], 'rank': got['tag']['rank'], 'tier': got['tag']['tier']} == \
        FIXTURE['extra']['career_talent']['tag']
    assert AB.career_talent(tags, 1949, 300) is None       # 1950 年之前没有职业匹配
    assert AB.career_talent(tags, 2000, 215) is None       # 未成年
    assert AB.career_talent([{'i': AB.ABILITY_INDEX_BY_NAME['编程'], 'rank': 5, 'tier': 3,
                              'early': True}], 2000, 300) is None


def test_plain_person_ranks_and_tags():
    """普通人：era 天赋池名次 + 天赋标签。"""
    identity = FIXTURE['extra']['plain_identity']
    assert AT.aptitude_for(identity) == FIXTURE['extra']['plain_aptitude']
    assert AB.ability_ranks(identity, -179418) == FIXTURE['extra']['plain_ranks']
    assert _tag3(AB.abilities(identity, 11, -179418, FIXTURE['extra']['plain_aptitude'])) == \
        _tag3(FIXTURE['extra']['plain_tags'])


def test_early_talent_before_modern_crafts():
    """早于现代技艺出生的人偶尔也有稀世天赋（在 96 月龄前不出现）。"""
    identity = {'id': 12345, 'birth': -179418, 'month': 0, 'birthMonth': -2153016,
                'maxAge': 22, 'life': 23, 'region': '东非', 'place': '东非', 'female': True,
                'profile': 'early', 'birthPeriod': 0, 'historical': None}
    assert AB.early_talent(identity, 95) is None
    assert AB.early_talent({'id': 1, 'historical': {'title': 'x'}, 'birth': 1}, 500) is None
