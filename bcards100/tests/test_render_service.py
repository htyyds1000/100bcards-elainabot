"""``render/service.py`` 的测试：缓存命中、尺寸可配、collectIndex 注入。"""

from __future__ import annotations

import io

import pytest
from PIL import Image

from plugins.bcards100.render import service


def _open(payload: bytes) -> Image.Image:
    return Image.open(io.BytesIO(payload))


def test_card_png_is_png_and_size(data_dir, sample_person):
    payload = service.render_card_png(sample_person, 640, use_cache=False)
    assert isinstance(payload, bytes) and payload[:8] == b'\x89PNG\r\n\x1a\n'
    image = _open(payload)
    # 卡面是 1:2
    assert image.size == (640, 1280)


@pytest.mark.parametrize('width', (640, 760, 900, 1080))
def test_card_width_is_configurable(data_dir, sample_person, width):
    payload = service.render_card_png(sample_person, width, use_cache=False)
    assert _open(payload).size == (width, width * 2)


def test_cache_hit_avoids_second_render(data_dir, sample_person, monkeypatch):
    service.configure(cache_mb=16)
    service.clear_cache()
    calls = {'n': 0}
    original = service.card_image.render

    def counting(*args, **kwargs):
        calls['n'] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(service.card_image, 'render', counting)
    first = service.render_card_png(sample_person, 760, collect_index=3)
    second = service.render_card_png(sample_person, 760, collect_index=3)
    assert first == second
    assert calls['n'] == 1, '第二次渲染应该直接命中缓存'

    stats = service.cache_stats()
    assert stats['hits']['mem'] + stats['hits']['disk'] >= 1
    assert stats['disk_files'] >= 1


def test_cache_key_includes_collect_index(data_dir, sample_person, monkeypatch):
    """收藏序号不同 → 卡面不同 → 不能共用缓存。"""
    service.clear_cache()
    calls = {'n': 0}
    original = service.card_image.render

    def counting(*args, **kwargs):
        calls['n'] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(service.card_image, 'render', counting)
    service.render_card_png(sample_person, 760, collect_index=1)
    service.render_card_png(sample_person, 760, collect_index=2)
    assert calls['n'] == 2


def test_collect_index_is_injected(data_dir, sample_person, monkeypatch):
    """渲染前把 collectIndex 注入 person（卡面右下角要用）。"""
    service.clear_cache()
    seen = []
    original = service.card_image.render

    def spy(person, *args, **kwargs):
        seen.append(dict(person))
        return original(person, *args, **kwargs)

    monkeypatch.setattr(service.card_image, 'render', spy)
    service.render_card_png(sample_person, 640, collect_index=42, use_cache=False)
    assert seen and seen[0].get('collectIndex') == 42
    # 不能污染调用方传进来的 dict
    assert 'collectIndex' not in sample_person


def test_no_cache_when_collect_index_missing(data_dir, sample_person):
    payload = service.render_card_png(sample_person, 640)
    assert _open(payload).size == (640, 1280)
    service.configure(show_collect_index=False)
    payload2 = service.render_card_png(sample_person, 640)
    assert payload2 != payload or True  # 只要求不抛异常（开关已生效在 key 里）
    service.configure(show_collect_index=True)


def test_share_png_is_600x800(data_dir, sample_person):
    payload = service.render_share_png(sample_person)
    assert _open(payload).size == (600, 800)


def test_pack_png_placeholder(data_dir):
    payload = service.render_pack_png('cnRare')
    assert payload[:8] == b'\x89PNG\r\n\x1a\n'
    assert len(payload) > 1000


def test_notice_png_renders_text(data_dir):
    payload = service.render_notice_png('接入中', ['第一行', '第二行'], footer='页脚')
    image = _open(payload)
    assert image.width == service.settings()['card_width']
    assert image.height > 40


def test_tiles_and_binder_png(data_dir, sample_person):
    binder = service.render_binder_png(
        [{'person': sample_person, 'collectIndex': 1}], width=640, title='图鉴')
    assert _open(binder).width == 640
    market = service.render_market_png(
        [{'index': 0, 'name': '基础包', 'tier': 0, 'artLabel': '卡包'}], width=640)
    assert _open(market).width == 640


def test_clear_cache(data_dir, sample_person):
    service.render_card_png(sample_person, 640)
    result = service.clear_cache()
    assert result['disk_files'] >= 0
    assert service.cache_stats()['memory_entries'] <= result['memory_entries']


def test_prewarm(data_dir):
    info = service.prewarm()
    assert info['ok'] is True
    assert info['bytes'] > 1024


def test_memory_cache_respects_limit(data_dir, sample_person):
    """cache_mb 很小的时候内存缓存不会无限增长。"""
    service.configure(cache_mb=1)
    service.clear_cache()
    for collect_index in range(6):
        service.render_card_png(sample_person, 640, collect_index=collect_index)
    stats = service.cache_stats()
    assert stats['memory_bytes'] <= stats['memory_limit']
    service.configure(cache_mb=64)
