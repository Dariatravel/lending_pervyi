"""Скрытие только трёхкомнатной «Акиртавы» в Сухуме."""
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
from hidden_hotel_identity import AKIRTAVA_FLAT, hidden_hotel_identity_slug
from sync_catalog_from_telegram import materialize_object

TITLE = '"АКИРТАВА" 3к квартира'
ADDRESS = 'Сухум, Акиртава 38'


@pytest.mark.parametrize('message,topic,title,address', [
    (9900, 9888, TITLE, 'Сухуми, улица Акиртава, 38'),
    (923, None, '', ''),
    (9999, 484, 'Обновление', ''),
    (9999, 9998, TITLE, ADDRESS),
    (9999, 9998, '«Акиртава» квартира 3-к', 'Сухум, ул. Акиртава, д. 38'),
])
def test_skip_import(message, topic, title, address):
    data = dict(source_kind='kvartira', canonical=SimpleNamespace(id=message), topic_id=topic,
                parsed={'title': title, 'location': address})
    result = asyncio.run(materialize_object(None, None, None, data, set()))
    assert result['hidden'] and result['slug'] == AKIRTAVA_FLAT


@pytest.mark.parametrize('kind,number,title,address', [
    ('kvartira', 1623, '«Акира» 2к квартира', 'Сухум, Акиртава, 7'),
    ('kvartira', 931, 'Другая квартира', ADDRESS),
    ('hotel', 923, TITLE, ADDRESS),
    ('kvartira', 9999, TITLE, ADDRESS + '0'),
    ('kvartira', 9999, TITLE, ADDRESS + 'А'),
    ('kvartira', 9999, TITLE, 'Гагра, ул. Акиртава 38'),
    ('kvartira', 9999, 'Другая квартира', ADDRESS),
    ('kvartira', 9999, '«Акиртава» квартира 2-к', ADDRESS),
])
def test_other_listings_unaffected(kind, number, title, address):
    assert hidden_hotel_identity_slug(source_kind=kind, source_id=number, title=title, location=address) is None


def test_catalogs_and_stale_text():
    rows = json.loads((ROOT / 'data/catalog-snapshot.json').read_text())['listings']
    row = next(r for r in rows if r['slug'] == AKIRTAVA_FLAT)
    assert row['is_active'] is False and row['source_topic_id'] == 484
    for path in ('data/catalog-index.json', 'data/objects-map-points.json', 'sitemap.xml', 'ai/catalog.json'):
        assert AKIRTAVA_FLAT not in (ROOT / path).read_text()
    other = '"ДРУГАЯ" квартира 3-к\nОписание\n'
    assert filter_hidden_txt(TITLE + '\nСсылка\n\n' + other) == other
    assert filter_hidden_txt('"АКИРТАВА" квартира 3-к\nСсылка\n\n' + other) == other


@pytest.mark.parametrize('folder', [f'kvartira/{AKIRTAVA_FLAT}', 'kvartira/akirtava', 'akirtava', 'tproduct/814133602432-akirtava-kvartira-3-k'])
def test_unavailable_notice(folder):
    page = BeautifulSoup((ROOT / folder / 'index.html').read_text(), 'html.parser')
    assert 'noindex' in page.select_one('meta[name=robots]')['content']
    assert 'недоступна для бронирования' in page.get_text()
    assert not page.select('form, button, script, #prices, [data-booking]')
    assert [a['href'] for a in page.select('a[href]')] == ['/#catalog']


def test_control_and_public_exports():
    control = 'akira-2k-kvartira-1623'
    for p in ('ai/catalog.json', 'data/catalog-index.json', 'sitemap.xml', 'kvartira_cards.json'):
        text = (ROOT / p).read_text()
        assert control in text and AKIRTAVA_FLAT not in text
    for pattern in ('podbori_txt/*.txt', 'podborki/**/index.html'):
        for p in ROOT.glob(pattern):
            text = p.read_text()
            assert AKIRTAVA_FLAT not in text and '3RzbqA' not in text
    assert hidden_hotel_identity_slug(source_kind='kvartira', source_id=923,
        topic_id=484, title=TITLE, location=ADDRESS, hidden_slugs=set()) is None
