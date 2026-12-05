"""让 pytest 能 import 插件里的 game 包。"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLUGIN = os.path.join(ROOT, 'elainabot', 'plugins', 'bcards100')
if PLUGIN not in sys.path:
    sys.path.insert(0, PLUGIN)
