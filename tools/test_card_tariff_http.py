"""Настоящий loopback HTTP, только временные SQLite/HTML/поколения."""
import copy
import fcntl
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler
from uuid import uuid4
from wsgiref.simple_server import make_server, WSGIRequestHandler
from bs4 import BeautifulSoup
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_card_tariff_receiver as fixture
from scripts.card_tariff_http import PublicCardReader
from scripts.card_tariff_runtime import FilePublisher, ConnectionRouter
from scripts import card_tariff_update as update


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


class HttpReaderTests(unittest.TestCase):
    request = fixture.ReceiverTests.request

    def setUp(self):
        fixture.ReceiverTests.setUp(self)
        self.event['prices']['groups'][0]['rows'].append({'amount':'700','period':'ребёнок','note':'до 12 лет','extra':True})
        self.temp = tempfile.TemporaryDirectory(prefix='card-http-lab-')
        self.root = Path(self.temp.name)
        self.path = self.root / 'hotel.sqlite'
        with sqlite3.connect(self.path) as db:
            self.db.backup(db)
            page = db.execute('SELECT page FROM card_tariff_bindings').fetchone()[0]
            db.execute('UPDATE card_tariff_bindings SET page=?', (page + '<img src="/test.webp"><aside>photo kept</aside>',))
        self.static_root = self.root / 'static'
        self.url = '/hotels/' + self.slug + '/'
        self.static_file = self.static_root / 'hotels' / self.slug / 'index.html'
        self.static_file.parent.mkdir(parents=True)
        self.static_file.write_text('<h1>STATIC CARD</h1><section id="prices">baseline</section>')
        self.telegram = self.static_root / 'hotels' / 'telegram-control' / 'index.html'
        self.telegram.parent.mkdir(parents=True)
        self.telegram.write_text('<h1>TELEGRAM CONTROL</h1>')
        self.purges = []
        self.publisher = FilePublisher(self.root / 'generations', self.hotel, lambda e: self.purges.append(e['event_id']) or True)
        self.router = ConnectionRouter({self.hotel: (self.path, self.publisher)}, self.secret, enabled=True, clock=self.receiver.clock)
        self.reader = PublicCardReader(self.static_root, {self.url: (self.hotel, self.slug, self.path, self.publisher)}, enabled=True)
        self.server = make_server('127.0.0.1', 0, self.reader, handler_class=Quiet)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()
        self.base = 'http://127.0.0.1:' + str(self.server.server_port)
        self.client = build_opener(ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.reader.close(); self.temp.cleanup()
        fixture.ReceiverTests.tearDown(self)

    def http(self, path=None, method='GET'):
        request = Request(self.base + (path or self.url), method=method)
        try:
            response = self.client.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.read(), dict(response.headers)

    def publish(self, event=None):
        return self.router.handle(*self.request(event or self.event))

    def next_event(self, revision):
        event = copy.deepcopy(self.event)
        event.update(event_id=str(uuid4()), previous_revision=revision - 1, revision=revision)
        event['prices']['description'] = 'REVISION ' + str(revision)
        return event

    def assert_grid(self, body):
        soup = BeautifulSoup(body, 'html.parser')
        groups = [(group.select_one('h3').get_text(), [row.get_text() for row in group.select('li')])
                  for group in soup.select('#prices .price-card__tariff-group')]
        self.assertEqual(groups, [('Номер', ['4000₽ - 1–15 июня', '5000₽ - 16–30 июня', '700₽ - ребёнок · до 12 лет'])])
        self.assertEqual(len(soup.select('#prices .price-card__extra')), 1)

    def test_baseline_then_real_card_url_both_aliases_periods_repeat_head(self):
        self.assertEqual(self.http()[1], self.static_file.read_bytes())
        self.assertEqual(self.publish()[0], 200)
        stamp = (self.publisher.root / 'current.json').stat().st_mtime_ns
        for url in (self.url, self.url + 'index.html'):
            status, body, headers = self.http(url)
            self.assertEqual(status, 200); self.assertEqual(headers['X-Card-Source'], 'card')
            self.assertEqual(headers['Cache-Control'], 'no-store')
            self.assertIn('1–15 июня'.encode(), body); self.assertIn('16–30 июня'.encode(), body)
            self.assert_grid(body)
            self.assertIn(b'<img src="/test.webp">', body)
            self.assertEqual(body, self.publisher.read()['page'].encode())
        self.assertEqual(self.publish()[0], 200)
        self.assertEqual(len(self.purges), 1)
        self.assertEqual((self.publisher.root / 'current.json').stat().st_mtime_ns, stamp)
        status, head, headers = self.http(method='HEAD')
        self.assertEqual(status, 200); self.assertEqual(head, b'')
        self.assertEqual(int(headers['Content-Length']), len(self.http()[1]))

    def test_unregistered_and_registered_telegram_stay_static(self):
        original = self.telegram.read_bytes()
        self.assertEqual(self.publish()[0], 200)
        pointer = (self.publisher.root / 'current.json').read_bytes()
        self.assertEqual(self.http('/hotels/telegram-control/')[1], original)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE card_tariff_bindings SET source='telegram'")
            before = db.execute('SELECT * FROM card_tariff_bindings').fetchall()
        self.assertEqual(self.http()[1], self.static_file.read_bytes())
        self.assertEqual(self.http()[2]['X-Card-Source'], 'static')
        self.assertEqual(self.publish(self.next_event(9))[0], 409)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT * FROM card_tariff_bindings').fetchall(), before)
        self.assertEqual((self.publisher.root / 'current.json').read_bytes(), pointer)
        self.assertEqual(self.telegram.read_bytes(), original)

    def test_safe_rollback_requires_last_confirmed_static(self):
        self.assertEqual(self.publish()[0], 200)
        confirmed = self.http()[1]
        self.reader.enabled = False
        status, _, headers = self.http()
        self.assertEqual(status, 503); self.assertEqual(headers['Cache-Control'], 'no-store')
        self.static_file.write_bytes(confirmed)  # Только синтетический резерв в temp.
        status, body, headers = self.http()
        self.assertEqual(status, 200); self.assertEqual(body, confirmed)
        self.assertEqual(headers['X-Card-Source'], 'static-confirmed')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.publisher.read()['page'].encode(), confirmed)

    def test_corruption_or_missing_published_pointer_never_returns_stale_static(self):
        self.assertEqual(self.publish()[0], 200)
        pointer = self.publisher.root / 'current.json'
        saved = pointer.read_bytes()
        pointer.unlink()
        self.assertEqual(self.http()[0], 503)
        pointer.write_bytes(saved)
        generation = self.publisher.root / json.loads(saved)['event_id']
        (generation / 'payload.json').write_text('{}')
        status, body, headers = self.http()
        self.assertEqual(status, 503); self.assertNotEqual(body, self.static_file.read_bytes())
        self.assertEqual(headers['Cache-Control'], 'no-store')

    def test_publisher_lock_wait_is_bounded(self):
        self.assertEqual(self.publish()[0], 200)
        with (self.publisher.root / '.publish.lock').open('r') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            started = time.monotonic()
            status, _, headers = self.http()
            self.assertEqual(status, 503); self.assertLess(time.monotonic() - started, 2)
            self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.http()[0], 200)

    def test_static_permission_error_is_controlled(self):
        with patch('scripts.card_tariff_http.os.open', side_effect=PermissionError('fixture')):
            status, _, headers = self.http('/hotels/telegram-control/')
        self.assertEqual(status, 503); self.assertEqual(headers['Cache-Control'], 'no-store')

    def test_competing_symlink_substitution_does_not_escape_root(self):
        outside = self.root / 'outside.html'; outside.write_text('PRIVATE OUTSIDE')
        leaf = self.telegram
        real_open = os.open
        raced = []
        def replace_before_open(path, flags, *args, **kwargs):
            if path == 'index.html' and not raced:
                raced.append(True); leaf.unlink(); leaf.symlink_to(outside)
            return real_open(path, flags, *args, **kwargs)
        with patch('scripts.card_tariff_http.os.open', side_effect=replace_before_open):
            status, body, headers = self.http('/hotels/telegram-control/')
        self.assertTrue(raced); self.assertEqual(status, 503)
        self.assertNotIn(b'PRIVATE OUTSIDE', body); self.assertEqual(headers['Cache-Control'], 'no-store')

    def test_private_paths_methods_and_symlink_rejected(self):
        secret = self.root / 'outside.html'; secret.write_text('PRIVATE OUTSIDE')
        outside_dir = self.root / 'outside-dir'; outside_dir.mkdir(); (outside_dir / 'index.html').write_text('PRIVATE OUTSIDE')
        link = self.static_root / 'hotels' / 'linked'; link.symlink_to(outside_dir, target_is_directory=True)
        for path in ('/hotels/linked/index.html', '/hotels/../outside/index.html', '/.git/index.html', '/hotel.sqlite', '/data/catalog-snapshot.json', '/%252e%252e/outside/index.html'):
            with self.subTest(path=path):
                status, body, _ = self.http(path)
                self.assertIn(status, (404, 503)); self.assertNotIn(b'PRIVATE OUTSIDE', body)
        status, _, headers = self.http(method='POST')
        self.assertEqual(status, 405); self.assertEqual(headers['Allow'], 'GET, HEAD')

    def test_reading_recovered_state_and_following_event_matches_public_html(self):
        self.assertEqual(self.publish()[0], 200)
        ten = self.next_event(10)
        with sqlite3.connect(self.path) as db:
            page, previous = db.execute('SELECT page,snapshot FROM card_tariff_bindings').fetchone()
            previous = json.loads(previous); incoming = copy.deepcopy(previous); incoming['prices'] = ten['prices']
            page, snapshot = update.prepare_recovery(page, previous, incoming, applied_revision=8, snapshot_revision=10, price_source='card')
            recovery = copy.deepcopy(ten); recovery['event_id'] = str(uuid4())
            self.publisher(recovery, page, snapshot)
            db.execute('UPDATE card_tariff_bindings SET page=?,snapshot=?,state=?', (page, json.dumps(snapshot), json.dumps(update.recovery_receipt(10, ten['prices']))))
        self.assertIn(b'REVISION 10', self.http()[1])
        self.assert_grid(self.http()[1])
        nine = self.next_event(9)
        code, response = self.publish(nine)
        self.assertEqual(code, 409); self.assertEqual(response['recovery']['prices'], ten['prices'])
        self.assertEqual(self.publish(nine), (409, response))
        eleven = self.next_event(11)
        self.assertEqual(self.publish(eleven)[0], 200)
        self.assertEqual(self.publish(eleven)[0], 200)
        self.assertEqual(self.purges.count(eleven['event_id']), 1)
        status, body, _ = self.http()
        self.assertEqual(status, 200); self.assertIn(b'REVISION 11', body)
        self.assert_grid(body)
        self.assertIn('1–15 июня'.encode(), body); self.assertIn('16–30 июня'.encode(), body)

    def test_nul_and_malformed_json_are_controlled(self):
        for method in ('GET', 'HEAD'):
            status, _, headers = self.http('/%00/index.html', method=method)
            self.assertEqual(status, 404); self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.publish()[0], 200)
        pointer = self.publisher.root / 'current.json'
        payload = self.publisher.root / json.loads(pointer.read_text())['event_id'] / 'payload.json'
        for target in (pointer, payload):
            saved = target.read_bytes(); target.write_bytes(b'{')
            status, body, headers = self.http()
            self.assertEqual(status, 503); self.assertNotEqual(body, self.static_file.read_bytes())
            self.assertEqual(headers['Cache-Control'], 'no-store')
            target.write_bytes(saved)

    def test_large_and_nonregular_static_are_rejected(self):
        self.telegram.write_bytes(b'x' * 8_388_609)
        self.assertEqual(self.http('/hotels/telegram-control/')[0], 503)
        self.telegram.unlink(); os.mkfifo(self.telegram)
        started = time.monotonic()
        self.assertEqual(self.http('/hotels/telegram-control/')[0], 404)
        self.assertLess(time.monotonic() - started, 2)

    def test_alias_conflict_rejected(self):
        first = (self.hotel, self.slug, self.path, self.publisher)
        with self.assertRaises(ValueError):
            PublicCardReader(self.static_root, {self.url: first, self.url+'index.html': (self.hotel,self.slug,self.path,object())})


if __name__ == '__main__':
    unittest.main()
