"""Снятый дом в Сухуме не возвращается из отельного или квартирного канала."""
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
from hidden_hotel_identity import TIHAYA_FLAT, TIHAYA_HOTEL, hidden_hotel_identity_slug
from sync_catalog_from_telegram import materialize_object

TITLE = '"ТИХАЯ ОБИТЕЛЬ" дом под ключ'
ADDRESS = 'Сухум, ул. Пхазария, 7'


@pytest.mark.parametrize('kind,number,topic,title,address,expected', [
    ('hotel', 4230, None, 'Изменили название', '', TIHAYA_HOTEL),
    ('kvartira', 1477, None, '', '', TIHAYA_FLAT),
    ('kvartira', 9999, 1476, 'Новый пост', '', TIHAYA_FLAT),
    ('hotel', 9999, None, TITLE, ADDRESS, TIHAYA_HOTEL),
    ('kvartira', 9999, 9998, '«Тихая обитель»', 'Сухум, Пхазария, д. №7', TIHAYA_FLAT),
])
def test_hidden_before_import(kind, number, topic, title, address, expected):
    data = dict(source_kind=kind, canonical=SimpleNamespace(id=number), topic_id=topic,
                parsed={'title': title, 'location': address})
    result = asyncio.run(materialize_object(None, None, None, data, set()))
    assert result['hidden'] and result['slug'] == expected


@pytest.mark.parametrize('kind,number,title,address', [
    ('hotel', 1477, 'Другой дом', ADDRESS),
    ('kvartira', 4230, 'Другой дом', ADDRESS),
    ('hotel', 9999, 'Тихая бухта', ADDRESS),
    ('hotel', 9999, TITLE, 'Гагра, Пхазария 7'),
    ('hotel', 9999, TITLE, ADDRESS + 'А'),
    ('hotel', 9999, TITLE, ADDRESS + '/1'),
    ('hotel', 9999, TITLE, ADDRESS + '0'),
])
def test_other_objects_stay_visible(kind, number, title, address):
    assert hidden_hotel_identity_slug(source_kind=kind, source_id=number, title=title, location=address) is None


def test_reversible_and_absent_from_catalogs():
    assert hidden_hotel_identity_slug(source_kind='hotel', source_id=4230, title=TITLE,
                                      location=ADDRESS, hidden_slugs=set()) is None
    other = '"ДРУГОЙ ДОМ"\nОписание\n'
    assert filter_hidden_txt(TITLE + '\nОписание\n\n' + other) == other
    rows = json.loads((ROOT / 'data/catalog-snapshot.json').read_text())['listings']
    assert {r['slug']: r['is_active'] for r in rows if r['slug'] in (TIHAYA_HOTEL, TIHAYA_FLAT)} == {
        TIHAYA_HOTEL: False, TIHAYA_FLAT: False}
    for path in ('data/catalog-index.json', 'data/min-prices-today.json', 'data/objects-map-points.json',
                 'sitemap.xml', 'ai/catalog.json'):
        assert 'tihaya-obitel' not in (ROOT / path).read_text(), path


@pytest.mark.parametrize('folder', [f'hotels/{TIHAYA_HOTEL}', f'kvartira/{TIHAYA_FLAT}',
                                     'hotels/tihaya', 'kvartira/tihaya-obitel', 'tihaya-obitel'])
def test_old_link_has_no_offer(folder):
    page = BeautifulSoup((ROOT / folder / 'index.html').read_text(), 'html.parser')
    assert 'noindex' in page.select_one('meta[name=robots]')['content']
    assert 'недоступен для бронирования' in page.get_text()
    assert not page.select('form, button, script, #prices, [data-booking]')
    assert [a['href'] for a in page.select('a[href]')] == ['/#catalog']
