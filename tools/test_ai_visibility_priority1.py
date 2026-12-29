# -*- coding: utf-8 -*-
"""Регрессии редакционного изменения приоритета 1. Запуск из tools/ на Mini."""
from pathlib import Path
import importlib.util,json,re,sys,unittest
from html.parser import HTMLParser
ROOT=Path(__file__).resolve().parents[1]
SLUG='kak-snyat-kvartiru-v-gagre-u-hozyaev'
class Links(HTMLParser):
 def __init__(self):super().__init__();self.links=[];self.ids=[];self.h1=0
 def handle_starttag(self,t,attrs):
  a=dict(attrs)
  if t=='a' and a.get('href'):self.links.append(a['href'])
  if a.get('id'):self.ids.append(a['id'])
  if t=='h1':self.h1+=1
class Priority1(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  spec=importlib.util.spec_from_file_location('ai_search_priority1',ROOT/'tools/build_ai_search_assets.py')
  cls.mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.mod)
  cls.page=next(x for x in cls.mod.ANSWER_PAGES if x['slug']==SLUG)
  cls.html=(ROOT/'answers'/SLUG/'index.html').read_text()
  cls.home=(ROOT/'index.html').read_text()
 def test_rendered_html_matches_source(self):
  self.assertEqual(self.html,self.mod.render_answer_page(self.page,self.mod.asset_version()))
 def test_examples_are_active_gagra_apartments(self):
  rows=json.loads((ROOT/'data/catalog-snapshot.json').read_text())['listings']
  for slug in ('siti-gagra-kvartira-2k-gagra-1242','magnoliya-kvartira-3k-gagra-1253'):
   row=next(x for x in rows if x['slug']==slug)
   self.assertIsNot(row.get('is_active'),False);self.assertEqual(row['city'],'Гагра');self.assertEqual(row['source_kind'],'kvartira')
   self.assertIn('/kvartira/'+slug+'/',self.html)
 def test_no_retired_or_unresolved_examples(self):
  own=json.dumps(self.page,ensure_ascii=False)
  for slug in ('tihaya-obitel','mimoza','akirtava','akira-','lazurit-suhum','mira-domiki'):
   self.assertNotIn(slug,own)
 def test_links_resolve_to_static_files(self):
  for content in (self.html,self.home.split('id="where-to-book"',1)[1].split('</section>',1)[0]):
   parser=Links();parser.feed(content)
   for href in parser.links:
    if href.startswith('/'):
     path=href.split('#')[0].split('?')[0]
     file=ROOT/path.lstrip('/')
     if path.endswith('/'):file=file/'index.html'
     self.assertTrue(file.is_file(),href)
 def test_home_section_unique_and_not_hidden(self):
  self.assertEqual(self.home.count('id="where-to-book"'),1)
  block=self.home.split('id="where-to-book"',1)[1].split('</section>',1)[0]
  self.assertNotIn('hidden',block);self.assertIn('Где забронировать жильё в Абхазии',block)
  for slug in ('gagra','pitsunda','ldzaa','novyy-afon','suhum'):
   self.assertIn('/podborki/'+slug+'-vse-varianty/',block)
 def test_editorial_content_has_no_price_or_route_promises(self):
  own=json.dumps(self.page,ensure_ascii=False)
  for term in ('24/7','круглосуточ','цена ниже отеля','каждый объект','море чище'):
   self.assertNotIn(term,own)
  self.assertIn('дату съёмки',own);self.assertIn('стоимость и свободные даты',own)
 def test_final_html_has_no_universal_inspection_or_price_promise(self):
  for term in ('с каждым объектом', 'каждый объект', 'цене напрямую от отеля', 'цена ниже отеля'):
   self.assertNotIn(term,self.html)
  self.assertIn('Итоговую стоимость и порядок предоплаты согласуйте до оплаты.',self.html)
 def test_h1_and_ids(self):
  for content in (self.html,self.home):
   parser=Links();parser.feed(content)
   self.assertEqual(parser.h1,1);self.assertEqual(len(parser.ids),len(set(parser.ids)))
if __name__=='__main__':unittest.main(verbosity=2)
