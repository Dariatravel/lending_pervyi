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

from contextlib import asynccontextmanager
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock
import unittest
import catalog_snapshot as snapshot

class MiraFullImportTests(unittest.TestCase):
    def test_full_main_skips_hidden_before_matching_and_preserves_cleanup_controls(self):
        for number,title,location in [(2956,'Совсем другое имя',''),(99999,'МИРА','Пицунда, Агрба16А')]:
            with self.subTest(number=number,title=title),TemporaryDirectory(prefix='lazurit-full-main-') as folder:
                root=Path(folder);store=root/'data/catalog-snapshot.json';store.parent.mkdir()
                hidden=dict(id=1,slug=SLUG,source_kind='hotel',source_channel='abhazbooking',source_message_id=2956,is_active=False,details={'prices':[{'amount':'1234','period':'fixture-only'}]},media=[{'public_url':'fixture.webp'}])
                controls=[dict(id=2,slug='lazurit-novyy-otel-s-zavtrakami-2583',source_kind='hotel',source_channel='abhazbooking',source_message_id=2583,is_active=True,title='Лазурит'),
                          dict(id=3,slug='terra-rivera-eko-kompleks-5166',source_kind='hotel',source_channel='abhazbooking',source_message_id=5166,is_active=True,title='Терра Ривьера')]
                store.write_text(json.dumps({'listings':[hidden]+controls}))
                protected=[store]
                for row in [hidden]+controls:
                    page=root/'hotels'/row['slug']/'index.html';page.parent.mkdir(parents=True)
                    page.write_text('fixture-notice' if row is hidden else '<p>fixture-price1234</p><img src="fixture.webp">')
                    protected.append(page)
                photo=root/'fixture.webp';photo.write_bytes(b'fixture-photo');protected.append(photo)
                before={str(p.relative_to(root)):(p.read_bytes(),p.stat().st_mtime_ns) for p in protected}
                def obj(identifier,name,address=''):
                    return dict(source_kind='hotel',canonical=SimpleNamespace(id=identifier,message=name),parsed={'title':name,'location':address},media_messages=[],published_at='2026-01-01')
                incoming=[obj(number,title,location)]+[obj(r['source_message_id'],r['title']) for r in controls]
                if number!=2956:self.assertNotIn(2956,[o['canonical'].id for o in incoming])
                @asynccontextmanager
                async def fake_connection(*args,**kwargs):yield SimpleNamespace()
                materialized=[]
                async def normal_control(client,supa,existing,data,pool):
                    identifier=data['canonical'].id
                    self.assertIn(identifier,(2583,5166));self.assertIsNotNone(existing)
                    self.assertEqual(existing['source_message_id'],identifier);materialized.append(identifier)
                    return dict(id=existing['id'],slug=existing['slug'],title=existing['title'],source_id=identifier)
                def allowed_title(name):
                    self.assertIn(name,('Лазурит','Терра Ривьера'));return False
                def catalog_identity(**kwargs):
                    self.assertNotIn('message_id',kwargs,'Скрытый пост дошёл до сопоставления идентичности');return []
                bomb=Mock(side_effect=AssertionError('Запрещена замена/удаление/создание slug'))
                replace=AsyncMock(side_effect=AssertionError('Запрещён поиск замены скрытому посту'))
                with patch.object(snapshot,'SNAPSHOT_PATH',store),patch.multiple(sync,
                        ROOT=root,OUTPUT_DIR=root/'output',CARD_DIR=root/'cards',KV_CARD_DIR=root/'kv-cards',
                        CURRENT_PAGES_FILE=root/'output/current.json',POSTS_FILE=root/'output/posts.json',
                        TOPICS_FILE=root/'topics.json',KV_CARDS_FILE=root/'kv-cards.json',
                        SKIP_SUPABASE_SYNC=True,TARGET_SYNC_MODE=False,TARGET_HOTEL_SOURCE_IDS=set(),TARGET_KV_TOPIC_IDS=set(),
                        connected_telegram_client=fake_connection,build_hotel_objects=AsyncMock(return_value=incoming),
                        build_kvartira_objects=AsyncMock(return_value=([],[])),load_hidden_slugs=Mock(return_value=HIDDEN),
                        is_blocked_hotel_title=Mock(side_effect=allowed_title),object_identity_keys=Mock(side_effect=catalog_identity),
                        replaces_existing_hotel=replace,materialize_object=AsyncMock(side_effect=normal_control),
                        cleanup_removed_listing=bomb,build_slug=bomb,retire_replaced_listing=bomb):
                    asyncio.run(sync.main())
                self.assertEqual(materialized,[2583,5166]);replace.assert_not_awaited();bomb.assert_not_called()
                after={str(p.relative_to(root)):(p.read_bytes(),p.stat().st_mtime_ns) for p in protected}
                self.assertEqual(before,after)
                pages=json.loads((root/'output/current.json').read_text())
                self.assertEqual({p['source_id'] for p in pages},{2583,5166})
                self.assertEqual(len(list((root/'hotels').glob('*/index.html'))),3)


def test_active_snapshot_counts_match_declared_totals():
    from catalog_id_integrity import validate_ci
    data=json.loads((ROOT/'data/catalog-snapshot.json').read_text())
    validate_ci(data,json.loads((ROOT/'tools/hidden_listings.json').read_text()))
    active=[r for r in data['listings'] if r.get('is_active',True)]
    assert data['listings_total']==len(active)
    assert data['listings_hotels']==sum(r['source_kind']=='hotel' for r in active)
    assert data['listings_kvartira']==sum(r['source_kind']=='kvartira' for r in active)
    rows={r['slug']:r for r in active}
    assert rows['akira-2k-kvartira-1623']['source_message_id'] == 1623
    assert rows['mira-dom-suhum-1345']['source_message_id']==1336
    assert rows['miraslava-mini-otel-3143']['source_message_id']==3143


def test_incomplete_catalog_is_still_rejected(tmp_path):
    import resort_pages
    data=json.loads((ROOT/'data/catalog-snapshot.json').read_text())
    data['listings_total']+=1
    path=tmp_path/'snapshot.json'
    path.write_text(json.dumps(data))
    generator=SimpleNamespace(SNAPSHOT_PATH=path)
    with pytest.raises(ValueError,match='Неполный каталог'):
        resort_pages.build(generator,[],None,None,None)
