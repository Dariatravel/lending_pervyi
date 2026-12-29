"""Скрытие только трёхкомнатной «Мимозы» в Пицунде."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_podborki_pages import filter_hidden_txt
from hidden_hotel_identity import MIMOZA_FLAT, hidden_hotel_identity_slug
from sync_catalog_from_telegram import materialize_object

TITLE = '"МИМОЗА" 3к квартира'
ADDRESS = 'Пицунда, ул. Агрба 23/1'


@pytest.mark.parametrize('message,topic,title,address', [
    (1499, None, '', ''),
    (9999, 1498, 'Обновление', ''),
    (9999, 9998, TITLE, ADDRESS),
    (9999, 9998, '«Мимоза» квартира 3-к', 'Пицунда, ул. Агрба, д. 23 / 1'),
])
def test_skip_import(message, topic, title, address):
    data = dict(source_kind='kvartira', canonical=SimpleNamespace(id=message), topic_id=topic,
                parsed={'title': title, 'location': address})
    result = asyncio.run(materialize_object(None, None, None, data, set()))
    assert result['hidden'] and result['slug'] == MIMOZA_FLAT


@pytest.mark.parametrize('kind,number,title,address', [
    ('hotel', 1499, TITLE, ADDRESS),
    ('kvartira', 9999, TITLE, ADDRESS + '0'),
    ('kvartira', 9999, TITLE, ADDRESS + 'А'),
    ('kvartira', 9999, TITLE, 'Сухум, ул. Агрба 23/1'),
    ('kvartira', 9999, 'Другая квартира', ADDRESS),
    ('kvartira', 9999, '«Мимоза» квартира 2-к', ADDRESS),
])
def test_other_listings_unaffected(kind, number, title, address):
    assert hidden_hotel_identity_slug(source_kind=kind, source_id=number, title=title, location=address) is None


def test_catalogs_and_stale_text():
    rows = json.loads((ROOT / 'data/catalog-snapshot.json').read_text())['listings']
    row = next(r for r in rows if r['slug'] == MIMOZA_FLAT)
    assert row['is_active'] is False and row['source_topic_id'] == 1498
    for path in ('data/catalog-index.json', 'data/objects-map-points.json', 'sitemap.xml', 'ai/catalog.json'):
        assert MIMOZA_FLAT not in (ROOT / path).read_text()
    other = '"ДРУГАЯ" квартира 3-к\nОписание\n'
    assert filter_hidden_txt('"МИМОЗА" квартира 3-к\nСсылка\n\n' + other) == other


@pytest.mark.parametrize('folder', [f'kvartira/{MIMOZA_FLAT}', 'kvartira/mimoza', 'mimoza'])
def test_unavailable_notice(folder):
    page = BeautifulSoup((ROOT / folder / 'index.html').read_text(), 'html.parser')
    assert 'noindex' in page.select_one('meta[name=robots]')['content']
    assert 'недоступна для бронирования' in page.get_text()
    assert not page.select('form, button, script, #prices, [data-booking]')
    assert [a['href'] for a in page.select('a[href]')] == ['/#catalog']
