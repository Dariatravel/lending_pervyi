"""Integration boundaries for hotels with external rates."""
import json
from pathlib import Path
import re
import sys
import unittest

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'scripts'))
from external_rates import LIVE_HOTELS
from rebuild_from_supabase import render_card_price_html
from shambala_prices import apply_to_page_html
from sync_prices_from_telegram import replace_prices_block


class ExternalRates(unittest.TestCase):
    def test_only_live_pages_drop_prices_including_telegram_replacement(self):
        self.assertEqual(set(LIVE_HOTELS.values()), {'gega','comfort','shambala','stolitsa','ainlan'})
        prices = '<section class="hotel-price-section" id="prices"><article class="price-card">99987 ₽</article></section>'
        for slug, provider in LIVE_HOTELS.items():
            with self.subTest(slug=slug):
                page = (ROOT / 'hotels' / slug / 'index.html').read_text()
                restored = replace_prices_block(page,prices,slug)
                self.assertNotIn('99987',restored)
                self.assertEqual(apply_to_page_html(restored,slug),restored)
                for value in (page,restored):
                    soup = BeautifulSoup(value,'html.parser')
                    self.assertEqual(len(soup.select('#prices')),1)
                    self.assertEqual(len(soup.select('#prices .gega-live[data-hotel="'+provider+'"] form')),1)
                    self.assertFalse(soup.select('.gega-reference,.price-card,[data-gega-source],[data-gega-summer-source]'))
                    self.assertNotIn('₽',soup.select_one('#prices').get_text())
        self.assertIn('99987',replace_prices_block(prices,prices,'other'))

    def test_no_monthly_rate_on_static_and_dynamic_cards(self):
        monthly = json.loads((ROOT / 'data/min-prices-today.json').read_text())
        client = (ROOT / 'scripts.js').read_text()
        for slug in LIVE_HOTELS:
            self.assertNotIn(slug,monthly['prices'])
            self.assertIn(slug,client)
            self.assertIn('Уточнить стоимость',render_card_price_html(slug))
        pattern = re.compile(r'<a [^>]*href="/hotels/(' + '|'.join(LIVE_HOTELS) + r')/"[^>]*>.*?</a>', re.S)
        found = set()
        for page in [ROOT / 'index.html', *(ROOT / 'podborki').glob('*/index.html')]:
            for hit in pattern.finditer(page.read_text()):
                if 'catalog-card' not in hit[0]:
                    continue
                found.add(hit[1])
                self.assertIn('Уточнить стоимость',hit[0],(page,hit[1]))
                self.assertNotIn('Цена от',hit[0],(page,hit[1]))
        self.assertTrue(found)
