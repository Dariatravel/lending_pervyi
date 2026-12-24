"""Проверка временного скрытия №5414 и сохранности №2583 после сборки."""
import json
import sys
from pathlib import Path
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
TARGET='lazurit-suhum-otel-s-basseynom-i-zavtrakami-5414'
CONTROL='lazurit-novyy-otel-s-zavtrakami-2583'

def test_only_sukhum_hidden_and_record_preserved():
    from listing_visibility import load_hidden_slugs
    hidden=load_hidden_slugs()
    assert TARGET in hidden and CONTROL not in hidden
    rows={r['slug']:r for r in json.loads((ROOT/'data/catalog-snapshot.json').read_text())['listings']}
    assert rows[TARGET]['is_active'] is False
    assert rows[CONTROL]['is_active'] is True
    assert rows[TARGET]['source_message_id']==5414
    assert rows[CONTROL]['source_message_id']==2583
    assert rows[TARGET]['details'] and rows[TARGET]['media']

def test_direct_page_has_notice_without_sale():
    text=(ROOT/'hotels'/TARGET/'index.html').read_text()
    assert len(text)>500 and '</html>' in text.lower(), 'Service worker должен принять новую страницу в кеш'
    soup=BeautifulSoup(text,'html.parser')
    assert 'временно недоступен' in soup.get_text().lower()
    assert 'noindex' in soup.find('meta',attrs={'name':'robots'})['content']
    assert soup.find('a',href='/#catalog')
    assert not soup.select('form,button,section#prices,[data-booking]')
    assert len(soup.find_all('a'))==1
    assert 'Забронировать' not in text
    control=(ROOT/'hotels'/CONTROL/'index.html').read_text()
    assert 'Забронировать' in control

def test_generated_catalogs_and_collections_have_no_sale():
    for name in ['index.html','data/catalog-index.json','ai/catalog.json','data/objects-map-points.json','sitemap.xml']:
        assert TARGET not in (ROOT/name).read_text(), name
    for path in (ROOT/'podborki').glob('*/index.html'):
        assert TARGET not in path.read_text(), str(path)
    for name in ['data/catalog-index.json','ai/catalog.json']:
        assert CONTROL in (ROOT/name).read_text(), name
