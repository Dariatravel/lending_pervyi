"""Исключение 5414: разные ID/заголовки, контроли и отсутствие побочных действий."""
import asyncio
import copy
import json
import math
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock, patch
from contextlib import asynccontextmanager

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import catalog_snapshot as snapshot
import sync_catalog_from_telegram as sync
from hidden_hotel_identity import hidden_hotel_identity_slug as guard, LAZURIT_SUHUM_SLUG as SLUG

ADDRESS = 'с. Дранда, ул. Морская, 2А, 42.879091, 41.098381'
HIDDEN = {SLUG}

class HiddenHotelIdentityTests(unittest.TestCase):
    def match(self, number, title, location='', *, hidden=HIDDEN, kind='hotel'):
        return guard(source_kind=kind, source_id=number, title=title, location=location, hidden_slugs=hidden)

    def test_original_id_does_not_depend_on_title_or_active_lookup(self):
        for title in ('', None, 'Новое название без прежнего бренда', 'ТЕРРА РИВЬЕРА'):
            with self.subTest(title=title): self.assertEqual(self.match(5414,title),SLUG)

    def test_repost_name_address_and_coordinates(self):
        cases=[('«ЛАЗУРИТ-СУХУМ» новый заголовок',''),('Lazurit Sukhum',''),
               ('Лазурит','Дранда, Морская, д. 2 А'),('Лазурит','село Дранда, улица Морская, дом №2А'),('LAZURIT','Dranda, Morskaya, 2a'),
               ('Лазурит','42.879091, 41.098381'),('Лазурит','42.879035767396914, 41.09848828836055'),
               ('Лазурит','https://yandex.ru/maps/?ll=41.098381%2C42.879091')]
        for title,location in cases:
            with self.subTest(title=title,location=location):self.assertEqual(self.match(99999,title,location),SLUG)

    def test_controls_and_ambiguous_matches_not_hidden(self):
        cases=[(2583,'Лазурит', 'Лдзаа, Рыбзаводская,39'),(2583,'Лазурит Сухум',ADDRESS),
               (99998,'Лазурит Лдзаа',ADDRESS),(99998,'Лазурит Сухум','Лдзаа, Рыбзаводская,39'),
               (5166,'ТЕРРА РИВЬЕРА', 'с. Дранда, ул. Морская, 42.886073, 41.096884'),
               (99998,'Терра Ривьера, бывший Лазурит Сухум',ADDRESS),
               (99998,'TERRA RIVIERA, formerly Lazurit Sukhum',ADDRESS),
               (99998,'Другой отель',ADDRESS),(99998,'Лазуритный',ADDRESS),
               (99998,'Лазурит','Дранда, Морская,12А'),(99998,'Лазурит','Дранда, Морская,2А/1'),(99998,'Лазурит','Дранда, Морская,2А-Б'),(99998,'Лазурит','Дранда, Морская,2А, корпус1'),(99998,'Лазурит','Дранда, Морская,2А.1'),(99998,'Лазурит','Дранда, Морская,2'),
               (99998,'Лазурит','Дранда, Ленина,2А'),(99998,'Лазурит','Гагра, Морская,2А'),
               (99998,'Лазурит','42.886073,41.096884'),(99998,'Лазурит','Дранда, Морская')]
        for number,title,location in cases:
            with self.subTest(number=number,title=title,location=location):self.assertIsNone(self.match(number,title,location))

    def test_rule_lifetime_channel_and_invalid_id(self):
        for number in (5414,99999):
            self.assertIsNone(self.match(number,'Лазурит Сухум',ADDRESS,hidden=set()))
            self.assertIsNone(self.match(number,'Лазурит Сухум',ADDRESS,hidden={'other'}))
            self.assertIsNone(self.match(number,'Лазурит Сухум',ADDRESS,kind='kvartira'))
        for number in (None,True,'not-an-id',5414.5):self.assertIsNone(self.match(number,'Лазурит Сухум',ADDRESS))
        self.assertEqual(self.match('5414','Новый заголовок'),SLUG)

    def test_coordinate_boundaries(self):
        for meters,expected in ((29,SLUG),(31,None)):
            lat=42.879091+math.degrees(meters/6371000)
            self.assertEqual(self.match(99999,'Лазурит',f'{lat:.9f},41.098381'),expected)
        for location in ('142.879091,41.098381','NaN,41.098381','42.879091,Inf','41.098381,42.879091'):
            self.assertIsNone(self.match(99999,'Лазурит',location))

    def test_hidden_materialize_returns_before_lookup_render_retirement_or_any_write(self):
        cases=[(5414,'Полностью другое имя',''),(99999,'Лазурит Сухум',''),(99999,'Лазурит',ADDRESS)]
        existing_cases=[None,dict(id=2583,slug='lazurit-novyy-otel-s-zavtrakami-2583',title='Лазурит'),
                        dict(id=5166,slug='terra-rivera-eko-kompleks-5166',title='Терра Ривьера')]
        for number,title,location in cases:
            for existing in existing_cases:
                data={'source_kind':'hotel','canonical':SimpleNamespace(id=number),'parsed':{'title':title,'location':location},'media_messages':[]}
                pool={'existing'};before=copy.deepcopy(data)
                bomb=Mock(side_effect=AssertionError('После раннего отказа побочные действия запрещены'))
                with self.subTest(number=number,existing=existing),patch.object(sync,'load_hidden_slugs',return_value=HIDDEN),patch.multiple(sync,build_slug=bomb,find_active_duplicate_by_title=bomb,is_crm_managed=bomb,retire_replaced_listing=bomb,snapshot_deactivate_listing=bomb,snapshot_upsert_listing=bomb):
                    result=asyncio.run(sync.materialize_object(bomb,bomb,existing,data,pool))
                self.assertEqual(result,dict(id=0,slug=SLUG,title=sync.normalize_title(title),source_id=number,hidden=True))
                self.assertEqual(data,before);self.assertEqual(pool,{'existing'});bomb.assert_not_called()

    def test_inactive_store_does_not_allow_renamed_5414_and_files_stay_unchanged(self):
        with TemporaryDirectory(prefix='lazurit-identity-') as folder:
            root=Path(folder);store=root/'snapshot.json';page=root/'notice.html'
            hidden=dict(id=1,slug=SLUG,source_kind='hotel',source_channel='abhazbooking',source_message_id=5414,is_active=False,details={'prices':[{'amount':'1234','period':'fixture'}]},media=[{'public_url':'fixture.webp'}])
            control=dict(id=2,slug='lazurit-novyy-otel-s-zavtrakami-2583',source_kind='hotel',source_channel='abhazbooking',source_message_id=2583,is_active=True)
            store.write_text(json.dumps({'listings':[hidden,control]}));page.write_text('Сохранённая временная страница')
            before={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in root.iterdir()}
            with patch.object(snapshot,'SNAPSHOT_PATH',store):
                self.assertEqual(snapshot.listings_by_kind('hotel'),[control])
                self.assertNotIn(('abhazbooking',5414),snapshot.listing_map_by_source())
                existing=next((r for r in snapshot.listings_by_kind('hotel') if r['source_message_id']==5414),None)
                data={'source_kind':'hotel','canonical':SimpleNamespace(id=5414),'parsed':{'title':'Другой заголовок'},'media_messages':[]}
                with patch.object(sync,'load_hidden_slugs',return_value=HIDDEN),patch.object(sync,'build_slug',side_effect=AssertionError('Нельзя создавать новый slug')):
                    self.assertTrue(asyncio.run(sync.materialize_object(None,None,existing,data,set()))['hidden'])
            self.assertEqual({p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in root.iterdir()},before)

    def test_non_hidden_reposts_reach_normal_path_without_real_import(self):
        for number,title,location,hidden in [(99999,'Лазурит','Лдзаа,Рыбзаводская,39',HIDDEN),(99999,'Терра Ривьера',ADDRESS,HIDDEN),(99999,'Другой отель',ADDRESS,HIDDEN),(5414,'Новый заголовок','',set()),(99999,'Лазурит Сухум',ADDRESS,set())]:
            data={'source_kind':'hotel','canonical':SimpleNamespace(id=number),'parsed':{'title':title,'location':location},'media_messages':[]}
            with self.subTest(title=title),patch.object(sync,'load_hidden_slugs',return_value=hidden),patch.object(sync,'find_active_duplicate_by_title',return_value=None),patch.object(sync,'build_slug',side_effect=RuntimeError('NORMAL_PATH')):
                with self.assertRaisesRegex(RuntimeError,'NORMAL_PATH'):asyncio.run(sync.materialize_object(None,None,None,data,set()))

    def test_full_main_skips_hidden_before_matching_and_preserves_cleanup_controls(self):
        for number,title,location in [(5414,'Совсем другое имя',''),(99999,'Лазурит Сухум',''),(99999,'Лазурит',ADDRESS)]:
            with self.subTest(number=number,title=title),TemporaryDirectory(prefix='lazurit-full-main-') as folder:
                root=Path(folder);store=root/'data/catalog-snapshot.json';store.parent.mkdir()
                hidden=dict(id=1,slug=SLUG,source_kind='hotel',source_channel='abhazbooking',source_message_id=5414,is_active=False,details={'prices':[{'amount':'1234','period':'fixture-only'}]},media=[{'public_url':'fixture.webp'}])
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
                if number!=5414:self.assertNotIn(5414,[o['canonical'].id for o in incoming])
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

if __name__=='__main__':unittest.main()
