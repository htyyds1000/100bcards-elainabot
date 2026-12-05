"""`render/px_scene.py`（原版 `pxBuild`/`pxPaint` 移植）的黄金基准测试。

样本的 `sha` 全部来自 `dev/tools/ref_harness.mjs`（Node 加载原版引擎跑出的真值），
即 `sha256(pxPaint(pxBuild(snapshot(id,age)), t=0))`。
`person` 只保留渲染层实际读取的字段（id/age/name/year/region/profile/role/female/historical），
与完整 `snapshot()` 逐字节等价——`test_scene_matches_reference_harness` 用完整快照复核。
"""

from __future__ import annotations

import hashlib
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

from plugins.bcards100.render.px_scene import (  # noqa: E402
    PX_H,
    PX_W,
    build_scene,
    culture,
    figure,
    paint,
)

SAMPLES = [
    {'culture': 'stone', 'sha': 'dec0f067591fc5dbee72ff1e98863a878273639c173f7a234520bb8a63f7510c',
     'person': {'id': 1,
         'age': 240,
         'name': '深雨·娅尼',
         'year': -189979,
         'region': '东非',
         'profile': 'early',
         'role': '编篮人',
         'female': True,
         'historical': None}},
    {'culture': 'china', 'sha': '1e59bb303133ae5b93e2d35cb6cbf36daa9d6b786c0c647d25fc38b01f0e6a5c',
     'person': {'id': 45571033941,
         'age': 98,
         'name': '董季秀',
         'year': -54,
         'region': '东亚',
         'profile': 'chinaEarly',
         'role': '孩童',
         'female': True,
         'historical': None}},
    {'culture': 'republic', 'sha': '5c61eb109527561ffb5fecfc7983c64b9f5f2e512d13a4f2a960b12e2ebcd8fb',
     'person': {'id': 86016541883,
         'age': 1080,
         'name': '虚云',
         'year': 1930,
         'region': '东亚',
         'profile': 'chinaImperial',
         'role': '僧人',
         'female': False,
         'historical': {'categoryIndex': 5, 'occupation': 'RELIGIOUS FIGURE', 'qid': '', 'country': 'CN'}}},
    {'culture': 'republic', 'sha': '0ea80469cce53e63b43612b6f4b2444b9c0d7cf07cd041b6237f19c3d9c6d804',
     'person': {'id': 88202537867,
         'age': 600,
         'name': '蒋介石',
         'year': 1937,
         'region': '东亚',
         'profile': 'chinaImperial',
         'role': '统帅',
         'female': False,
         'historical': {'categoryIndex': 3, 'occupation': 'MILITARY PERSONNEL', 'qid': 'Q16574', 'country': 'CN'}}},
    {'culture': 'modern', 'sha': '4f4a8297e6e6c6d0cd1f73971833140b8f34884c19937cde043c2656ccb67d9b',
     'person': {'id': 100000000001,
         'age': 480,
         'name': '沃伦·巴菲特',
         'year': 1970,
         'region': '美洲',
         'profile': 'north',
         'role': '投资家',
         'female': False,
         'historical': {'categoryIndex': 6, 'occupation': 'BUSINESSPERSON', 'qid': 'Q47213', 'country': 'US'}}},
    {'culture': 'egypt', 'sha': '1094a1b128957d0e1a4f664ef09798490310e7a7f829e6560ddc9733783f1abc',
     'person': {'id': 22334993752,
         'age': 384,
         'name': '潘赫西·陶户之家',
         'year': -1831,
         'region': '北非',
         'profile': 'egypt',
         'role': '车夫',
         'female': False,
         'historical': None}},
    {'culture': 'classical', 'sha': 'c843fcdcbcdbec772b79e82a694676d55fba57b3f9a62c3a196b6307f27c2faf',
     'person': {'id': 37258451187,
         'age': 22,
         'name': '普布利乌斯·赫拉克利德',
         'year': -534,
         'region': '欧洲',
         'profile': 'mediterranean',
         'role': '幼儿',
         'female': False,
         'historical': None}},
    {'culture': 'medieval', 'sha': '6c09a8e24224b2036e7be5f5e9c9965c6ca14551f38a22314053dab275d018f8',
     'person': {'id': 56415250727,
         'age': 300,
         'name': '穆罕默德',
         'year': 595,
         'region': '西亚',
         'profile': 'mediterranean',
         'role': '宗教领袖',
         'female': False,
         'historical': {'categoryIndex': 5, 'occupation': 'RELIGIOUS FIGURE', 'qid': 'Q9458', 'country': 'SA'}}},
    {'culture': 'andes', 'sha': 'fd0ac2dbcac5eba44f25ff61b28b3426ebb64053b0a1713cec42951232419fc2',
     'person': {'id': 47235995027,
         'age': 242,
         'name': '坦博·石阶',
         'year': 48,
         'region': '美洲',
         'profile': 'andes',
         'role': '车夫',
         'female': False,
         'historical': None}},
    {'culture': 'oceania', 'sha': 'ec120043a7a6f0ef683df97135406901b90f882e84658a059ac9b2d3f7042cf9',
     'person': {'id': 71731827462,
         'age': 392,
         'name': '帕娅·椰叶村',
         'year': 1332,
         'region': '大洋洲',
         'profile': 'ocean',
         'role': '石匠',
         'female': True,
         'historical': None}},
    {'culture': 'modernRural', 'sha': '81847a650fbfdee36057927c3c15be1fd9b38ae7e1203b33074dee943675d4fa',
     'person': {'id': 93801984563,
         'age': 1085,
         'name': '乌达亚·拉曼',
         'year': 2066,
         'region': '南亚',
         'profile': 'tamil',
         'role': '农民',
         'female': False,
         'historical': None}},
    {'culture': 'victorian', 'sha': '2663839cbafbd6395df1f4603b5d067c24efae73ba6451ea5bced5c342bb1e5f',
     'person': {'id': 83221372689,
         'age': 756,
         'name': '马泰奥·罗西',
         'year': 1821,
         'region': '欧洲',
         'profile': 'italian',
         'role': '渔民',
         'female': False,
         'historical': None}},
]

_HARNESS = os.path.join(_REPO, 'dev', 'tools', 'ref_harness.mjs')


def _sha_of_scene(person: dict, t: float = 0.0) -> str:
    return hashlib.sha256(bytes(paint(build_scene(person), t))).hexdigest()


@pytest.mark.unit
@pytest.mark.parametrize('sample', SAMPLES, ids=[s['culture'] + ':' + str(s['person']['id']) for s in SAMPLES])
def test_scene_bitmap_sha(sample):
    """位图必须与基准逐字节一致。"""
    assert _sha_of_scene(sample['person']) == sample['sha']


@pytest.mark.unit
@pytest.mark.parametrize('sample', SAMPLES, ids=[s['culture'] for s in SAMPLES])
def test_culture_key(sample):
    """文化键（决定场景与服饰）与基准一致。"""
    assert culture(sample['person']) == sample['culture']


@pytest.mark.unit
def test_paint_shape_and_alpha():
    """输出固定 84×44 RGBA，且所有像素都不透明。"""
    data = paint(build_scene(SAMPLES[0]['person']), 0)
    assert len(data) == PX_W * PX_H * 4 == 14784
    assert all(data[i] == 255 for i in range(3, len(data), 4))


@pytest.mark.unit
def test_paint_is_pure_and_base_untouched():
    """paint 不能改写 scene['base']，也不能受调用顺序影响；build_scene 不改 person。"""
    person = dict(SAMPLES[1]['person'])
    snapshot_before = json.dumps(person, sort_keys=True, ensure_ascii=False)
    scene = build_scene(person)
    base_before = bytes(scene['base'])
    first = bytes(paint(scene, 0))
    second = bytes(paint(scene, 0))
    third = bytes(paint(scene, 2.5))
    assert first == second
    assert len(third) == len(first)
    assert bytes(scene['base']) == base_before
    assert json.dumps(person, sort_keys=True, ensure_ascii=False) == snapshot_before
    assert bytes(paint(scene, 0)) == first


@pytest.mark.unit
def test_scene_structure():
    """build_scene 返回 {'base','anim','phase'}，phase = (id%613)/61。"""
    person = SAMPLES[3]['person']
    scene = build_scene(person)
    assert set(scene) == {'base', 'anim', 'phase'}
    assert isinstance(scene['base'], bytearray) and len(scene['base']) == PX_W * PX_H * 4
    assert scene['anim'] and all(callable(step) for step in scene['anim'])
    assert scene['phase'] == (person['id'] % 613) / 61


@pytest.mark.unit
def test_figure_shape():
    """pxFigure 的返回结构与原版一致（头身镜像拼接、9 行头 / 5 行身之类）。"""
    fig = figure(SAMPLES[0]['person'])
    assert set(fig) >= {'full', 'pal', 'hat', 'item', 'beard', 'hair', 'accent', 'culture',
                        'headRows', 'baby', 'ageY', 'headStyle'}
    assert isinstance(fig['full'], list) and fig['full']
    # 每一行都是半幅镜像拼成的偶数宽度
    assert all(len(row) % 2 == 0 for row in fig['full'])
    assert all(row[:len(row) // 2] == row[len(row) // 2:][::-1] for row in fig['full'])
    assert fig['culture'] == 'stone'
    assert fig['headRows'] in (8, 9)
    assert {'k', 'h', 'H', 's', 'S', 'e', 'p', 'a', 'A', 'c', 'C', 'd', 't', 'o'} <= set(fig['pal'])


@pytest.mark.unit
def test_baby_and_absent_paths():
    """婴儿（ageY<1.5）与"原版故意不画人"（Q9458）两个特殊分支能正常出图。"""
    baby = dict(SAMPLES[0]['person'])
    baby.update(age=6)
    fig = figure(baby)
    assert fig['baby'] is True and fig['headRows'] == 8
    assert fig['hat'] is None and fig['item'] is None
    assert len(paint(build_scene(baby), 0)) == PX_W * PX_H * 4

    absent = {'id': 56415250727, 'age': 300, 'name': '穆罕默德', 'year': 610, 'region': '西亚',
              'profile': 'west', 'role': '商人', 'female': False,
              'historical': {'categoryIndex': 5, 'occupation': 'RELIGIOUS FIGURE',
                             'qid': 'Q9458', 'country': 'SA'}}
    assert len(paint(build_scene(absent), 0)) == PX_W * PX_H * 4


@pytest.mark.unit
def test_animation_frames_are_stable():
    """同一 scene 在多帧上可反复绘制（缓存/时钟用法）。"""
    scene = build_scene(SAMPLES[4]['person'])
    frames = [hashlib.sha256(bytes(paint(scene, t))).hexdigest() for t in (0.0, 0.5, 1.0, 1.5)]
    assert len(frames) == 4
    assert hashlib.sha256(bytes(paint(scene, 0.0))).hexdigest() == frames[0]


@pytest.mark.integration
def test_scene_matches_reference_harness(tmp_path):
    """可选：用完整 `snapshot()` 现场跑 Node 黄金基准复核（没有 node/harness 就跳过）。"""
    if not os.path.exists(_HARNESS):
        pytest.skip('缺少 dev/tools/ref_harness.mjs')
    try:
        subprocess.run(['node', '--version'], capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        pytest.skip('没有 node，跳过原版对照')

    pairs = [[s['person']['id'], s['person']['age']] for s in SAMPLES]
    payload = (json.dumps({'cmd': 'batch', 'args': [pairs]}, ensure_ascii=False) + '\n'
               + '\n'.join(json.dumps({'cmd': 'scene', 'args': pair}, ensure_ascii=False) for pair in pairs) + '\n')
    proc = subprocess.run(['node', _HARNESS, '--serve'], cwd=os.path.dirname(_HARNESS),
                          input=payload, capture_output=True, text=True)
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    assert len(lines) == 1 + len(pairs), proc.stderr[-2000:]
    persons = json.loads(lines[0])
    refs = [json.loads(ln) for ln in lines[1:]]
    for person, ref in zip(persons, refs):
        assert hashlib.sha256(bytes(paint(build_scene(person), 0))).hexdigest() == ref['sha']
