"""Скрытие только трёхкомнатной «Акиртавы» в Сухуме."""
import asyncio
import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch
from pathlib import Path
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from build_podborki_pages import filter_hidden_txt
from hidden_hotel_identity import AKIRTAVA_FLAT, hidden_hotel_identity_slug
import sync_catalog_from_telegram as sync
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


@pytest.mark.parametrize('kind,number,topic', [
    ('hotel', 923, None),
    ('kvartira', 1227, 1226),
    ('kvartira', 1623, 1622),
])
def test_unrelated_sources(kind, number, topic):
    assert hidden_hotel_identity_slug(
        source_kind=kind, source_id=number, topic_id=topic,
        title='Акира 2к', location='Сухум, Акиртава, 7',
    ) is None


def test_old_hotel_source_is_reversible_and_skipped_before_render():
    data = dict(source_kind='hotel', canonical=SimpleNamespace(id=1227),
                parsed={'title': 'Сменили заголовок'})
    result = asyncio.run(materialize_object(None, None, None, data, set()))
    assert result['hidden'] and result['slug'] == AKIRTAVA_FLAT
    assert hidden_hotel_identity_slug(
        source_kind='hotel', source_id=1227, title=TITLE,
        location=ADDRESS, hidden_slugs=set(),
    ) is None


@pytest.mark.parametrize('targeted', [False, True])
def test_secondary_import_skips_before_matching(tmp_path, targeted, capsys):
    # Полный режим получает сообщение уже после отбора по дате.
    # Точечный режим запрашивает исходную публикацию 2025 года.
    post = SimpleNamespace(
        id=1227, message='Квартира 3К «АКИРТАВА»\n📍 Сухум, Акиртава 38\n👥 до 6 человек\n🏖 8 минут',
        date=datetime(2025, 5, 14, tzinfo=timezone.utc), grouped_id=None, media=None,
    )
    client = SimpleNamespace(get_entity=AsyncMock(return_value='abhazbooking'),
                             get_messages=AsyncMock(return_value=[post]))

    @asynccontextmanager
    async def connection(*args, **kwargs):
        yield client

    matched = Mock(return_value=False)
    controls = [
        dict(id=1, source_message_id=1227, source_topic_id=1226, slug='other-flat'),
        dict(id=2, source_message_id=1623, source_topic_id=1622, slug='akira-2k-kvartira-1623'),
    ]
    flats = [dict(source_kind='kvartira', canonical=SimpleNamespace(id=row['source_message_id']),
                  topic_id=row['source_topic_id'], parsed={'title': row['slug']}) for row in controls]

    async def render_control(client, supa, existing, data, pool):
        assert data['source_kind'] == 'kvartira'
        number = data['canonical'].id
        assert existing['source_message_id'] == number
        assert hidden_hotel_identity_slug(source_kind='kvartira', source_id=number,
            title=data['parsed']['title'], topic_id=data['topic_id']) is None
        return dict(title=existing['slug'], slug=existing['slug'], source_id=number,
                    page_url='/', telegram_url='', cover_local='', has_video=False, excerpt='')

    rendered = AsyncMock(side_effect=render_control)
    cleanup = Mock()
    with patch.multiple(
        sync, ROOT=tmp_path, OUTPUT_DIR=tmp_path, CARD_DIR=tmp_path / 'cards',
        KV_CARD_DIR=tmp_path / 'kv', CURRENT_PAGES_FILE=tmp_path / 'pages.json',
        POSTS_FILE=tmp_path / 'posts.json', TOPICS_FILE=tmp_path / 'topics.json',
        KV_CARDS_FILE=tmp_path / 'kv.json', SKIP_SUPABASE_SYNC=True,
        TARGET_SYNC_MODE=targeted, TARGET_HOTEL_SOURCE_IDS={1227} if targeted else set(),
        TARGET_KV_TOPIC_IDS={1226, 1622} if targeted else set(), connected_telegram_client=connection,
        collect_hotel_messages=AsyncMock(return_value=[post]),
        build_kvartira_objects=AsyncMock(return_value=(flats, [])),
        listings_by_kind=lambda kind: controls if kind == 'kvartira' else [],
        is_blocked_hotel_title=matched,
        materialize_object=rendered, cleanup_removed_listing=cleanup,
    ):
        asyncio.run(sync.main())
    log = capsys.readouterr().out
    assert '[hidden] Пост 1227' in log and '"failed_kvartira": 0' in log
    matched.assert_not_called()
    assert [call.args[3]['canonical'].id for call in rendered.await_args_list] == [1227, 1623]
    assert all(call.args[3]['source_kind'] == 'kvartira' for call in rendered.await_args_list)
    cleanup.assert_not_called()
    if targeted:
        client.get_messages.assert_awaited_once_with('abhazbooking', ids=[1227])
    else:
        assert json.loads((tmp_path / 'pages.json').read_text()) == []
        cards = json.loads((tmp_path / 'kv.json').read_text())
        assert {card['message_id'] for card in cards} == {1227, 1623}
