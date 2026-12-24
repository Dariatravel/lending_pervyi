"""Прототип защиты Регин на изолированных файлах, без сети/публикации."""
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from bs4 import BeautifulSoup
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import kira_public_export as export
from scripts.public_layout_preflight import check_public_layout

class ReginaPreflightTests(unittest.TestCase):
    def fixture(self,project):
        slug,_,_=export.PROJECTS[project]
        page=(export.ROOT/'hotels'/slug/'index.html').read_text()
        saved=export.snapshot_path(slug).read_bytes();data=json.loads(saved)
        soup=BeautifulSoup(page,'html.parser');lines=soup.select_one('p.location').get_text('|',strip=True).split('|')
        # Только тестовая заполненная DTO из уже публичных полей, не fallback кода.
        data.update(guest_title=soup.h1.get_text(' ',strip=True),
                    guest_address=next(t.removeprefix('📍').strip() for t in lines if t.startswith('📍')),
                    beach_text=next(t.removeprefix('🏖️').strip() for t in lines if t.startswith('🏖')),
                    capacity_text=next(t.removeprefix('👥').strip() for t in lines if t.startswith('👥')))
        return slug,page,saved,data
    def check(self,page,data,slug):
        return check_public_layout(page,data,slug,validator=export.validate,render_prices=export.render_prices)
    def test_missing_fields_rejected_no_fallback_or_input_mutation(self):
        for project in ('regina-first','regina-second'):
            slug,page,_,data=self.fixture(project)
            for field in ('guest_title','guest_address','beach_text','capacity_text'):
                for blank in (None,'','  '):
                    bad=copy.deepcopy(data);bad[field]=blank;before=copy.deepcopy(bad)
                    with self.subTest(project=project,field=field,blank=blank), self.assertRaisesRegex(ValueError,field):
                        self.check(page,bad,slug)
                    self.assertEqual(bad,before)
    def test_confirmed_matching_card_allowed(self):
        slug,page,_,data=self.fixture('regina-second');before=copy.deepcopy(data)
        self.assertIsNone(self.check(page,data,slug));self.assertEqual(data,before)
    def test_price_layout_delta_and_empty_document_blocked(self):
        slug,page,_,data=self.fixture('regina-first')
        with self.assertRaisesRegex(ValueError,'блока цен'):self.check(page,data,slug)
        bad=copy.deepcopy(data);bad['prices']=None
        with self.assertRaisesRegex(ValueError,'Пустой прайс'):self.check(page,bad,slug)
        slug,page,_,data=self.fixture('regina-second')
        data['prices']['groups'][1]['rows'][0]['amount']='99999'
        with self.assertRaisesRegex(ValueError,'блока цен'):self.check(page,data,slug)
    def test_icon_only_and_bad_binding_rejected(self):
        slug,page,_,data=self.fixture('regina-second')
        for field,icon in (('guest_address','📍'),('beach_text','🏖️'),('capacity_text','👥')):
            bad=copy.deepcopy(data);bad[field]=icon
            with self.assertRaisesRegex(ValueError,field):self.check(page,bad,slug)
        bad=copy.deepcopy(data);bad['hotel_id']='wrong'
        with self.assertRaises(ValueError):self.check(page,bad,slug)
    def test_other_cards_and_legacy_format_unchanged(self):
        validator=Mock(side_effect=AssertionError('Не должен вызываться'))
        renderer=Mock(side_effect=AssertionError('Не должен вызываться'))
        self.assertIsNone(check_public_layout('original',{'beach_text':None},'telegram-control',validator=validator,render_prices=renderer))
        slug,_,_,data=self.fixture('regina-first');data.pop('beach_text');data.pop('capacity_text')
        self.assertIsNone(check_public_layout('original',data,slug,validator=validator,render_prices=renderer))
        validator.assert_not_called();renderer.assert_not_called()
    def test_full_import_failures_leave_every_temp_file_unchanged_before_media(self):
        for project in ('regina-first','regina-second'):
            slug,page,saved,data=self.fixture(project)
            failures=[('guest_title',None),('guest_address',None)]
            if project=='regina-first':failures.append(('price_layout_delta',None))
            for field,blank in failures:
                candidate=copy.deepcopy(data)
                if field!='price_layout_delta':candidate[field]=blank
                with self.subTest(project=project,field=field), tempfile.TemporaryDirectory(prefix='regina-preflight-') as temporary:
                    root=Path(temporary);target=root/'hotels'/slug/'index.html';target.parent.mkdir(parents=True);target.write_text(page)
                    snapshot=root/'saved.json';snapshot.write_bytes(saved)
                    before={str(p.relative_to(root)):(p.read_bytes(),p.stat().st_mtime_ns) for p in root.rglob('*') if p.is_file()}
                    def response(*args,**kwargs):
                        stream=io.BytesIO(json.dumps(candidate).encode());stream.headers={'X-Hotel-Media':'published-v1'};return stream
                    optimizer=Mock(side_effect=AssertionError('Оптимизация запрещена при отказе'))
                    with patch.object(export,'ROOT',root),patch.object(export,'snapshot_path',return_value=snapshot),patch.object(export,'urlopen',side_effect=response),patch.object(sys,'argv',['export','--hotel',project,'--optimize-media','--apply']),patch.dict(sys.modules,{'crm_web_media':SimpleNamespace(optimize=optimizer)}):
                        with self.assertRaises(ValueError):export.main()
                    optimizer.assert_not_called()
                    after={str(p.relative_to(root)):(p.read_bytes(),p.stat().st_mtime_ns) for p in root.rglob('*') if p.is_file()}
                    self.assertEqual(before,after)
    def test_confirmed_4987_full_import_only_in_temporary_folder(self):
        slug,source,saved,data=self.fixture('regina-second')
        expected=export.validate(copy.deepcopy(data),slug)
        with tempfile.TemporaryDirectory(prefix='regina-positive-') as temporary:
            root=Path(temporary);target=root/'hotels'/slug/'index.html';target.parent.mkdir(parents=True);target.write_text(source)
            snapshot=root/'saved.json';snapshot.write_bytes(saved)
            def response(*args,**kwargs):
                stream=io.BytesIO(json.dumps(data).encode());stream.headers={'X-Hotel-Media':'published-v1'};return stream
            with patch.object(export,'ROOT',root),patch.object(export,'snapshot_path',return_value=snapshot),patch.object(export,'urlopen',side_effect=response),patch.object(sys,'argv',['export','--hotel','regina-second','--apply']):
                export.main()
            parsed=BeautifulSoup(target.read_text(),'html.parser')
            self.assertEqual(parsed.h1.get_text(),expected['guest_title'])
            self.assertIn(expected['guest_address'],parsed.select_one('p.location').get_text())
            self.assertEqual(json.loads(snapshot.read_text()),expected)
            self.assertEqual(str(parsed.select_one('#prices')),str(BeautifulSoup(source,'html.parser').select_one('#prices')))

    def test_4957_base_rates_characterized_not_rewritten(self):
        slug,page,_,data=self.fixture('regina-first');soup=BeautifulSoup(page,'html.parser').select_one('#prices')
        titles={g['title'] for g in data['prices']['groups']};old=[];category=None;global_extra=[]
        for li in soup.select('li'):
            text=li.get_text(' ',strip=True)
            if text in titles:category=text
            elif 'price-card__season-line' in li.get('class',[]):old.append((category,text))
            elif 'Доп место' in text:global_extra.append(text)
        rows=[];extra=[]
        for group in data['prices']['groups']:
            for row in group['rows']:
                if row.get('extra'):extra.append((group['title'],row['amount'],row['period']))
                elif row['amount']:rows.append((group['title'],row['amount']+'₽ - '+row['period']+(' · '+row['note'] if row['note'] else '')))
        # Характеризация именно закреплённого снимка лаборатории, не новый прайс.
        self.assertEqual(old,rows);self.assertEqual(len(rows),30)
        self.assertEqual(len(extra),6);self.assertEqual(len(global_extra),1)
        self.assertEqual(len({category for category,_ in old}),6)
        print(json.dumps({'slug':slug,'base_rows_equal':True,'base_rows':30,'document_per_group_extras':6,'html_unassigned_extra':1,'publication_blocked_pending_confirmation':True}))

if __name__=='__main__':unittest.main()
