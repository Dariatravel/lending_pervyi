"""Tariff identity, regeneration and isolation of the single-page price pilot."""
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch
import html

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'scripts')]
from bs4 import BeautifulSoup
from gega_prices import SLUG, apply_to_page_html, parse_lines
from supplemental_store import apply_to_page_html as with_supplemental


class GegaPricesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture=json.loads((ROOT/'tools/fixtures/gega-prices-20261124.json').read_text())
        cls.original = ('<html><head></head><body><main class="hotel-site-concept">'
            '<div class="benefit-grid"><li>Размещение с животными возможно с доп платой 2500₽.</li></div>'
            '<div class="hotel-site-concept__detail-grid"><div class="hotel-site-concept__detail-main">'
            '<section id="supplemental-comments"><article class="room-overview-card"><h3>Цены с 30 апреля:</h3><p>'+
            html.escape('\n'.join(fixture['summer_lines']))+'</p><img src="'+fixture['images'][-1]+'"></article></section>'
            +''.join('<img src="'+url+'">' for url in fixture['images'][:-1])+'</div>'
            '<aside><section id="prices" class="hotel-price-section"><article class="price-card"><ul class="price-card__seasons">'+
            ''.join('<li>'+html.escape(line)+'</li>' for line in fixture['winter_lines'])+
            '</ul></article></section></aside></div></main></body></html>')
        cls.output = apply_to_page_html(cls.original,SLUG)

    def test_112_archived_rates_remain_offline_only(self):
        soup = BeautifulSoup(self.original,'html.parser')
        winter = [li.get_text(' ',strip=True) for li in soup.select('#prices li')]
        summer = soup.select_one('#supplemental-comments .room-overview-card p').get_text(chr(10)).splitlines()
        expected = parse_lines(winter)[0]+parse_lines(summer)[0]
        self.assertEqual(len(expected),14)
        self.assertEqual(sum(len(p['rows']) for p in expected),112)
        updated = BeautifulSoup(self.output,'html.parser')
        self.assertFalse(updated.select('[data-gega-period],.gega-reference,[data-gega-source],template'))
        self.assertFalse(updated.select('#prices .price-card,#gega-period'))
        self.assertNotIn('₽',updated.select_one('#prices').get_text())
        self.assertTrue(updated.select_one('[data-hotel="gega"] [data-guest-search]'))

    def test_prices_full_width_and_no_price_article_left_in_overviews(self):
        s=BeautifulSoup(self.output,'html.parser')
        self.assertIn('hotel-site-concept__detail-grid',s.select_one('#prices').parent['class'])
        self.assertFalse(s.select('#supplemental-comments'))
        self.assertEqual(len(s.select('#prices')),1)

    def test_old_supplements_are_not_inserted_as_room_tariffs(self):
        s=BeautifulSoup(self.output,'html.parser')
        self.assertFalse(s.select('.gega-extras, .price-card'))
        self.assertIn('2500₽',s.select_one('.benefit-grid').get_text())

    def test_original_image_preserved_and_no_media_changes(self):
        def images(source):
            return sorted(img.get('src','') for img in BeautifulSoup(source,'html.parser').find_all('img'))
        expected = [url for url in images(self.original) if '/supplemental/block-01/photo-01.jpg' not in url]
        self.assertEqual(expected,images(self.output))
        self.assertFalse(BeautifulSoup(self.output,'html.parser').select('.gega-original-image'))

    def test_second_application_and_fresh_supplement_do_not_duplicate_or_lose_prices(self):
        twice = apply_to_page_html(self.output,SLUG)
        a,b=BeautifulSoup(twice,'html.parser'),BeautifulSoup(self.output,'html.parser')
        self.assertEqual(str(a.select_one('#prices')),str(b.select_one('#prices')))
        self.assertEqual(len(a.select('link[data-gega-prices]')),1)
        self.assertFalse(a.select('script[data-gega-prices]'))
        fresh = with_supplemental(self.output,SLUG)
        self.assertNotIn('data-gega-period',fresh)

    def test_other_pages_are_unchanged(self):
        for page in (ROOT/'hotels').glob('*/index.html'):
            if page.parent.name != SLUG:
                original=page.read_text()
                self.assertEqual(apply_to_page_html(original,page.parent.name),original)

    def test_missing_category_or_unknown_room_fails_closed(self):
        with self.assertRaises(ValueError):parse_lines(['С 1 по 10 мая с завтраками','4000₽ - Неизвестный номер'])
        with self.assertRaises(ValueError):parse_lines(['С 1 по 10 мая с завтраками','4000₽ - Люкс'])

    def test_static_price_audit_does_not_read_archived_prices(self):
        from audit_telegram_site_prices import site_price_lines_ordered,site_prices
        self.assertTrue(site_price_lines_ordered(self.original))
        self.assertFalse(site_price_lines_ordered(self.output))
        self.assertFalse(site_prices(self.output)[2])

    def test_detail_writer_cannot_restore_static_tariffs(self):
        import apply_telegram_detail_sections as writer
        lines=json.loads((ROOT/'tools/fixtures/gega-prices-20261124.json').read_text())['winter_lines']
        new_lines=[line.replace('3000₽','3999₽') for line in lines]
        output=[];path=ROOT/'hotels'/SLUG/'index.html'
        with patch.object(Path,'read_text',return_value=self.output),patch.object(Path,'write_text',side_effect=lambda value,**kw:output.append(value)),patch.object(writer,'fetch_og_description',return_value='✔️ЦЕНЫ:\n'+'\n'.join(new_lines)):
            changed,_=writer.apply_to_page(path,'abhazbooking',5510,False)
        self.assertNotIn('3999',output[0] if changed else self.output)

    def test_price_block_replacement_preserves_live_calendar_without_winter_reference(self):
        from sync_prices_from_telegram import replace_prices_block
        source=BeautifulSoup(self.original,'html.parser').select_one('#prices')
        result=replace_prices_block(self.output,str(source).replace('3000₽','3999₽'),SLUG)
        parsed=BeautifulSoup(result,'html.parser')
        self.assertIsNotNone(parsed.select_one('[data-gega-live-table]'))
        script = parsed.select_one('script[data-gega-live]')['src']
        script=script.split('?')[0]
        self.assertRegex(script, r'^/assets/hotel-live-prices-v\d+\.js$')
        self.assertTrue((ROOT / script.lstrip('/')).is_file())
        self.assertNotIn('3999',result)

    def test_removed_summer_source_does_not_leave_old_tariffs_or_image(self):
        parsed=BeautifulSoup(self.output,'html.parser')
        for node in parsed.select('[data-gega-summer-source], .gega-original-image'):node.decompose()
        result=apply_to_page_html(str(parsed),SLUG)
        soup=BeautifulSoup(result,'html.parser')
        self.assertFalse(soup.select('[data-gega-period]'))
        self.assertFalse(soup.select('[data-gega-summer-source]'))
        self.assertFalse(soup.select('.gega-original-image'))

    def test_changed_guest_basis_is_not_silently_replaced_with_three(self):
        changed=self.original.replace('за трехместное размещение','за четырехместное размещение')
        self.assertNotIn('за четырехместное размещение',apply_to_page_html(changed,SLUG))


if __name__=='__main__':unittest.main()
