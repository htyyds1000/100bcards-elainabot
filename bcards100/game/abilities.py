"""原版 100bcards 的天赋（ability）引擎：普通人生成、名人签名天赋、职业/名气上下文。

对应源码：/home/dsh/100cards/analysis/game_original.js
  - ABILITIES 构建（2404-2470）：packdata/abilities.json 已是构建结果，
    这里只补回原版 ABILITIES[i].minAge（JSON 里是 undefined，无法导出）与
    multiplier/offset（由 seed 复现，见 `_ability_multiplier`）。
  - curatedTalents / abilityRanks / abilities / earlyTalent / careerTalent（4610-4675）
  - famousPool / famousMerit / signatureRank / famousTalents（5053-5096）
  - traitFloor（5224）、professionContext（5241）、fameExposure（5255）
  - ordinaryFameRank（5266）、historicalSkillIndex（5287）、legacyHistoricalAbilities（5291）
  - historicalAgeBoundaries（5313）、historicalCardTarget（5337）

对应 packdata 里缺失的正则表（FAMOUS_OCCUPATION_POOLS / CAREER_FIT / FAMOUS_CRAFT 等）
已在下面按原版源码写成常量（见 dev/tools/gen_s2_consts.py）。

`ABILITIES[i]` 额外补回原版有、而 packdata 未导出的字段：
  * `min_age`（月）：`ABILITY_MIN_AGE`（源自原版 SKILLS 表，JSON 里是 undefined）；
  * `multiplier` / `offset`：由 `seed` 用 `random_for(7001 + seed*857, 0xbb67ae85)`
    复现（与原版 ABILITIES 构建逐位一致）。
`since` 为 None 表示原版 undefined（按 -inf 语义使用），`until` 为 `math.inf`。
"""

from __future__ import annotations

import logging
import math
import re

from . import data
from .attributes import (
    BUFFETT_ID,
    CHIANG_ID,
    HISTORICAL_FAME_INDEX,
    HISTORICAL_FAME_ORDER,
    HISTORICAL_FAME_UR,
    RARITIES,
    R_THRESHOLD,
    TOTAL,
    js_floor,
    percentile_of_rank,
    rank_at,
    rank_for_percentile,
    tier_for_rank,
)
from .rng import random_for, weighted

_logger = logging.getLogger(__name__)

HISTORICAL_CATEGORIES = data.HISTORICAL_CATEGORIES
HISTORICAL_PROFILES = data.HISTORICAL_PROFILES
HISTORICAL_EDITORIAL_TALENTS = data.HISTORICAL_EDITORIAL_TALENTS
FAMOUS_TALENT_POOLS = data.FAMOUS_TALENT_POOLS
FAMOUS_FALLBACK = data.FAMOUS_FALLBACK
SETTLED_JOBS = data.SETTLED_JOBS
EARLY_MODERN_JOBS = data.EARLY_MODERN_JOBS

# ---- 大常量（由原版运行时导出后生成：dev/tools/gen_s2_consts.py）----

# ATTR 之外的技能"可学年龄"（月）。原版 ABILITIES[i].minAge；packdata/abilities.json
# 未导出该字段（JS 里 traits 为 undefined），因此这里按原版运行时补齐。
ABILITY_MIN_AGE = {
    '厨艺': 120, '食物保存': 120, '发酵': 144,
    '烘焙': 144, '植物辨识': 120, '追踪': 120,
    '垂钓': 120, '野外寻水': 120, '生火': 120,
    '耕作': 132, '灌溉': 132, '畜牧': 132,
    '园艺': 132, '动物训练': 132, '制盐': 156,
    '制器': 120, '雕刻': 120, '皮革加工': 120,
    '编织': 120, '缝纫': 120, '染色': 120,
    '制陶': 144, '纺织': 144, '刺绣': 144,
    '纺纱': 144, '金属加工': 168, '首饰制作': 168,
    '玻璃工艺': 168, '锻造': 180, '造纸': 156,
    '装裱': 156, '印刷': 168, '木工': 132,
    '造船': 132, '划船': 132, '野外搭建': 132,
    '辨路': 132, '攀登': 132, '游泳': 132,
    '营造': 168, '道路施工': 168, '航海': 180,
    '导航': 180, '驾驭': 180, '制图': 180,
    '歌唱': 108, '舞蹈': 108, '讲故事': 108,
    '打击乐': 108, '绘画': 108, '装饰设计': 108,
    '乐器演奏': 156, '作曲': 156, '诗歌': 156,
    '书法': 156, '写作': 156, '导演': 156,
    '翻译': 156, '照护': 120, '护理': 120,
    '修补': 120, '教学': 120, '协商': 120,
    '纠纷调解': 120, '物资管理': 120, '交易': 156,
    '仓储': 156, '会计': 156, '算术': 168,
    '几何': 168, '历法': 168, '天文观测': 168,
    '文献整理': 168, '草药辨识': 168, '实验设计': 180,
    '测量': 180, '机械维修': 180, '摄影': 180,
    '交通调度': 180, '电路维修': 192, '驾驶': 192,
    '录音': 192, '剪辑': 192, '飞行': 204,
    '影像诊断': 204, '编程': 192, '数据分析': 192,
    '电子设计': 192, '建模': 156, '游戏设计': 156,
    '石器制作': 132, '抄写': 144, '帆船操控': 180,
    '皮甲制作': 168, '弓术': 168, '摔跤': 168,
    '武术': 168, '活字排版': 180, '蒸汽机操作': 192,
    '新闻采访': 180, '平面设计': 180, '电影表演': 180,
    '电影摄影': 180, '汽车维修': 192, '供应链管理': 192,
    '广播主持': 192, '工业设计': 192, '飞行导航': 192,
    '运动训练': 192, '足球': 168, '拳击': 180,
    '篮球': 168, '乒乓球': 168, '质量管理': 192,
    '自动化': 192, '软件架构': 192, '计算机图形': 192,
    '芯片设计': 180, '数字音频': 180, '产品设计': 192,
    '用户研究': 192, '网页开发': 168, '网络管理': 168,
    '数字绘画': 168, '信息安全': 180, '交互设计': 180,
    '数字特效': 180, '电子竞技': 156, '短片制作': 156,
    '网络运营': 180, '数据可视化': 180, '移动开发': 180,
    '无人机操控': 180, '云平台运维': 180, '短视频创作': 180,
    '直播主持': 180, '机器学习': 192, '增强现实': 192,
}

# 历史名人"最出名之处"与其记载职业不符时的例外（原版 FAMOUS_CRAFT）。
FAMOUS_CRAFT = {
    '李小龙': 'MARTIAL ARTS', '迈克尔·杰克逊': 'SINGER',
    '弗雷迪·默丘里': 'SINGER', '鲍勃·马利': 'SINGER',
    '列奥纳多·达·芬奇': 'PAINTER', '玛丽·居里': 'CHEMIST',
    '王羲之': 'CALLIGRAPHER', '王献之': 'CALLIGRAPHER',
    '颜真卿': 'CALLIGRAPHER', '柳公权': 'CALLIGRAPHER',
    '欧阳询': 'CALLIGRAPHER', '怀素': 'CALLIGRAPHER',
    '米芾': 'CALLIGRAPHER', '赵孟頫': 'CALLIGRAPHER',
    '沃尔特·迪士尼': 'COMIC ARTIST',
}

# 名人功绩等级（原版 FAMOUS_MERIT_BY_NAME，按英文名）。
FAMOUS_MERIT_BY_NAME = {
    'Pope John Paul II': 3, 'Pope Gregory I': 3,
    'Pope Benedict XVI': 3, 'Pope Innocent III': 3,
    'Pope Leo I': 3, 'Pope Sylvester II': 3,
    'Lee Kuan Yew': 3, 'Otto von Bismarck': 3,
    'Alfred the Great': 3, 'Chandragupta Maurya': 3,
    'Abbas the Great': 3, 'Nader Shah': 3,
    'Ivan III of Russia': 3, 'Yongle Emperor': 3,
    'Emperor Wen of Sui': 3, 'Emperor Guangwu of Han': 3,
    'Songtsen Gampo': 3, 'Pachacuti': 3,
    'Shaka': 3, 'Sundiata Keita': 3,
    'Jayavarman VII': 3, 'Bayinnaung': 3,
    'Kamehameha I': 3, 'Nurhaci': 3,
    'Sargon of Akkad': 3, 'Gustav I of Sweden': 3,
    'Menelik II': 3, 'Toussaint Louverture': 3,
    'José de San Martín': 3, 'Alexander Hamilton': 3,
    'Jawaharlal Nehru': 3, 'Julius Nyerere': 3,
    'Kwame Nkrumah': 3, 'Václav Havel': 3,
    'Helmut Kohl': 3, 'Willy Brandt': 3,
    'Charles X Gustav of Sweden': 3, 'Aurangzeb': 3,
    'Shah Jahan': 3, 'Emperor Xuanzong of Tang': 3,
    'Tipu Sultan': 3, 'Babur': 3,
    'Anawrahta': 3, 'Osei Tutu I': 3,
    'Emperor Gia Long': 3, 'Queen Nzinga': 3,
    'Ismail I': 3, 'Simón Bolívar': 3,
    'Mustafa Kemal Atatürk': 3, 'Charles de Gaulle': 3,
    'Franklin D. Roosevelt': 3, 'Thomas Jefferson': 3,
    'Elizabeth I of England': 3, 'Catherine the Great': 3,
    'Kublai Khan': 3, 'Hongwu Emperor': 3,
    'Kangxi Emperor': 3, 'Emperor Wu of Han': 3,
    'Emperor Gaozu of Han': 3, 'Wu Zetian': 3,
    'Ögedei Khan': 3, 'Möngke Khan': 3,
    'Harun al-Rashid': 3, 'Justinian I': 3,
    'Basil II': 3, 'Trajan': 3,
    'Hadrian': 3, 'Marcus Aurelius': 3,
    'Constantine the Great': 3, 'Frederick the Great': 3,
    'Maria Theresa': 3, 'Gustavus Adolphus of Sweden': 3,
    'Louis XIV of France': 3, 'Henry VIII': 3,
    'Charles V, Holy Roman Emperor': 3, 'Philip II of Macedon': 3,
    'Darius the Great': 3, 'Ramesses II': 3,
    'Hammurabi': 3, 'Cleopatra': 3,
    'Augustus': 4, 'Deng Xiaoping': 3,
    'Alexander Suvorov': 3, 'Helmuth von Moltke the Elder': 3,
    'Epaminondas': 3, 'Arthur Wellesley, 1st Duke of Wellington': 3,
    'Võ Nguyên Giáp': 3, 'Konstantin Rokossovsky': 3,
    'Saigō Takamori': 3, 'Louis-Nicolas Davout': 3,
    'Narses': 3, 'Minamoto no Yoshitsune': 3,
    'Takeda Shingen': 3, 'Uesugi Kenshin': 3,
    'Zhang Fei': 3, 'Koxinga': 3,
    'Aleksandr Vasilevsky': 3, 'Michiel de Ruyter': 3,
    "Henri de La Tour d'Auvergne, Viscount of Turenne": 3, 'Louis, Grand Condé': 3,
    'Maurice de Saxe': 3, 'Tōgō Heihachirō': 3,
    'Trần Hưng Đạo': 3, 'Huo Qubing': 3,
    'Wei Qing': 3, 'Li Jing (Tang dynasty)': 3,
    'Guo Ziyi': 3, 'Xu Da': 3,
    'Bai Qi': 3, 'Li Mu': 3,
    'Han Shizhong': 3, 'Yu Qian': 3,
    'John Churchill, 1st Duke of Marlborough': 3, 'Raimondo Montecuccoli': 3,
    'Bertrand du Guesclin': 3, 'Eulji Mundeok': 3,
    'Amr ibn al-As': 3, "Sa'd ibn Abi Waqqas": 3,
    'Tariq ibn Ziyad': 3, 'Muhammad bin Qasim': 3,
    'Hamilcar Barca': 3, 'Stilicho': 3,
    'Robert E. Lee': 3, 'Chester W. Nimitz': 3,
    'Lian Po': 3, 'Tian Dan': 3,
    'Li Guang': 3, 'Zhou Yu': 3,
    'Lu Xun (Eastern Wu)': 3, 'Zhao Yun': 3,
    'Ma Chao': 3, 'Zhang Liao': 3,
    'Huang Zhong': 3, 'Meng Tian': 3,
    'Ban Chao': 3, 'Wu Qi': 3,
    'Sanada Yukimura': 3, 'Date Masamune': 3,
    'Miyamoto Musashi': 3, 'Simo Häyhä': 3,
    'Ahmad Shah Massoud': 3, 'Omar Mukhtar': 3,
    'Abd el-Krim': 3, 'Crazy Horse': 3,
    'Sitting Bull': 3, 'Geronimo': 3,
    'Baji Rao I': 3, 'Jan Karol Chodkiewicz': 3,
    'Pyotr Bagration': 3, 'Dragut': 3,
    'Joseph Radetzky von Radetz': 3, 'Gebhard Leberecht von Blücher': 3,
    'André Masséna': 3, 'Jean Lannes': 3,
    'Michel Ney': 3, 'Zhang Juzheng': 3,
    'Guan Zhong': 3, 'Shang Yang': 3,
    'Li Si': 3, 'Xiao He': 3,
    'Fang Xuanling': 3, 'Wei Zheng': 3,
    'Di Renjie': 3, 'Yelü Chucai': 3,
    'Zeng Guofan': 3, 'Zuo Zongtang': 3,
    'Li Hongzhang': 3, 'Nizam al-Mulk': 3,
    'Jean-Baptiste Colbert': 3, 'Klemens von Metternich': 3,
    'Charles Maurice de Talleyrand-Périgord': 3, 'Sokollu Mehmed Pasha': 3,
    'Köprülü Mehmed Pasha': 3, 'Pargalı Ibrahim Pasha': 3,
    'Thomas Cromwell': 3, 'Camillo Benso': 3,
    'Jean Monnet': 3, 'Ōkubo Toshimichi': 3,
    'Kido Takayoshi': 3, 'Iwakura Tomomi': 3,
    'Amir Kabir': 3, 'Pyotr Stolypin': 3,
    'Sergei Witte': 3, 'Jeong Do-jeon': 3,
    'Yi I': 3, 'Yao Chong': 3,
    'Raja Todar Mal': 3, 'William Pitt the Younger': 3,
    'Maximilien de Béthune, Duke of Sully': 3, 'Anne Robert Jacques Turgot': 3,
    'Jacques Necker': 3, 'Joseph Fouché': 3,
    'Henry Kissinger': 3, 'George Marshall': 3,
    'Mutsu Munemitsu': 3, 'Sima Yi': 3,
    'Cardinal Richelieu': 3, 'Jules Mazarin': 3,
    'Benjamin Franklin': 3, 'Scipio Africanus': 3,
    'Belisarius': 3, 'Khalid ibn al-Walid': 3,
    'Georgy Zhukov': 3, 'Erich von Manstein': 3,
    'Erwin Rommel': 3, 'Prince Eugene of Savoy': 3,
    'Mikhail Kutuzov': 3, 'Khayr al-Din Barbarossa': 3,
    'Yue Fei': 3, 'Qi Jiguang': 3,
    'Yi Sun-sin': 3, 'Ulysses S. Grant': 3,
    'Oda Nobunaga': 3, 'Tokugawa Ieyasu': 3,
    'Toyotomi Hideyoshi': 3, 'Xiang Yu': 3,
    'Cao Cao': 3, 'Guan Yu': 3,
    'Zheng He': 3, 'Lü Bu': 3,
    'Liu Bei': 3, 'Sun Quan': 3,
    'Cao Pi': 3, 'Cao Zhi': 3,
    'Queen Victoria': 2, 'Elizabeth II': 2,
    'George VI': 2, 'Franz Joseph I of Austria': 2,
    'Louis XVI of France': 2, 'Charles I of England': 2,
    'James VI and I': 2, 'George III of the United Kingdom': 2,
    'Charles II of England': 2, 'Wilhelm II, German Emperor': 2,
    'Anne, Queen of Great Britain': 2, 'John, King of England': 2,
    'Richard III of England': 2, 'Nicholas II of Russia': 2,
    'Francis II, Holy Roman Emperor': 2, 'Napoleon III': 2,
    'Hirohito': 2, 'Tiberius': 2,
    'Claudius': 2, 'Bhumibol Adulyadej': 2,
    'Mohammad Reza Pahlavi': 2, 'Kim Il-sung': 2,
    'Saddam Hussein': 2, 'Muammar Gaddafi': 2,
    'Nikita Khrushchev': 2, 'Boris Yeltsin': 2,
    'Silvio Berlusconi': 2, 'Jimmy Carter': 2,
    'George H. W. Bush': 2, 'John F. Kennedy': 2,
    'Alain Delon': 2, 'Brigitte Bardot': 2,
    'Marlene Dietrich': 2, 'Audrey Hepburn': 2,
    'Marlon Brando': 2, 'Richard Harris': 2,
    'James Stewart': 2, 'Richard Burton': 2,
    'Jean-Paul Belmondo': 2, 'Patrick Swayze': 2,
    'Louis de Funès': 2, 'Robin Williams': 2,
    'Marilyn Monroe': 2, 'Claudia Cardinale': 2,
    'Romy Schneider': 2, 'Gina Lollobrigida': 2,
    'Debbie Reynolds': 2, 'Elizabeth Taylor': 2,
    'Bud Spencer': 2, 'Paul Newman': 2,
    'Charles Bronson': 2, 'Sean Connery': 2,
    'Yul Brynner': 2, 'Gene Hackman': 2,
    'Marcello Mastroianni': 2, 'Mary Pickford': 2,
    'Sarah Bernhardt': 2, 'Humphrey Bogart': 2,
    'Greta Garbo': 2, 'Ingrid Bergman': 2,
    'James Dean': 2, 'Hedy Lamarr': 2,
    'Andrew the Apostle': 2, 'Matthew the Apostle': 2,
    'Saint Nicholas': 2, 'James, son of Zebedee': 2,
    'Mark the Evangelist': 2, 'James, brother of Jesus': 2,
    'Saint Stephen': 2, 'Thomas the Apostle': 2,
    'Luke the Evangelist': 2, 'John the Baptist': 2,
    'Saint Peter': 2, 'Martin of Tours': 2,
    'Anthony of Padua': 2, 'Justin Martyr': 2,
    'Pocahontas': 2, 'Anne Frank': 2,
    'Edgar de Wahl': 2, 'Howard Carter': 2,
    'Draco': 2, 'Deborah': 2,
    'Roland': 2, 'Hattori Hanzō': 2,
    'Charlotte Corday': 2, 'Erich Mielke': 2,
    'Benedict Arnold': 2, 'Sejanus': 2,
    'Hafizullah Amin': 2, 'Lon Nol': 2,
    'Erich Honecker': 2, 'Walter Ulbricht': 2,
    'Todor Zhivkov': 2, 'Lucrezia Borgia': 2,
    "Marie de' Medici": 2, 'Margaret of Valois': 2,
    'Axel von Fersen the Younger': 2, 'Eugène de Beauharnais': 2,
    'Empress Matilda': 2, 'Edward VII': 2,
    'Albert, Prince Consort': 2, 'Heshen': 2,
    'Aristotle Onassis': 2, 'Joseph Goebbels': 2,
    'Karl Dönitz': 2, 'Wilhelm Keitel': 2,
    'Alfred Jodl': 2, 'Joachim von Ribbentrop': 2,
    'Lavrentiy Beria': 2, 'Ernst Röhm': 2,
    'Cesare Borgia': 2, 'Emperor Taishō': 2,
    'Emperor Meiji': 2, 'Victor Emmanuel II of Italy': 2,
    'Harald Bluetooth': 2, 'Leif Erikson': 2,
    'Erik the Red': 2, 'Vercingetorix': 2,
    'Spartacus': 2, 'William Wallace': 2,
    'Giacomo Casanova': 2, 'Howard Hughes': 2,
    'Ivan the Terrible': 2, 'Hatshepsut': 2,
    'Musa I of Mali': 2, 'Haile Selassie': 2,
    'Pope Francis': 2, 'Tutankhamun': 1,
    'Caligula': 1, 'Commodus': 1,
    'Nero': 1, 'Kim Jong-il': 1,
    'Nicolae Ceaușescu': 1, 'Ferdinand Marcos': 1,
    'Pol Pot': 1, 'Leonid Brezhnev': 1,
    'Saparmurat Niyazov': 1, 'Ivana Trump': 1,
    'Grace Kelly': 1, 'Mata Hari': 1,
    'Bernie Madoff': 1, 'O. J. Simpson': 1,
    'Alois Hitler': 1, 'Carlo Buonaparte': 1,
    'Lady Jane Grey': 1, 'Marie Antoinette': 1,
    'Prince Philip, Duke of Edinburgh': 1, 'Rudolf, Crown Prince of Austria': 1,
    'Archduke Franz Ferdinand of Austria': 1, 'Harold Harefoot': 1,
    'Princess Alice of Battenberg': 1, 'Alexandra Feodorovna': 1,
    'Queen Elizabeth The Queen Mother': 1, 'Marie Thérèse of France': 1,
    'Grand Duchess Anastasia Nikolaevna of Russia': 1, 'Princess Sophie of Bavaria': 1,
    'Margot Honecker': 1, 'Nicu Ceaușescu': 1,
    'Sophia of Prussia': 1, 'Jean-Bédel Bokassa': 1,
    'Francisco Macías Nguema': 1, 'Ieng Thirith': 1,
    'Ieng Sary': 1, 'Son Sen': 1,
    'Ratko Mladić': 1, 'Alexandre de Beauharnais': 1,
    'Liu Shan': 1, 'Toyotomi Hideyori': 1,
    'Babrak Karmal': 1, 'Pope John Paul I': 1,
    'Pope Urban VII': 1, 'Pope Leo XI': 1,
    'Pope Pius III': 1, 'Pope Pius VIII': 1,
    'Saint Timothy': 1, 'Jude the Apostle': 1,
    'Matthias the Apostle': 1, 'Saint Lucy': 1,
    'Saint Valentine': 1, 'Saint Lawrence': 1,
    'Pope Linus': 1, 'Jesus': 4,
    'Muhammad': 4, 'Gautama Buddha': 4,
    'Confucius': 4, 'Napoleon': 4,
    'Albert Einstein': 4, 'Isaac Newton': 4,
    'Leonardo da Vinci': 4, 'William Shakespeare': 4,
    'Alexander the Great': 4, 'Qin Shi Huang': 4,
    'Genghis Khan': 4, 'Julius Caesar': 4,
    'Karl Marx': 4, 'Aristotle': 4,
    'Charles Darwin': 4, 'Plato': 4,
    'Socrates': 4, 'Ludwig van Beethoven': 4,
    'Wolfgang Amadeus Mozart': 4, 'Galileo Galilei': 4,
    'Marie Curie': 4, 'Laozi': 4,
    'Pablo Picasso': 4, 'Michelangelo': 4,
    'Nikola Tesla': 4, 'Nicolaus Copernicus': 4,
    'Li Bai': 4, 'Zhuge Liang': 4,
    'Emperor Taizong of Tang': 4, 'Homer': 4,
    'Archimedes': 4, 'Sun Tzu': 4,
    'Sima Qian': 4, 'Du Fu': 4,
    'Su Shi': 4, 'Johann Sebastian Bach': 4,
    'Immanuel Kant': 4, 'Leo Tolstoy': 4,
    'Dante Alighieri': 4, 'René Descartes': 4,
    'Charlemagne': 4, 'Alan Turing': 4,
    'Johann Wolfgang von Goethe': 4, 'Fyodor Dostoevsky': 4,
    'Raphael': 4, 'Rembrandt': 4,
    'Hannibal': 4, 'Cyrus the Great': 4,
    'Euclid': 4, 'Wang Xizhi': 4,
    'Gottfried Wilhelm Leibniz': 4, 'Carl Friedrich Gauss': 4,
    'Johannes Kepler': 4, 'Leonhard Euler': 4,
    'James Clerk Maxwell': 4, 'Michael Faraday': 4,
    'Mahatma Gandhi': 4, 'Abraham Lincoln': 4,
    'George Washington': 4, 'Thomas Aquinas': 4,
    'Avicenna': 4, 'Max Planck': 4,
    'Niels Bohr': 4, 'Ibn al-Haytham': 4,
    'Al-Khwarizmi': 4, 'Miguel de Cervantes': 4,
    'Peter the Great': 4, 'Akbar': 4,
    'Ashoka': 4, 'Mehmed the Conqueror': 4,
    'Suleiman the Magnificent': 4, 'Saladin': 4,
    'Timur': 4, 'Antoine Lavoisier': 4,
    'Louis Pasteur': 4, 'Dmitri Mendeleev': 4,
    'Adam Smith': 4, 'Friedrich Nietzsche': 4,
    'Georg Wilhelm Friedrich Hegel': 4, 'Bernhard Riemann': 4,
    'Han Xin': 4, 'Henri Poincaré': 4,
    'Pierre-Simon Laplace': 4, 'David Hilbert': 4,
    'John von Neumann': 4, 'Srinivasa Ramanujan': 4,
    'Kurt Gödel': 4, 'Richard Feynman': 4,
    'Werner Heisenberg': 4, 'Erwin Schrödinger': 4,
    'Paul Dirac': 4, 'Emmy Noether': 4,
    'Sejong the Great': 4, 'Subutai': 4,
    'Nelson Mandela': 4, 'Winston Churchill': 4,
    'Martin Luther': 4, 'Sigmund Freud': 4,
    'Vincent van Gogh': 4, 'Claude Monet': 4,
    'Frédéric Chopin': 4, 'Victor Hugo': 4,
    'Ernest Rutherford': 4, 'Enrico Fermi': 4,
    'Joseph-Louis Lagrange': 4,
}

# 职业 → 招牌天赋池（原版 FAMOUS_OCCUPATION_POOLS：[正则, "天赋/天赋/..."]）。
FAMOUS_OCCUPATION_POOLS = [
    (re.compile('^SOCCER'), '足球/身体协调/爆发力/反应速度/耐力/预判/好胜心/平衡感/运动模仿/弹跳力'),
    (re.compile('AMERICAN FOOTBALL'), '爆发力/身体协调/投掷准度/反应速度/耐力/好胜心/胆量'),
    (re.compile('BASKETBALL'), '篮球/弹跳力/身体协调/爆发力/反应速度/投掷准度/好胜心/耐力'),
    (re.compile('TABLE TENNIS'), '乒乓球/反应速度/手眼协调/预判/专注力/手稳/好胜心'),
    (re.compile('BOXER'), '拳击/爆发力/反应速度/耐力/耐痛/胆量/好胜心/身体协调'),
    (re.compile('MARTIAL'), '武术/身体协调/爆发力/反应速度/平衡感/自律/运动模仿/耐力'),
    (re.compile('SWIMMER'), '游泳/水性/耐力/爆发力/身体协调/自律'),
    (re.compile('CRICKETER'), '手眼协调/投掷准度/反应速度/身体协调/耐力/好胜心'),
    (re.compile('RACING'), '驾驶/反应速度/胆量/冷静/手眼协调/好胜心/预判'),
    (re.compile('ATHLETE'), '耐力/爆发力/身体协调/反应速度/好胜心/平衡感/自律'),
    (re.compile('CHESS'), '谋略/预判/工作记忆/专注力/逻辑推理/冷静/图案辨识'),
    (re.compile('COMPOSER'), '作曲/和声感/音高辨识/节奏感/乐器演奏/音色辨别/专注力/想象力'),
    (re.compile('MUSICIAN'), '乐器演奏/音高辨识/节奏感/和声感/音色辨别/手指灵活/感染力'),
    (re.compile('SINGER'), '歌唱/感染力/音高辨识/节奏感/音色辨别/舞蹈'),
    (re.compile('DANCER'), '舞蹈/节奏感/身体协调/平衡感/运动模仿/感染力'),
    (re.compile('PAINTER'), '绘画/色彩辨别/审美力/形状记忆/想象力/色彩记忆/手稳/空间推理'),
    (re.compile('CALLIGRAPHER'), '书法/审美力/手稳/形状记忆/专注力/写作'),
    (re.compile('COMIC ARTIST'), '绘画/讲故事/想象力/幽默感/形状记忆/审美力'),
    (re.compile('^ARTIST'), '绘画/审美力/想象力/创意联想/色彩辨别/雕刻'),
    (re.compile('SCULPTOR'), '雕刻/空间推理/手稳/审美力/形状记忆/毅力'),
    (re.compile('ARCHITECT'), '营造/空间推理/审美力/测量/几何/装饰设计/想象力'),
    (re.compile('FASHION DESIGNER'), '审美力/装饰设计/缝纫/色彩辨别/色彩记忆/想象力'),
    (re.compile('^DESIGNER'), '审美力/工业设计/装饰设计/平面设计/空间推理/想象力'),
    (re.compile('JOURNALIST'), '新闻采访/写作/口才/好奇心/词汇量/胆量'),
    (re.compile('WRITER'), '写作/讲故事/词汇量/想象力/语法感/诗歌/情绪感知/长期记忆'),
    (re.compile('FILM DIRECTOR|PRODUCER'), '导演/讲故事/审美力/想象力/领导力/电影摄影/剪辑/情绪感知'),
    (re.compile('COMEDIAN'), '幽默感/电影表演/口音模仿/感染力/运动模仿/情绪感知'),
    (re.compile('ACTOR'), '电影表演/感染力/口音模仿/情绪感知/运动模仿/幽默感'),
    (re.compile('MATHEMATICIAN'), '数量直觉/逻辑推理/抽象思维/心算/几何/图案辨识/工作记忆/专注力'),
    (re.compile('PHYSICIST'), '抽象思维/数量直觉/逻辑推理/实验设计/好奇心/心算/专注力'),
    (re.compile('ASTRONOMER'), '天文观测/数量直觉/几何/历法/测量/细心/好奇心'),
    (re.compile('CHEMIST'), '实验设计/细心/逻辑推理/好奇心/测量/嗅觉辨别'),
    (re.compile('BIOLOGIST'), '植物辨识/好奇心/细心/实验设计/图案辨识/耐心'),
    (re.compile('GEOLOGIST'), '测量/图案辨识/好奇心/细心/攀登/耐力'),
    (re.compile('COMPUTER'), '编程/逻辑推理/抽象思维/数据分析/数量直觉/软件架构'),
    (re.compile('INVENTOR'), '创意联想/机械维修/实验设计/空间推理/毅力/好奇心/电路维修'),
    (re.compile('ENGINEER'), '空间推理/测量/机械维修/数量直觉/营造/电路维修'),
    (re.compile('PSYCHOLOGIST'), '情绪感知/同理心/抽象思维/写作/逻辑推理/好奇心'),
    (re.compile('PHYSICIAN'), '护理/细心/同理心/草药辨识/逻辑推理/冷静'),
    (re.compile('LINGUIST'), '语言习得/语法感/词汇量/口音模仿/翻译/长期记忆'),
    (re.compile('HISTORIAN'), '文献整理/写作/长期记忆/语言习得/条理性/细心'),
    (re.compile('GEOGRAPHER'), '制图/方向感/测量/空间推理/好奇心/耐力'),
    (re.compile('ARCHAEOLOGIST|ANTHROPOLOGIST'), '好奇心/文献整理/细心/耐心/语言习得/图案辨识'),
    (re.compile('SOCIOLOGIST|POLITICAL SCIENTIST'), '抽象思维/写作/逻辑推理/数据分析/同理心/好奇心'),
    (re.compile('ECONOMIST'), '数量直觉/逻辑推理/抽象思维/数据分析/写作/预判'),
    (re.compile('BUSINESS'), '交易/谋略/预判/说服力/领导力/协商/会计'),
    (re.compile('LAWYER|JUDGE'), '口才/逻辑推理/说服力/纠纷调解/冷静/写作/长期记忆'),
    (re.compile('SOCIAL ACTIVIST'), '感染力/口才/说服力/毅力/同理心/领导力/胆量'),
    (re.compile('EXPLORER'), '方向感/胆量/航海/导航/耐力/适应力'),
    (re.compile('PILOT'), '飞行/飞行导航/冷静/反应速度/方向感/胆量'),
    (re.compile('ASTRONAUT'), '飞行/冷静/抗压力/耐力/反应速度/胆量'),
    (re.compile('PIRATE'), '航海/帆船操控/胆量/谋略/导航/领导力'),
    (re.compile('NOBLEMAN'), '驾驭/领导力/谋略/口才/审美力/弓术'),
    (re.compile('PUBLIC WORKER'), '条理性/协商/细心/耐心/文献整理/合作性'),
    (re.compile('POLITICIAN|DIPLOMAT'), '口才/说服力/协商/谋略/领导力/冷静/感染力'),
]

# 能"用上"稀有天赋的职业（原版 CAREER_FIT）：(天赋索引, 职业正则, 改行后的职业名)
CAREER_FIT = [
    (133, re.compile('足球|运动员|教练'), '足球运动员'),
    (135, re.compile('篮球|运动员|教练'), '篮球运动员'),
    (136, re.compile('乒乓|运动员|教练'), '乒乓球运动员'),
    (134, re.compile('拳击|运动员|教练'), '拳击手'),
    (132, re.compile('运动员|教练'), '教练'),
    (151, re.compile('电竞|主播'), '电竞选手'),
    (109, re.compile('程序|工程师|研究'), '程序员'),
    (139, re.compile('程序|工程师'), '程序员'),
    (145, re.compile('程序|工程师|设计'), '程序员'),
    (155, re.compile('程序|工程师'), '程序员'),
    (160, re.compile('程序|工程师|研究|分析'), '算法工程师'),
    (110, re.compile('分析|研究|会计|程序'), '数据分析师'),
    (148, re.compile('程序|工程师'), '安全工程师'),
    (157, re.compile('程序|工程师|运维'), '运维工程师'),
    (141, re.compile('工程师|研究'), '芯片工程师'),
    (111, re.compile('工程师|研究|维修'), '电子工程师'),
    (69, re.compile('歌手|音乐|主播|演员'), '歌手'),
    (76, re.compile('音乐|歌手'), '音乐人'),
    (75, re.compile('音乐|歌手'), '乐手'),
    (125, re.compile('演员'), '演员'),
    (73, re.compile('画|设计|艺术'), '画家'),
    (147, re.compile('画|设计'), '插画师'),
    (79, re.compile('作家|作者|记者|编辑|创作者'), '作家'),
    (77, re.compile('诗人|作家|编辑'), '诗人'),
    (80, re.compile('导演|摄影|创作者'), '导演'),
    (126, re.compile('摄影|导演'), '摄影师'),
    (158, re.compile('创作者|主播'), '网络创作者'),
    (107, re.compile('飞行员'), '飞行员'),
]

# 职业 → 招牌技能（原版 HISTORICAL_SKILLS）。
HISTORICAL_SKILLS = {
    'ACTOR': '电影表演', 'ARCHITECT': '营造',
    'BASKETBALL PLAYER': '篮球', 'BIOLOGIST': '实验设计',
    'BOXER': '拳击', 'CHEMIST': '实验设计',
    'COMPOSER': '作曲', 'COMPUTER SCIENTIST': '编程',
    'DANCER': '舞蹈', 'DIPLOMAT': '协商',
    'FILM DIRECTOR': '导演', 'HISTORIAN': '文献整理',
    'JOURNALIST': '新闻采访', 'MARTIAL ARTS': '武术',
    'MUSICIAN': '乐器演奏', 'PAINTER': '绘画',
    'PILOT': '飞行', 'SCULPTOR': '雕刻',
    'SINGER': '歌唱', 'SOCCER PLAYER': '足球',
    'SWIMMER': '游泳', 'TABLE TENNIS PLAYER': '乒乓球',
    'WRITER': '写作', 'WRESTLER': '摔跤',
}

# 各职业类别（科学家/将领/...）的智力上限（原版 HISTORICAL_MIND）。
HISTORICAL_MIND = (97, 95, 82, 86, 85, 77, 68)

# 名人六属性的评分依据文案（原版 HISTORICAL_ATTRIBUTE_BASIS）。
HISTORICAL_ATTRIBUTE_BASIS = ('参考生平寿命、职业的身体要求与相关专长。', '参考本人职业、公开成就与相关专长。', '参考生平记载中的际遇与心境。', '参考 Pantheon 历史知名度及在人物卡名单中的次序。', '参考画像、照片与同时代人的描述。', '参考所处年代、寿命及有记录的重要际遇。')

# 逐个名人的手工修正（原版 HISTORICAL_CASES）。
HISTORICAL_CASES = {
    'Q859': {'body': 122},
    'Q913': {'body': 108},
    'Q91': {'body': 112},
    'Q8479': {'body': 124},
    'Q3044': {'body': 112},
    'Q720': {'body': 118},
    'Q8409': {'body': 118},
    'Q5588': {'body': [18, 24]},
    'Q8007': {'body': [39, 28]},
    'Q762': {'body': 108, 'looks': 115},
    'Q42786': {'looks': 142},
    'Q106529': {'looks': 140},
    'Q34851': {'looks': 142},
    'X89299638955': {'looks': 138},
    'Q5679': {'looks': 122},
    'Q36107': {'body': 146},
    'Q4604': {'body': 118, 'why': {'0': '身材高大，精通射箭和驾车，活到七十多岁。'}, 'source': 'https://en.wikipedia.org/wiki/Confucius'},
    'Q937': {'mind': 154, 'why': {'1': '创立相对论，并因光电效应定律获诺贝尔物理学奖。'}, 'source': 'https://www.nobelprize.org/prizes/physics/1921/einstein/facts/'},
    'Q7186': {'mind': 151, 'why': {'1': '研究放射性，分别获得诺贝尔物理学奖和化学奖。'}, 'source': 'https://www.nobelprize.org/prizes/chemistry/1911/marie-curie/facts/'},
    'Q17714': {'mind': 147, 'body': [21, 20], 'luck': 86, 'why': {'0': '成年后患运动神经元病，行动能力逐步受限。', '1': '在黑洞物理与宇宙学研究中取得重要成果。', '5': '确诊后仍继续生活和研究数十年。'}, 'source': 'https://www.cai.cam.ac.uk/stephen-hawking-caius-speech'},
    'Q16397': {'body': 143, 'why': {'0': '少年时代开始习武，成年后从事武术教学和动作电影。'}, 'source': 'https://brucelee.com/bruce-lee/'},
    'Q4616': {'looks': 146, 'luck': 36, 'why': {'4': '她的银幕形象成为二十世纪流行文化的一部分。', '5': '获得广泛的事业机会，36 岁时去世。'}, 'source': 'https://www.smithsonianmag.com/arts-culture/just-the-right-touch-73544002/'},
    'Q38203': {'mind': 109, 'luck': 39, 'why': {'1': '幼年失去视听能力后，学会多种沟通方式并从事写作。', '5': '幼年失去视听能力，后来得到安妮·沙利文长期指导。'}, 'source': 'https://www.afb.org/about-afb/history/online-museums/helen-keller-museum/childhood'},
    'Q8023': {'luck': 46, 'why': {'5': '生平有超过 27 年在狱中度过，获释后出任南非总统。'}, 'source': 'https://www.nelsonmandela.org/trials-and-prison-chronology'},
    'Q5582': {'luck': 32, 'why': {'5': '生前经历健康困扰，艺术声誉主要在身后扩大。'}, 'source': 'https://www.vangoghmuseum.nl/en/art-and-stories/stories/vincents-illness-and-the-healing-power-of-art'},
}



# ---------------------------------------------------------------- ABILITIES

def _ability_multiplier(seed):
    """原版：`randomFor(7001 + seed*857, 0xbb67ae85)` 推出的 multiplier/offset。"""
    rng = random_for(7001 + seed * 857, 0xBB67AE85)
    multiplier = 2 * js_floor(rng() * (TOTAL / 2)) + 1
    if multiplier % 5 == 0:
        multiplier += 2
    return multiplier, js_floor(rng() * TOTAL)


def _build_abilities():
    result = []
    for raw in data.ABILITIES:
        name = raw['name']
        multiplier, offset = _ability_multiplier(raw['seed'])
        since = raw.get('since')
        until = raw.get('until')
        result.append({
            'name': name,
            'since': since,                       # None = 原版 undefined
            'until': math.inf if until is None else until,
            'min_age': ABILITY_MIN_AGE.get(name),  # None = 原版 undefined
            'seed': raw['seed'],
            'description': raw['description'],
            'examples': raw.get('examples'),
            'multiplier': multiplier,
            'offset': offset,
        })
    return result


ABILITIES = _build_abilities()
ABILITY_INDEX_BY_NAME = {ability['name']: index for index, ability in enumerate(ABILITIES)}
ABILITY_INDEX = ABILITY_INDEX_BY_NAME


def _since(ability):
    """原版 `ability.since ?? -1e9`（undefined 比较恒为 false，等价于 -inf）。"""
    value = ability['since']
    return -math.inf if value is None else value


def _min_age(ability):
    return ability['min_age'] or 0


def _name_set(names):
    return frozenset(
        ABILITY_INDEX_BY_NAME[name] for name in names.split('/') if name in ABILITY_INDEX_BY_NAME
    )


PHYSICAL_TRAITS = frozenset({'耐力', '爆发力', '身体协调', '反应速度', '运动模仿'})
COGNITIVE_TRAITS = frozenset({'空间推理', '数量直觉', '情景记忆', '语言习得', '图案辨识', '创意联想', '专注力'})
PHYSICAL_SKILLS = frozenset({'攀登', '游泳', '舞蹈', '驾驭', '弓术', '摔跤', '武术', '篮球', '乒乓球', '足球', '拳击', '运动训练'})
COGNITIVE_SKILLS = frozenset({
    '算术', '几何', '天文观测', '实验设计', '编程', '数据分析', '会计', '制图', '翻译', '导航',
    '软件架构', '芯片设计', '计算机图形', '飞行导航', '数据可视化', '机器学习', '自动化', '网页开发',
})
MIND_TALENTS = _name_set(
    '逻辑推理/抽象思维/数量直觉/心算/工作记忆/长期记忆/类比能力/谋略/预判/口才/说服力/语言习得/词汇量'
    '/语法感/空间推理/图案辨识/实验设计/几何/算术/专注力/规律学习/想象力/创意联想/写作/作曲/编程'
    '/领导力/协商/情景记忆/好奇心'
)
BODY_TALENTS = _name_set(
    '耐力/爆发力/身体协调/反应速度/平衡感/握力/弹跳力/投掷准度/水性/耐痛/愈合力/耐寒/足球/篮球'
    '/乒乓球/拳击/武术/摔跤/游泳/舞蹈/攀登/运动模仿'
)
PHYSICAL_INNATE = [ability for ability in ABILITIES if ability['name'] in PHYSICAL_TRAITS]
COGNITIVE_INNATE = [ability for ability in ABILITIES if ability['name'] in COGNITIVE_TRAITS]
PHYSICAL_ABILITY_INDICES = [
    i for i, ability in enumerate(ABILITIES)
    if ability['name'] in PHYSICAL_TRAITS or ability['name'] in PHYSICAL_SKILLS
]
MODERN_TALENTS = [
    i for i, ability in enumerate(ABILITIES)
    if ability['since'] is not None and ability['since'] >= 1850 and ability['min_age']
]

# 原版 abilityRanks 用的"天赋时代池"
ABILITY_ERAS = sorted({
    value
    for ability in ABILITIES
    for value in (ability['since'], ability['until'])
    if value is not None and math.isfinite(value)
})
ABILITY_POOLS = [
    [
        i for i, ability in enumerate(ABILITIES)
        if not ability['min_age']
        or (era >= ability['since'] and era < ability['until'])
    ]
    for era in ABILITY_ERAS
]

# 名气相关
PUBLIC_ROLE = re.compile('作者|学者|官员|说书|艺人|演员|歌手|音乐|记者|编辑|运动员|创作者|教师|研究|医者|商人|商贩|行商|掌柜|店主|书吏|抄写')
LARGE_AUDIENCE = re.compile('作者|记者|艺人|演员|歌手|音乐|运动员|创作者|官员')
IMAGE_ROLE = re.compile('演员|歌手|创作者')
AGRARIAN = re.compile('农|耕|牧|采集|编篮|制绳|摘果|樵|渔民|放羊')
RACING = re.compile('RACING')
POPE = re.compile('^Pope ')
SPORTS_OCCUPATIONS = frozenset({
    'AMERICAN FOOTBALL PLAYER', 'ATHLETE', 'BASEBALL PLAYER', 'BASKETBALL PLAYER', 'BOXER',
    'CRICKETER', 'CYCLIST', 'DANCER', 'GYMNAST', 'MARTIAL ARTS', 'SOCCER PLAYER', 'SWIMMER',
    'TABLE TENNIS PLAYER', 'TENNIS PLAYER', 'WRESTLER',
})
RESEARCH_OCCUPATIONS = frozenset({
    'ANTHROPOLOGIST', 'ARCHAEOLOGIST', 'ASTRONOMER', 'BIOLOGIST', 'CHEMIST',
    'COMPUTER SCIENTIST', 'ECONOMIST', 'LINGUIST', 'MATHEMATICIAN', 'PHYSICIST',
    'POLITICAL SCIENTIST', 'PSYCHOLOGIST', 'SOCIOLOGIST',
})
FAMOUS_WARRIORS = frozenset({
    '项羽', '吕布', '关羽', '张飞', '赵云', '马超', '典韦', '许褚', '李存孝', '霍去病', '李广',
    '薛仁贵', '尉迟恭', '秦琼', '岳飞', '常遇春', '斯巴达克斯', '列奥尼达一世', '阿喀琉斯',
    '亚历山大大帝', '理查一世', '汉尼拔', '冉闵', '高长恭', '罗成', '杨再兴', '戚继光', '宫本武藏',
    '本多忠胜', '真田幸村', '源义经', '乙支文德', '西莫·海耶', '萨拉丁', '贝尔特朗·杜·盖克兰',
    '威廉·华莱士', '罗伯特一世', '贞德', '圣女贞德', '图帕克·阿马鲁',
})
WRITTEN_CULTURES = frozenset({
    'korea', 'eastafrica', 'turkish', 'russian', 'british', 'iberian', 'italian', 'french', 'brazil',
    'vietnam', 'thai', 'filipino', 'southasiaMuslim', 'chinaEarly', 'chinaImperial', 'chinaModern',
    'japan', 'india', 'tamil', 'iran', 'persian', 'west', 'westAncient', 'mediterranean', 'egypt',
    'nileLate', 'europe', 'north', 'spanish', 'swahili', 'indoModern', 'southeast',
})
FAMOUS_CRAFT_NAMES = frozenset(FAMOUS_CRAFT.values())


def job_table(text):
    """原版 jobTable(text)：`'教师*5/...'` → [(5, '教师'), ...]。"""
    result = []
    for entry in text.split('/'):
        parts = entry.split('*')
        name = parts[0]
        weight = float(parts[1]) if len(parts) > 1 and parts[1] else 1
        result.append((weight, name))
    return result


JOB_TABLE_MODERN = job_table(
    '教师*5/小店店主*5/商人*4/工程师*3/公务员*3/会计*2/程序员*2/医师*1.5/研究人员*1.5/设计师*1.5'
    '/律师*1/记者*1/编辑*1/网络创作者*.8/音乐人*.5/演员*.4/运动员*.4'
)
JOB_TABLE_1920 = job_table(
    '教师*5/店主*5/商人*4/职员*4/工程师*2/会计*2/医师*1.5/律师*1/记者*1/编辑*1/音乐人*.5/演员*.4/运动员*.4'
)
JOB_TABLE_1500 = job_table('商贩*5/商人*3/掌柜*3/医者*1.5/书吏*1.5/说书人*.6/学者*.8/印刷工*.6')
JOB_TABLE_ANTIQUE = job_table('市集商贩*5/手艺人*5/书吏*1.2/医者*1/抄写员*.8/行商*2/学者*.5')
JOB_TABLE_PREHISTORIC = job_table('交换货物的行商/手艺人/搬运工')


# ---------------------------------------------------------------- 天赋抽取

def curated_talents(talents):
    """原版 curatedTalents(talents)：手工天赋行 [name, rank, fromAge] → tag。"""
    return [
        {'i': ABILITY_INDEX_BY_NAME.get(name), 'rank': rank, 'tier': tier_for_rank(rank),
         'fromAge': from_age}
        for name, rank, from_age in talents
    ]


def ability_ranks(identity, year):
    """原版 abilityRanks(identity, year)：该年份可选天赋池里的名次。"""
    index = identity['id'] - 1
    era = -1
    for position, since in enumerate(ABILITY_ERAS):
        if since <= year:
            era = position
    pool = ABILITY_POOLS[max(0, era)]
    return [{'i': i, 'rank': rank_at(ABILITIES[i], index)} for i in pool]


def abilities(identity, age, year, aptitude=None):
    """原版 abilities(identity, age, year, aptitude)：一个人此生的天赋标签。"""
    ranks = ability_ranks(identity, year)
    tags = []
    for item in ranks:
        if item['rank'] > R_THRESHOLD:
            continue
        tags.append({'i': item['i'], 'rank': item['rank'], 'tier': tier_for_rank(item['rank'])})
    early = early_talent(identity, age)
    if early:
        tags.append(early)
    tags.sort(key=lambda tag: tag['rank'])
    return tags


def early_talent(identity, age):
    """原版 earlyTalent(identity, age)：出生早于现代技艺的人偶尔也有稀世天赋。"""
    if identity.get('historical') or age < 96:
        return None
    index = identity['id'] - 1
    lucky = random_for(identity['id'], 0x7E1A0C31)() < 0.02
    best = None
    for i in MODERN_TALENTS:
        if ABILITIES[i]['since'] <= identity['birth'] + 110:
            continue
        rank = rank_at(ABILITIES[i], index)
        if rank <= RARITIES[2]['threshold'] or (lucky and rank <= R_THRESHOLD):
            if best is None or rank < best['rank']:
                best = {'i': i, 'rank': rank, 'tier': tier_for_rank(rank), 'early': True}
    return best


CAREER_FIT_INDICES = None


def _career_fits():
    """原版 CAREER_FIT：天赋索引 + 职业正则 + 若不合身会"改行"的职业名。"""
    global CAREER_FIT_INDICES
    if CAREER_FIT_INDICES is None:
        CAREER_FIT_INDICES = [
            {'i': index, 'fits': pattern, 'job': job}
            for index, pattern, job in CAREER_FIT
        ]
    return CAREER_FIT_INDICES


def career_talent(tags, year, age):
    """原版 careerTalent(tags, year, age)：能把稀有天赋用上的职业。"""
    if year < 1950 or age < 216:
        return None
    best = None
    for fit in _career_fits():
        tag = None
        for candidate in tags:
            if candidate['i'] == fit['i'] and not candidate.get('early') and candidate['tier'] >= 2:
                tag = candidate
                break
        if tag and (best is None or tag['rank'] < best['tag']['rank']):
            best = {'i': fit['i'], 'fits': fit['fits'], 'job': fit['job'], 'tag': tag}
    return best


# ---------------------------------------------------------------- 名人天赋

def famous_order(person_id):
    """原版 famousOrder(id)：历史知名度次序（不在表里就排在最后）。"""
    return HISTORICAL_FAME_INDEX.get(person_id, len(data.HISTORICAL_ROWS))


_merit_cache = {}


def famous_merit(person_id):
    """原版 famousMerit(id)：功绩 0..4（决定卡面稀有度）。"""
    if person_id == CHIANG_ID or person_id == BUFFETT_ID:
        return 4
    if person_id in _merit_cache:
        return _merit_cache[person_id]
    row = data.PEOPLE_BY_ID.get(person_id)
    order = famous_order(person_id)
    merit = None
    if row is not None:
        merit = FAMOUS_MERIT_BY_NAME.get(row[16])
    if merit is None and row is not None:
        category = row[2]
        if POPE.search(row[16] or ''):
            merit = 2
        elif category == 4:
            merit = 2
        elif category == 2:
            merit = 3 if order < 600 else 2
        elif category == 3:
            merit = 3 if order < 1000 else 2
        else:
            merit = 3
    if merit is None:
        merit = 3
    _merit_cache[person_id] = merit
    return merit


def signature_rank(person_id, order, k):
    """原版 signatureRank(id, order, k)：招牌天赋的名次。"""
    merit = famous_merit(person_id)
    h = person_id + k * 7919
    if merit >= 4:
        span = 10 if order < 10 else (100 if order < 200 else 1000)
        return 1 + h % span
    return (0, 10 ** 7, 10 ** 5, 10 ** 3)[merit] + 1 + h % (0, 9 * 10 ** 8, 99 * 10 ** 5, 99 * 10 ** 3)[merit]


def famous_pool(category_index, occupation):
    """原版 famousPool(categoryIndex, occupation)：该名人的天赋池（索引列表）。"""
    occ = occupation or ''
    by_role = None
    if 1 <= category_index <= 5 and occ not in FAMOUS_CRAFT_NAMES:
        by_role = FAMOUS_TALENT_POOLS.get(HISTORICAL_CATEGORIES[category_index])
    if by_role is None:
        by_role = None
        for pattern, pool in FAMOUS_OCCUPATION_POOLS:
            if pattern.search(occ):
                by_role = pool
                break
    if by_role is None:
        by_role = FAMOUS_TALENT_POOLS.get(HISTORICAL_CATEGORIES[category_index]) or ''
    names = (by_role + '/' + FAMOUS_FALLBACK).split('/')
    return [ABILITY_INDEX_BY_NAME[name] for name in names if name in ABILITY_INDEX_BY_NAME]


def famous_talents(person_id, birth, category_index, occupation, existing):
    """原版 famousTalents(id, birth, categoryIndex, occupation, existing)。"""
    order = famous_order(person_id)
    merit = famous_merit(person_id)
    if merit < 4:
        count = (0, 3, 5, 7)[merit]
    else:
        count = 14 if order < 10 else (11 if order < 100 else (8 if order < 900 else 6))
    below = 0 if merit >= 4 else RARITIES[merit]['threshold'] + 1
    r = random_for(person_id, 0x7A1E57)
    out = []
    taken = set()
    pool = [
        i for i in famous_pool(category_index, occupation)
        if (ABILITIES[i]['since'] if ABILITIES[i]['since'] is not None else -1e9) <= birth + 30
        and (ABILITIES[i]['until'] if ABILITIES[i]['until'] is not None else 1e9) > birth
    ]
    signature = sorted([signature_rank(person_id, order, 0), signature_rank(person_id, order, 1)])
    if signature[1] == signature[0]:
        signature[1] += 1
    for k, i in enumerate(pool[:2]):
        rank = signature[k]
        out.append({'i': i, 'rank': rank, 'tier': tier_for_rank(rank)})
        taken.add(i)
    for tag in existing:
        if tag['i'] in taken or len(out) >= count:
            continue
        rank = max(tag['rank'], signature[1] + 1 + tag['i'], below)
        out.append({'i': tag['i'], 'rank': rank, 'tier': tier_for_rank(rank)})
        taken.add(tag['i'])
    for i in pool[2:]:
        if len(out) >= count:
            break
        if i in taken:
            continue
        taken.add(i)
        roll = r()
        if roll < 0.08:
            rank = 1 + js_floor(r() * 1000)
        elif roll < 0.3:
            rank = 1001 + js_floor(r() * 99000)
        elif roll < 0.65:
            rank = 100001 + js_floor(r() * 9.8e6)
        else:
            rank = 2e7 + js_floor(r() * 9.7e8)
        kept = max(rank, signature[1] + 1 + i, below)
        out.append({'i': i, 'rank': kept, 'tier': tier_for_rank(kept)})
    return out


# ---------------------------------------------------------------- 属性下限 / 职业 / 名气

def trait_floor(tags, traits, skills, physical, seed_rank=None):
    """原版 traitFloor(tags, traits, skills, physical, seedRank = TOTAL/2)。"""
    if seed_rank is None:
        seed_rank = TOTAL / 2
    pct = 0
    for tag in tags:
        name = ABILITIES[tag['i']]['name']
        innate = name in traits
        if not innate and name not in skills:
            continue
        direct = physical and name in ('耐力', '爆发力', '身体协调')
        if direct:
            floor = (0, 76, 90, 97, 99.2)[tag['tier']]
        elif innate:
            floor = (0, 69, 84, 94, 97.5)[tag['tier']]
        else:
            floor = (0, 62, 77, 88, 95)[tag['tier']]
        variation = min(98.8, max(0, 99.6 - floor)) * percentile_of_rank(seed_rank) * 0.003
        pct = max(pct, floor + variation)
    return pct


def profession_context(identity, year, age, original_role):
    """原版 professionContext(identity, year, age, originalRole)：城市化 + 可能的职业改写。"""
    if identity.get('historical'):
        return {'role': original_role, 'urban': False}
    rng = random_for(identity['id'], 0x5279D8EF)
    farming = bool(AGRARIAN.search(original_role or ''))
    if year >= 2000:
        urban_chance = 0.59
    elif year >= 1950:
        urban_chance = 0.44
    elif year >= 1850:
        urban_chance = 0.28
    elif year >= 1500:
        urban_chance = 0.17
    elif year >= 0:
        urban_chance = 0.10
    elif year >= -3000:
        urban_chance = 0.065
    else:
        urban_chance = 0
    urban = rng() < urban_chance * (0.34 if farming else 1)
    if age < 216 or not urban or rng() > 0.43:
        return {'role': original_role, 'urban': urban}
    if year >= 2005:
        choices = JOB_TABLE_MODERN
    elif year >= 1920:
        choices = JOB_TABLE_1920
    elif year >= 1500:
        choices = JOB_TABLE_1500
    elif year >= -3000 and identity['profile'] in WRITTEN_CULTURES:
        choices = JOB_TABLE_ANTIQUE
    else:
        choices = JOB_TABLE_PREHISTORIC
    return {'role': weighted(choices, rng), 'urban': urban}


def fame_exposure(year, age, career, rank, looks=50):
    """原版 fameExposure(year, age, {role, urban}, rank, looks)。"""
    if year >= 2005:
        time = 40
    elif year >= 1995:
        time = 33
    elif year >= 1950:
        time = 23 + (year - 1950) * 0.19
    elif year >= 1800:
        time = 10 + (year - 1800) * 0.08
    elif year >= 1450:
        time = 6 + (year - 1450) * 0.01
    elif year >= 0:
        time = 2 + (year / 1450) * 4
    elif year >= -3500:
        time = 1
    else:
        time = 0
    role = career['role'] or ''
    public_role = bool(PUBLIC_ROLE.search(role))
    large_audience = bool(LARGE_AUDIENCE.search(role))
    isolated = (not career['urban']) and bool(AGRARIAN.search(role))
    if age < 72:
        career_age = -11
    elif age < 216:
        career_age = -6
    else:
        career_age = min(9, (age - 216) / 75)
    reach = 9 if career['urban'] else (-9 if isolated else 0)
    if year >= 1920 and IMAGE_ROLE.search(role):
        image_reach = (looks - 50) * 0.11
    else:
        image_reach = 0
    occupation = (19 if large_audience else (12 if public_role else 0)) + image_reach
    return {
        'score': percentile_of_rank(rank) * 0.72 + time + career_age + reach + occupation,
        'publicRole': public_role,
        'largeAudience': large_audience,
        'isolated': isolated,
    }


def ordinary_fame_rank(rank, year, age, exposure):
    """原版 ordinaryFameRank(rank, year, age, exposure)。"""
    from .attributes import attribute_percentile

    historical_ssr = len(HISTORICAL_FAME_ORDER) - HISTORICAL_FAME_UR
    urban_career = exposure['publicRole'] or exposure['score'] >= 92
    if age >= 180 and not (year < 1450 and exposure['isolated']):
        if year >= 1995:
            penalty = 1 if urban_career else 4
        elif year >= 1800:
            penalty = 2 if urban_career else 12
        else:
            penalty = 3 if urban_career else 35
        tail = rank * penalty
        if tail <= R_THRESHOLD:
            extra = historical_ssr if tail > RARITIES[4]['threshold'] - HISTORICAL_FAME_UR else 0
            return tail + HISTORICAL_FAME_UR + extra
    return rank_for_percentile(min(98.95, attribute_percentile(2, exposure['score'])))


# ---------------------------------------------------------------- 历史名人

def historical_skill_index(historical):
    """原版 historicalSkillIndex(historical)：职业对应的招牌技能索引。"""
    if historical is None:
        return None
    title = historical.get('title') or ''
    name = '武术' if '武术家' in title else HISTORICAL_SKILLS.get(historical.get('occupation'))
    return ABILITY_INDEX_BY_NAME.get(name)


def legacy_historical_abilities(identity, age, year):
    """原版 legacyHistoricalAbilities(identity, age, year)。"""
    historical = identity['historical']
    tags = historical.get('attributeTags')
    if identity['id'] == CHIANG_ID:
        return tags
    i = historical_skill_index(historical)
    ability = ABILITIES[i] if i is not None and 0 <= i < len(ABILITIES) else None
    if ability is None:
        return tags
    if (year < _since(ability) or year >= ability['until']
            or age < _min_age(ability) + 72
            or any(tag['i'] == i for tag in tags)):
        return tags
    order = famous_order(identity['id'])
    if order < 10:
        bonus = 10
    elif order < 200:
        bonus = 100
    elif order < 900:
        bonus = 1000
    else:
        bonus = 5000
    rank = signature_rank(identity['id'], order, 2) + bonus
    return sorted(tags + [{'i': i, 'rank': rank, 'tier': tier_for_rank(rank)}],
                  key=lambda tag: tag['rank'])


def historical_profile(person_id):
    """原版 historicalProfile(id)。"""
    return data.historical_profile(person_id)


def historicalAgeBoundaries(identity):  # noqa: N802 - 与原版同名
    """原版 historicalAgeBoundaries({id, historical, birthMonth, maxAge})。"""
    person_id = identity['id']
    historical = identity['historical']
    birth_month = identity['birthMonth']
    max_age = identity['maxAge']
    profile = historical_profile(person_id)
    if profile:
        changes = profile[1]
        talents = profile[2]
        wishes = profile[3]
        points = [change[0] for change in changes]
        points += [tag[2] for tag in talents]
        points += [wish[0] for wish in wishes]
        inner = sorted({age for age in points if 0 < age <= max_age})
        return sorted([0] + inner + [max_age + 1])
    i = historical_skill_index(historical)
    skill = ABILITIES[i] if i is not None and 0 <= i < len(ABILITIES) else None
    biography = HISTORICAL_CASES.get(historical.get('qid')) or {}
    milestones = []
    if skill is not None:
        milestones.append(max(_min_age(skill) + 72, skill['since'] * 12 - birth_month))
        milestones.append(skill['until'] * 12 - birth_month)
    body = biography.get('body')
    if isinstance(body, list):
        milestones.append(body[0] * 12)
    if 'looks' in biography:
        milestones.append(16 * 12)
    inner = sorted({age for age in milestones if 0 < age <= max_age})
    return [0] + inner + [max_age + 1]


def historical_card_target(person_id, merit):
    """原版 historicalCardTarget(id, merit)：名人卡的目标 X（稀有度由功绩决定）。"""
    from .attributes import SCORE_A, SCORE_Q, fd_log, fd_pow

    if person_id == CHIANG_ID:
        return SCORE_A * fd_pow(SCORE_Q, 6.2)
    if person_id == BUFFETT_ID:
        return SCORE_A * fd_pow(SCORE_Q, 6.9)
    count = len(HISTORICAL_FAME_ORDER)
    order = HISTORICAL_FAME_INDEX.get(person_id, count)
    lo, hi = [(0, 0), (104, 118), (121, 138), (141, 158), (161, 174)][merit]
    score = min(hi, lo + (hi - lo) * (1 - fd_log(order + 1) / fd_log(count))
                + random_for(person_id, 0x5C0E)() * 3)
    return SCORE_A * fd_pow(SCORE_Q, (score - 100) / 10)


def historical_talents(identity):
    """原版 historicalIdentity 里的天赋装配（identity.py 会用到）。

    返回 `{'tags': [...], 'attributeTags': [...]}`：
      tags          = 手工编辑天赋（按 rank 排序）
      attributeTags = 若无手工 profile，则是 legacy 属性用的天赋标签
    """
    person_id = identity['id']
    historical = identity['historical']
    editorial = HISTORICAL_EDITORIAL_TALENTS.get(str(person_id)) or []
    tags = sorted(curated_talents(editorial), key=lambda tag: tag['rank'])
    if historical_profile(person_id):
        attribute_tags = None
    else:
        row = data.PEOPLE_BY_ID.get(person_id)
        talents = [{'i': item[0], 'rank': item[1], 'tier': item[2]} for item in (row[15] or [])]
        name = row[1]
        occupation = FAMOUS_CRAFT.get(name) or data.occupation_of(person_id)
        category_index = row[2]
        birth = js_floor(row[4] / 12)
        if person_id == CHIANG_ID:
            attribute_tags = sorted(talents, key=lambda tag: tag['rank'])
        else:
            attribute_tags = sorted(
                famous_talents(person_id, birth, category_index, occupation, talents),
                key=lambda tag: tag['rank'],
            )
    return {'tags': tags, 'attributeTags': attribute_tags}
