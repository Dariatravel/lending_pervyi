"""Точная старая карточка МИРЫ не сопоставляется с домом-тёзкой."""
import contextlib
import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import build_old_site_redirect_map as generator

ROUTE='/tproduct/731376524442-mira-kompleks-u-ozera'
TARGET='/hotels/mira-domiki-i-nomera-u-ozera-2956/'
ROOT=Path(__file__).resolve().parents[1]

class MiraTildaTests(unittest.TestCase):
    def generate(self,pages):
        with TemporaryDirectory() as folder:
            root=Path(folder);out=root/'map.json';audit=root/'audit.json';catalog=root/'catalog.json'
            audit.write_text(json.dumps({'pages':pages}))
            # Комплекс отсутствует в продаже; единственный тёзка не должен его занять.
            catalog.write_text(json.dumps({'listings':[{'title':'"МИРА" дом под ключ','page_url':'/kvartira/mira-dom-suhum-1345/'}]}))
            with patch.multiple(generator,ROOT=root,AUDIT_PATH=audit,CATALOG_PATH=catalog,OUT_PATH=out,REPORT_PATH=root/'report.txt'),contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(generator.main(),0)
            return json.loads(out.read_text())['redirects']
    def test_exact_route_beats_fuzzy_for_slash_and_query(self):
        for suffix in ['', '/', '?utm_source=catalog','/?utm_source=catalog']:
            with self.subTest(suffix=suffix):
                result=self.generate([{'url':'https://abhazbereg.ru'+ROUTE+suffix,'h1':'"МИРА" комплекс у озера'}])
                self.assertEqual(result[ROUTE]['to'],TARGET)
                self.assertNotIn(ROUTE+'/',result)
    def test_override_survives_absent_or_changed_source_title(self):
        for pages in [[],[{'url':'https://abhazbereg.ru'+ROUTE,'h1':'Название изменено'}]]:
            self.assertEqual(self.generate(pages)[ROUTE]['to'],TARGET)
    def test_published_map_keeps_other_mira(self):
        routes=json.loads((ROOT/'data/old-site-redirects.json').read_text())['redirects']
        self.assertEqual(routes[ROUTE]['to'],TARGET)
        self.assertEqual(routes['/tproduct/738869558002-mira-dom-pod-klyuch']['to'],'/kvartira/mira-dom-suhum-1345/')
if __name__=='__main__':unittest.main()
