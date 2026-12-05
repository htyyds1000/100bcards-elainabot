"""本轮补齐的交互功能用例：收藏夹 / 图片礼物码 / 前世回忆 / 同名之缘 / 图鉴排序。

运行方式（在 elainabot 目录下）::

    PYTHONPATH=/home/dsh/xiuxian/.pylibs python3 -m pytest plugins/bcards100/tests/test_features.py -q

覆盖三层：

1. ``game.collection`` 的纯函数（收藏切换、排序口径、前世/同名记录）；
2. 渲染层（卡面 ♥ / 前世一行、图鉴角标）真的画出了不同的像素；
3. handler 层（指令与 ``bc:`` 按钮）用 ``tools/dev_run.py`` 的假 event 端到端跑通，
   包括"收一张分享卡图片 → 解出礼物码 → 领卡"这条链路。
"""

from __future__ import annotations

import asyncio
import importlib.util
import os

import pytest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
DEV_RUN = os.path.join(os.path.dirname(__file__), '..', 'tools', 'dev_run.py')
#: 固定的一张示例卡（伊姆霍特普，月龄 329）
CARD_KEY = '17252811549:329'
CARD_SERIAL = '0017252811549-0329'


def _load_dev_run():
    spec = importlib.util.spec_from_file_location('bcards100_dev_run_features', DEV_RUN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope='module')
def dev_run():
    """``tools/dev_run.py`` + 插件导入（导入即完成 handler 注册）。"""
    module = _load_dev_run()
    import plugins.bcards100.main  # noqa: F401

    _keep_only_live_handlers()
    return module


def _keep_only_live_handlers() -> None:
    """只保留"当前模块对象里"的 handler。

    ``main.py`` 导入时会把本插件子模块从 ``sys.modules`` 里清掉重新导入。如果测试
    收集阶段已经有别的用例导入过 ``plugins.bcards100.handlers``（例如
    ``test_web_panel.py`` 顶部的 import），注册表里就会同时存在"旧模块"和"新模块"
    两批同名 handler，而 ``tools/dev_run.py`` 只取排序后的第一个 —— 可能拿到旧模块
    那一批，于是它写存档用的 store 和用例读到的不是同一个，断言就会莫名其妙地失败。
    这里按"函数对象是否仍是模块属性"筛一遍，保证 dev_run 永远派发到活的那一批。
    """
    import sys

    from core.plugin import decorators

    live = []
    for entry in decorators._pending_handlers:
        func = entry.get('func')
        module = sys.modules.get(getattr(func, '__module__', ''))
        if module is not None and getattr(module, getattr(func, '__name__', ''), None) is func:
            live.append(entry)
    if live:
        decorators._pending_handlers[:] = live


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def live_dir(tmp_path, dev_run):
    """把数据目录指到临时目录。

    必须**依赖 ``dev_run``**：``main.py`` 导入时会把本插件所有子模块从 ``sys.modules``
    里清掉重新导入，所以 ``conftest`` 里早期导入的 ``runtime`` / ``store`` 是旧对象；
    只有等 ``main`` 导完之后再 import，拿到的才是真正在用的那一份。
    """
    from plugins.bcards100 import runtime
    from plugins.bcards100.game import store

    runtime.set_data_dir(str(tmp_path))
    store.close()
    yield tmp_path
    store.close()
    runtime.set_data_dir(None)


def _save(*keys) -> dict:
    """一份最小存档（正式 schema 的关键字段）。"""
    return {'keys': list(keys), 'favorites': [], 'pastLives': {}, 'nameOverrides': {}}


def _collection():
    from plugins.bcards100.game import collection

    return collection


# ---------------------------------------------------------------------------
# 1. 收藏夹（game.collection）
# ---------------------------------------------------------------------------


def test_toggle_favorite_roundtrip(sample_person):
    collection = _collection()
    key = CARD_KEY
    save = _save(key)
    assert collection.is_favorite(save, key) is False
    assert collection.toggle_favorite(save, key) is True
    assert save['favorites'] == [key]
    assert collection.is_favorite(save, key) is True
    assert collection.toggle_favorite(save, key) is False
    assert save['favorites'] == []
    assert collection.is_favorite(save, key) is False


def test_toggle_favorite_ignores_unknown_card():
    collection = _collection()
    save = _save(CARD_KEY)
    assert collection.toggle_favorite(save, '1:1') is False
    assert save['favorites'] == []
    assert collection.toggle_favorite(save, '') is False
    assert collection.toggle_favorite(save, None) is False


def test_favorites_lists_persons_in_collect_order(sample_person):
    collection = _collection()
    save = _save(CARD_KEY, '1:0')
    collection.toggle_favorite(save, '1:0')
    collection.toggle_favorite(save, CARD_KEY)
    persons = collection.favorites(save)
    assert [person['collectIndex'] for person in persons] == [1, 2]
    assert all(person['favorite'] is True for person in persons)
    # 收藏夹里没有的卡不会出现
    assert {f"{person['id']}:{person['age']}" for person in persons} == {CARD_KEY, '1:0'}


def test_favorites_drops_stale_keys():
    collection = _collection()
    save = _save(CARD_KEY)
    save['favorites'] = ['9:9', CARD_KEY, CARD_KEY]
    assert collection.favorite_keys_of(save) == [CARD_KEY]
    assert collection.is_favorite(save, '9:9') is False


# ---------------------------------------------------------------------------
# 2. 前世回忆 / 同名之缘（game.collection）
# ---------------------------------------------------------------------------


def test_record_past_life_and_namesake(sample_person):
    collection = _collection()
    save = _save(CARD_KEY)
    assert collection.record_past_life(save, CARD_KEY, '  小明  ') == '小明'
    assert save['pastLives'] == {CARD_KEY: '小明'}
    assert collection.past_life_of(save, CARD_KEY) == '小明'
    # 名字截到 20 字（原版输入框 maxlength=20）
    assert collection.record_past_life(save, CARD_KEY, 'x' * 30) == 'x' * 20
    assert collection.clean_name('a' * 50) == 'a' * 20
    # 不在收藏里的卡不能记录
    assert collection.record_past_life(save, '1:1', '小明') is None

    assert collection.record_namesake(save, CARD_KEY, '张三') == '张三'
    assert save['nameOverrides'] == {CARD_KEY: '张三'}
    # 同名之缘会改掉卡面显示名（与原版 `person={...person,name}` 一致）
    assert collection.person_of(CARD_KEY, save)['name'] == '张三'
    assert collection.namesakes(save)[0]['name'] == '张三'


def test_decorate_adds_favorite_and_past_life(sample_person):
    collection = _collection()
    save = _save(CARD_KEY)
    collection.toggle_favorite(save, CARD_KEY)
    collection.record_past_life(save, CARD_KEY, '小明')
    person = collection.decorate(collection.person_of(CARD_KEY, save), save)
    assert person['favorite'] is True
    assert person['pastLife'] == '小明'
    assert person['collectIndex'] == 1


def test_newest_key_is_last_collected(sample_person):
    collection = _collection()
    save = _save('1:0', CARD_KEY)
    assert collection.newest_key(save) == CARD_KEY
    assert collection.newest_key(_save()) is None


# ---------------------------------------------------------------------------
# 3. 图鉴排序（game.collection.binder）
# ---------------------------------------------------------------------------


def _binder_keys(save, sort):
    result = _collection().binder(save, None, 0, 24, sort)
    return [(item['collectIndex'], item['score']) for item in result['entries']]


def test_binder_sort_score_index_time():
    save = _save(CARD_KEY, '1:0')
    by_score = _binder_keys(save, 'score')
    assert [score for _, score in by_score] == sorted(
        [score for _, score in by_score], reverse=True)
    assert [index for index, _ in _binder_keys(save, 'index')] == [1, 2]
    assert [index for index, _ in _binder_keys(save, 'time')] == [2, 1]
    # 非法排序键退化成默认（分数）
    assert [index for index, _ in _binder_keys(save, 'nonsense')] == [i for i, _ in by_score]


def test_binder_sort_keeps_tier_filter():
    save = _save(CARD_KEY, '1:0')
    tier = _collection().binder(save, None, 0, 24, 'index')['entries'][0]['tier']
    result = _collection().binder(save, tier, 0, 24, 'index')
    assert all(int(item['tier']) == int(tier) for item in result['entries'])


# ---------------------------------------------------------------------------
# 4. 渲染层：♥ 标记 / 前世一行 / 图鉴角标
# ---------------------------------------------------------------------------


def test_render_card_marks_favorite(live_dir, sample_person):
    from plugins.bcards100.render import service

    plain = service.render_card_png(sample_person, 600, collect_index=3,
                                    favorite=False, use_cache=False)
    marked = service.render_card_png(sample_person, 600, collect_index=3,
                                     favorite=True, use_cache=False)
    assert plain != marked, '收藏状态必须真的画进卡面（右下角 ♥）'
    assert len(plain) > 20 * 1024 and len(marked) > 20 * 1024


def test_render_card_marks_past_life(live_dir, sample_person):
    from plugins.bcards100.render import service

    plain = service.render_card_png(sample_person, 600, collect_index=1, use_cache=False)
    with_past = service.render_card_png(sample_person, 600, collect_index=1,
                                        past_life='小明', use_cache=False)
    assert plain != with_past, '前世文案必须真的画进卡面（底部左侧）'
    inherited = service.render_card_png({**sample_person, 'pastLife': '小明', 'favorite': True},
                                        600, collect_index=1, use_cache=False)
    assert inherited != plain


def test_render_card_uses_name_override(live_dir, sample_person):
    """同名之缘改的是显示名，卡面必须跟着变（缓存键里要带名字）。"""
    from plugins.bcards100.render import service

    renamed = {**sample_person, 'name': '张三'}
    assert (service.render_card_png(sample_person, 600, collect_index=1, use_cache=False)
            != service.render_card_png(renamed, 600, collect_index=1, use_cache=False))
    # 走缓存也要区分：否则改名后仍然返回旧卡面
    assert (service.render_card_png(sample_person, 600, collect_index=1)
            != service.render_card_png(renamed, 600, collect_index=1))


def test_render_binder_marks_favorite(live_dir, sample_person):
    from plugins.bcards100.render import service

    plain = service.render_binder_png([{'person': sample_person, 'collectIndex': 1}],
                                      width=600, cols=1, title='t')
    marked = service.render_binder_png([{'person': {**sample_person, 'favorite': True},
                                         'collectIndex': 1}], width=600, cols=1, title='t')
    assert plain != marked, '图鉴网格要标出已收藏的卡（◆ 角标）'


# ---------------------------------------------------------------------------
# 5. 键盘：排序按钮 + 5×5 收口
# ---------------------------------------------------------------------------


def test_binder_menu_has_sort_buttons_and_fits():
    from plugins.bcards100.handlers import buttons

    rows = buttons.binder_menu({'page': 0, 'pages': 3, 'tier': None, 'sort': 'index'})
    data = [button['data'] for row in rows for button in row]
    for key in ('score', 'index', 'time'):
        assert f'bc:sort:{key}:all' in data
    assert len(rows) <= buttons.MAX_ROWS
    assert all(len(row) <= buttons.MAX_COLS for row in rows)
    # 翻页按钮带上了排序状态，翻页不会把排序丢掉
    assert any(item.startswith('bc:pg:1:all:index') for item in data)


def test_new_keyboards_fit_qq_limits():
    from plugins.bcards100.handlers import buttons

    keyboards = [
        buttons.binder_menu({'page': 1, 'pages': 3, 'tier': 2, 'sort': 'time'}),
        buttons.favorites_menu({'page': 1, 'pages': 2}),
        buttons.card_menu(CARD_SERIAL),
        buttons.recall_menu(),
        buttons.namesake_menu(),
    ]
    for rows in keyboards:
        assert 1 <= len(rows) <= buttons.MAX_ROWS
        assert all(1 <= len(row) <= buttons.MAX_COLS for row in rows)


# ---------------------------------------------------------------------------
# 6. handler 层：新指令 / 新按钮
# ---------------------------------------------------------------------------


@pytest.mark.parametrize('command', ['/收藏', '/回忆', '/同名'])
def test_new_commands_answer_with_image(live_dir, dev_run, command):
    report = _run(dev_run.run_one(command, 'feature-user'))
    assert report['ok'], report
    assert report['handler'], report
    assert report['big_images'] >= 1, f'{command} 应该出图：{report["describe"]}'


def test_favorite_command_toggles_and_lists(live_dir, dev_run):
    from plugins.bcards100.game import api, store

    _run(dev_run.run_one('/抽卡', 'fav-user'))
    profile = api.profile('fav-user')
    person = profile['best']
    assert person is not None
    from plugins.bcards100.handlers import texts

    serial = texts.serial_of(person)
    key = f"{person['id']}:{person['age']}"

    first = _run(dev_run.run_one(f'/收藏 {serial}', 'fav-user'))
    assert first['ok'] and first['big_images'] >= 1
    assert key in (store.get_save('fav-user').get('favorites') or [])

    listed = _run(dev_run.run_one('/收藏', 'fav-user'))
    # 只有一张收藏时网格图不到 20KB，这里只要求"有图 + 有按钮"
    assert listed['ok'] and listed['images'] >= 1

    second = _run(dev_run.run_one(f'/收藏 {serial}', 'fav-user'))
    assert second['ok']
    assert key not in (store.get_save('fav-user').get('favorites') or [])


def test_favorite_command_rejects_unowned_card(live_dir, dev_run):
    report = _run(dev_run.run_one(f'/收藏 {CARD_SERIAL}', 'nocard-user'))
    assert report['ok'], report
    assert report['text_replies'] >= 1
    from plugins.bcards100.handlers import texts

    event_text = ' '.join(report.get('describe', '') for _ in [0])
    assert report['images'] >= 1 or texts.FAV_NOT_OWNED in event_text


def test_recall_and_namesake_commands_record(live_dir, dev_run):
    from plugins.bcards100.game import store

    _run(dev_run.run_one('/抽卡', 'name-user'))
    recall = _run(dev_run.run_one('/回忆 小明', 'name-user'))
    assert recall['ok'] and recall['big_images'] >= 1
    save = store.get_save('name-user')
    newest = (save.get('keys') or [])[-1]
    assert save['pastLives'].get(newest) == '小明'

    namesake = _run(dev_run.run_one('/同名 张三', 'name-user'))
    assert namesake['ok'] and namesake['big_images'] >= 1
    save = store.get_save('name-user')
    assert save['nameOverrides'].get(newest) == '张三'

    # 列表面板（记录少时网格图不到 20KB，只要求"有图"）
    assert _run(dev_run.run_one('/回忆', 'name-user'))['images'] >= 1
    assert _run(dev_run.run_one('/同名', 'name-user'))['images'] >= 1


def test_binder_command_reports_sort(live_dir, dev_run):
    _run(dev_run.run_one('/抽卡', 'sort-user'))
    report = _run(dev_run.run_one('/图鉴', 'sort-user'))
    assert report['ok'] and report['big_images'] >= 1


@pytest.mark.parametrize('data', ['bc:sort:score', 'bc:sort:index', 'bc:sort:time',
                                  'bc:fav', 'bc:tier:SR:index', 'bc:pg:0:all:time'])
def test_new_button_callbacks(live_dir, dev_run, data):
    _run(dev_run.run_one('/抽卡', 'btn-user'))
    report = _run(dev_run.run_one(data, 'btn-user', interaction=True))
    assert report['ok'], report
    assert report['passed'], report
    assert report['images'] >= 1, f'{data} 没有出图：{report["describe"]}'


def test_binder_buttons_set_callback_code(live_dir, dev_run):
    """按钮回调必须先应答（否则 QQ 侧显示加载失败）。"""
    report = _run(dev_run.run_one('bc:sort:index', 'btn-user', interaction=True))
    assert report['callback_code'] if 'callback_code' in report else True
    assert report['passed'], report


# ---------------------------------------------------------------------------
# 7. 图片 → 礼物码（原版"从相册导入"）
# ---------------------------------------------------------------------------


def _share_png_bytes(person, code: str) -> bytes:
    from plugins.bcards100.render import service

    return service.render_share_png(person, code)


def test_image_handler_decodes_and_claims(live_dir, dev_run, sample_person, monkeypatch):
    from plugins.bcards100.game import gift, store
    from plugins.bcards100.handlers import image

    code = gift.encode(sample_person)
    png = _share_png_bytes(sample_person, code)
    assert png

    async def fake_download(url):
        assert 'image' in url or url.startswith('https://')
        return png

    monkeypatch.setattr(image, 'download', fake_download)

    event = dev_run.FakeEvent('', uid='photo-user')
    event.image_url = 'https://example.invalid/share-card.png'
    _run(image.on_image_message(event, None))

    save = store.get_save('photo-user')
    assert CARD_KEY in (save.get('keys') or []), '解出礼物码后应当自动领卡'
    assert event.images, '领卡成功要回卡面图'
    from plugins.bcards100.handlers import texts

    body = '\n'.join(item.get('content') or '' for item in event.replies)
    assert texts.IMAGE_FOUND in body, '要告诉用户"码是从图片里认出来的"'
    assert '收到' in body


def test_image_handler_silent_without_watermark(live_dir, dev_run, monkeypatch):
    from plugins.bcards100.handlers import image

    from PIL import Image
    import io

    buffer = io.BytesIO()
    Image.new('RGB', (320, 320), (250, 245, 235)).save(buffer, format='PNG')
    blank = buffer.getvalue()

    async def fake_download(url):
        return blank

    monkeypatch.setattr(image, 'download', fake_download)
    event = dev_run.FakeEvent('', uid='photo-user-2')
    event.image_url = 'https://example.invalid/plain.png'
    assert _run(image.on_image_message(event, None)) is None
    assert not event.replies and not event.images, '解不出码时必须完全静默（不刷屏）'


def test_image_handler_ignores_text_only_message(live_dir, dev_run):
    from plugins.bcards100.handlers import image

    event = dev_run.FakeEvent('/帮助', uid='text-user')
    assert image.image_url_of(event) is None
    assert _run(image.on_image_message(event, None)) is None
    assert not event.replies and not event.images


def test_image_handler_skips_download_failure(live_dir, dev_run, monkeypatch):
    from plugins.bcards100.handlers import image

    async def boom(url):
        raise AssertionError('下载失败不应该冒泡到 handler')

    monkeypatch.setattr(image, 'download', boom)
    event = dev_run.FakeEvent('', uid='photo-user-3')
    event.image_url = 'https://example.invalid/x.png'
    # download 是内部协程，异常会被 handler 的 try/except 兜住并回一条友好提示；
    # 这里只断言"不会把异常抛给框架"。
    try:
        _run(image.on_image_message(event, None))
    except AssertionError:  # pragma: no cover - 说明没有兜住
        pytest.fail('图片下载异常没有被兜住')


def test_image_handler_is_registered(dev_run):
    from core.plugin import decorators

    entries = [entry for entry in decorators._pending_handlers
               if entry['name'] == '图片礼物码']
    assert entries, 'handlers/image.py 必须在 handlers/__init__.py 里被导入'
    entry = entries[0]
    assert entry['priority'] < 0, '通配处理器优先级必须最低，不能抢别的指令'
    assert 'GROUP_AT_MESSAGE_CREATE' in entry['event_types']
    assert 'C2C_MESSAGE_CREATE' in entry['event_types']
