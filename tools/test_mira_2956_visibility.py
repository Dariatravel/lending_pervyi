"""№2956: обратимое скрытие и ранний отказ импорту без обращения к Telegram."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from hidden_hotel_identity import hidden_hotel_identity_slug as guard
import sync_catalog_from_telegram as sync
SLUG='mira-domiki-i-nomera-u-ozera-2956'
HIDDEN={SLUG}

def match(number,title='',location='',hidden=HIDDEN,kind='hotel'):
    return guard(source_kind=kind,source_id=number,title=title,location=location,hidden_slugs=hidden)

@pytest.mark.parametrize('title',['',None,'Другой заголовок','Мираслава'])
def test_original_id_before_title_lookup(title):
    assert match(2956,title)==SLUG

@pytest.mark.parametrize('title,address',[
    ('«МИРА» новые домики','Пицунда, Агрба16А'),
    ('МИРА Пицунда','Пицунда, ул. Агрба, д. 16 А'),
    ('MIRA','Pitsunda, Agrba, house 16a'),
])
def test_new_post_same_identity(title,address):
    assert match(99999,title,address)==SLUG

@pytest.mark.parametrize('number,title,address',[
    (1345,'Мира','Сухум'),(1336,'Мира','Сухум'),(3143,'Мираслава','Лдзаа'),
    (2830,'Дамира','Пицунда'),(4550,'Мирано','Лдзаа'),
    (99999,'Дамира','Пицунда, Агрба16А'),(99999,'Мираслава','Пицунда, Агрба16А'),
    (99999,'Мирано','Пицунда, Агрба16А'),(99999,'Другой объект','Пицунда, Агрба16А'),
    (99999,'Мира','Сухум, Агрба16А'),(99999,'Мира Сухум','Пицунда, Агрба16А'),
    (99999,'Мира','Пицунда, Агрба116А'),(99999,'Мира','Пицунда, Агрба16А/1'),
    (99999,'Мира','Пицунда, Агрба16А-Б'),(99999,'Мира','Пицунда, Агрба16А, корпус1'),
    (99999,'Мира','Пицунда, Агрба16А.1'),(99999,'Мира','Пицунда, Агрба16'),
    (99999,'Мира','Пицунда'),(99999,'Мира',''),
])
def test_controls_and_ambiguities(number,title,address):
    assert match(number,title,address) is None

@pytest.mark.parametrize('number',[2956,99999])
def test_manual_reopen_and_channel(number):
    assert match(number,'Мира','Пицунда, Агрба16А',hidden=set()) is None
    assert match(number,'Мира','Пицунда, Агрба16А',kind='kvartira') is None

@pytest.mark.parametrize('number,title,address',[(2956,'Новое название',''),(99999,'МИРА','Пицунда, Агрба16А')])
def test_materialize_has_no_side_effects(number,title,address):
    data=dict(source_kind='hotel',canonical=SimpleNamespace(id=number),parsed={'title':title,'location':address},media_messages=[])
    bomb=Mock(side_effect=AssertionError('Побочные действия скрытого объекта запрещены'))
    with patch.object(sync,'load_hidden_slugs',return_value=HIDDEN),patch.multiple(sync,build_slug=bomb,find_active_duplicate_by_title=bomb,is_crm_managed=bomb,retire_replaced_listing=bomb,snapshot_deactivate_listing=bomb,snapshot_upsert_listing=bomb):
        assert asyncio.run(sync.materialize_object(bomb,bomb,None,data,set()))['hidden'] is True
    bomb.assert_not_called()

def test_snapshot_and_protected_objects():
    rows={r['slug']:r for r in json.loads((ROOT/'data/catalog-snapshot.json').read_text())['listings']}
    row=rows[SLUG]
    assert row['source_kind']=='hotel' and row['source_message_id']==2956 and row['is_active'] is False
    assert row['details']['prices'] and row['media']
    hidden=json.loads((ROOT/'tools/hidden_listings.json').read_text())
    assert SLUG in hidden
    for slug in ['mira-dom-suhum-1345','miraslava-mini-otel-3143','damira-otel-v-tsentre-goroda-2830','mirano-gostevoy-dom-4550']:
        assert rows[slug]['is_active'] is True and slug not in hidden

@pytest.mark.parametrize('name',[f'hotels/{SLUG}/index.html','hotels/mira/index.html','mira-domiki/index.html'])
def test_direct_and_alias_notice(name):
    text=(ROOT/name).read_text();soup=BeautifulSoup(text,'html.parser')
    assert len(text)>500 and '</html>' in text
    assert 'временно недоступен' in soup.get_text().lower()
    assert 'noindex' in soup.find('meta',attrs={'name':'robots'})['content']
    assert not soup.select('form,button,script,[data-booking],section#prices')
    assert len(soup.find_all('a'))==1 and soup.find('a')['href']=='/#catalog'
    assert 'Забронировать' not in text

def test_public_catalogs_have_no_hidden_sale():
    for p in ['index.html','data/catalog-index.json','ai/catalog.json','ai/llms.txt','llms.txt','data/objects-map-points.json','data/min-prices-today.json','data/telegram-collections.json','sitemap.xml']:
        assert SLUG not in (ROOT/p).read_text(),p
    for p in (ROOT/'podborki').glob('*/index.html'):
        assert SLUG not in p.read_text(),str(p)
    # /mira/ — отдельный дом в Сухуме, его алиас не изменяем.
    assert 'mira-dom-suhum-1345' in (ROOT/'mira/index.html').read_text()
