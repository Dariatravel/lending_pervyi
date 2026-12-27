"""Старый TXT2956 не возвращает продажу и не подменяет дом Мира1345."""
import sys
from pathlib import Path
from unittest.mock import patch
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import build_podborki_pages as txt

TARGET = 'mira-domiki-i-nomera-u-ozera-2956'
HEAD = '"МИРА" домики и номера у озера'
BLOCK = HEAD + '\n🏖️🌲 23 мин до пляжа (сосновый галечный)\nclck.ru/3RRF3J\n👥 размещение до 4 человек\n\n'
CONTROLS = ['"МИРА" дом под ключ', '"МИРАСЛАВА" мини-отель', '"ДАМИРА" отель в центре города', '"МИРАНО" гостевой дом']

@pytest.mark.parametrize('ending', ['\n', '\r\n'])
def test_only_hidden_block_removed_preserving_other_bytes(ending):
    before = 'ПИЦУНДА\n\n' + '\n\n'.join(CONTROLS) + '\n\n'
    after = '"САМШИТ" домики\nДругой текст\n'
    raw = (before + BLOCK + after).replace('\n', ending)
    expected = (before + after).replace('\n', ending)
    assert txt.filter_hidden_txt(raw) == expected
    assert txt.filter_hidden_txt(expected) == expected

@pytest.mark.parametrize('tail', ['', 'СУХУМ\n', '"МИРА" дом под ключ\nОписание\n'])
def test_old_block_without_blank_separator(tail):
    assert txt.filter_hidden_txt(BLOCK.rstrip('\n') + '\n' + tail) == tail


def test_reopen_is_explicit_and_reversible():
    with patch.object(txt, 'load_hidden_slugs', return_value=set()):
        assert txt.filter_hidden_txt(BLOCK) == BLOCK
        assert not txt.hidden_txt_headline(HEAD)


def test_stale_headline_cannot_resolve_to_sukhum():
    control = dict(slug='mira-dom-suhum-1345', kind='kvartira', h3='"МИРА" дом под ключ')
    resolver = {'МИРА': [control]}
    assert txt.pick_catalog_row(HEAD, resolver) is None
    assert txt.pick_catalog_row(CONTROLS[0], resolver) is control
    assert txt.parse_podbori_txt('ПИЦУНДА\n\n' + BLOCK) == []


def test_hidden_slug_cannot_be_selected_from_stale_resolver():
    row = dict(slug=TARGET, kind='hotels', h3='"СТАРОЕ ИМЯ"')
    assert txt.pick_catalog_row('"СТАРОЕ ИМЯ"', {'СТАРОЕ ИМЯ': [row]}) is None


def test_render_stale_regions_never_links_hidden_or_wrong_control():
    row = dict(slug='mira-dom-suhum-1345', kind='kvartira', h3='"МИРА" дом под ключ', href='/kvartira/mira-dom-suhum-1345/')
    html = txt.render_collection_page('example', [('ПИЦУНДА', [(HEAD, ['Старое предложение'])])], {}, {'МИРА': [row]}, 'test')
    assert TARGET not in html and row['href'] not in html and 'Старое предложение' not in html


def test_import_stale_file_filters_only_target(tmp_path):
    source = tmp_path / 'source' / 'веранда'
    source.mkdir(parents=True)
    public = tmp_path / 'public'
    raw = ('ПИЦУНДА\r\n\r\n' + BLOCK.replace('\n', '\r\n') + CONTROLS[0] + '\r\nОписание\r\n')
    (source / 'подборка_сайт.txt').write_bytes(raw.encode())
    with patch.object(txt, 'REPO', tmp_path), patch.object(txt, 'PODBORI_TXT', public):
        txt.import_podbori(tmp_path / 'source')
    assert (public / 'veranda.txt').read_bytes() == raw.replace(BLOCK.replace('\n', '\r\n'), '').encode()


def test_export_stale_html_does_not_restore_txt(tmp_path):
    page = tmp_path / 'podborki' / 'example'
    page.mkdir(parents=True)
    def card(slug, title):
        return f'<a class="catalog-card podborki-catalog-card" href="/hotels/{slug}/"><h3>{title}</h3><p>Текст</p></a>'
    (page / 'index.html').write_text('<title>Подборка</title><section class="site-concept__section-block podborki-body">' + card(TARGET, HEAD) + card('damira-otel-v-tsentre-goroda-2830', CONTROLS[2]) + '</section>')
    public = tmp_path / 'podbori_txt'
    with patch.object(txt, 'REPO', tmp_path), patch.object(txt, 'PODBORKI_DIR', page.parent), patch.object(txt, 'PODBORI_TXT', public), patch.object(txt, 'META_JSON', public / '_collection_meta.json'):
        txt.export_html_to_txt()
    result = (public / 'example.txt').read_text()
    assert HEAD not in result and CONTROLS[2] in result


def test_all_committed_txt_sources_are_clean_and_controls_remain():
    paths = list((ROOT / 'podbori_txt').glob('*.txt'))
    assert paths
    for path in paths:
        raw = path.read_text()
        assert txt.filter_hidden_txt(raw) == raw, path
        assert TARGET not in raw, path
    assert CONTROLS[0] in (ROOT / 'podbori_txt/suhum-vse-varianty.txt').read_text()
    assert CONTROLS[1] in (ROOT / 'podbori_txt/ldzaa-vse-varianty.txt').read_text()
    assert CONTROLS[2] in (ROOT / 'podbori_txt/pitsunda-vse-varianty.txt').read_text()


def test_filter_based_generator_still_uses_active_catalog_not_stale_txt():
    import build_podborki_from_filters as filters
    cards = filters.load_cards()
    hrefs = {card.href for card in cards}
    assert '/hotels/' + TARGET + '/' not in hrefs
    for href in ['/kvartira/mira-dom-suhum-1345/', '/hotels/miraslava-mini-otel-3143/', '/hotels/damira-otel-v-tsentre-goroda-2830/', '/hotels/mirano-gostevoy-dom-4550/']:
        assert href in hrefs


def test_complete_txt_build_on_restored_old_source(tmp_path):
    import json
    page_dir = tmp_path / 'podborki' / 'example'
    page_dir.mkdir(parents=True)
    source_dir = tmp_path / 'podbori_txt'
    source_dir.mkdir()
    (source_dir / 'example.txt').write_text('ПИЦУНДА\n\n' + BLOCK + CONTROLS[0] + '\nОписание дома Сухум\n')
    meta = source_dir / '_collection_meta.json'
    meta.write_text(json.dumps({'example': {'h1': 'Контроль'}}))
    row = dict(slug='mira-dom-suhum-1345', kind='kvartira', h3=CONTROLS[0], href='/kvartira/mira-dom-suhum-1345/')
    with patch.object(txt, 'REPO', tmp_path), patch.object(txt, 'PODBORKI_DIR', page_dir.parent), patch.object(txt, 'PODBORI_TXT', source_dir), patch.object(txt, 'META_JSON', meta), patch.object(txt, 'asset_version', return_value='fixture'), patch.object(txt, 'load_catalog_resolver', return_value={'МИРА': [row]}), patch.object(txt, 'local_card_image', return_value='fixture.webp'):
        txt.build_pages()
    result = (page_dir / 'index.html').read_text()
    assert TARGET not in result and '23 мин' not in result
    assert result.count('href="/kvartira/mira-dom-suhum-1345/"') == 1
    assert 'Описание дома Сухум' in result
