"""Реальные SQLite/FilePublisher/WSGI на синтетических данных; без сети."""
import copy
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_card_tariff_receiver as fixture
from scripts import card_tariff_update as update
from scripts.card_tariff_runtime import FilePublisher, ConnectionRouter, atomic_json



class RecoveryProofTests(unittest.TestCase):
    request = fixture.ReceiverTests.request

    def setUp(self):
        fixture.ReceiverTests.setUp(self)
        self.temp = tempfile.TemporaryDirectory(prefix='recovery-proof-')
        self.root = Path(self.temp.name)
        self.path = self.root / 'hotel.sqlite'
        self.generation = str(uuid4())
        with sqlite3.connect(self.path) as db:
            self.db.backup(db)
            db.execute('CREATE TABLE reservations(total INTEGER)')
            db.execute('INSERT INTO reservations VALUES(111)')
            db.execute('CREATE TABLE applications(total INTEGER)')
            db.execute('INSERT INTO applications VALUES(222)')
        self.purges = []
        self.publisher = FilePublisher(self.root / 'public', self.hotel, lambda e: self.purges.append(e['event_id']) or True)
        self.router = self.make_router()
        self.assertEqual(self.call(self.event)[0], 200)  # 7 -> 8
        self.nine = self.next_event(9)
        self.ten = self.next_event(10)

    def tearDown(self):
        self.temp.cleanup()
        fixture.ReceiverTests.tearDown(self)

    def make_router(self):
        return ConnectionRouter({self.hotel: (self.path, self.publisher)}, self.secret, enabled=True, clock=self.receiver.clock)

    def next_event(self, revision):
        event = copy.deepcopy(self.event)
        event.update(event_id=str(uuid4()), previous_revision=revision - 1, revision=revision)
        event['prices']['description'] = f'Синтетическая версия {revision}'
        return event

    def call(self, event):
        body, headers = self.request(event)
        statuses = []
        env = {'REQUEST_METHOD': 'POST', 'CONTENT_LENGTH': str(len(body)), 'wsgi.input': io.BytesIO(body),
               'HTTP_X_CARD_TIMESTAMP': headers['X-Card-Timestamp'], 'HTTP_X_CARD_SIGNATURE': headers['X-Card-Signature'],
               'HTTP_IDEMPOTENCY_KEY': headers['Idempotency-Key']}
        value = json.loads(b''.join(self.router.wsgi(env, lambda s, h: statuses.append(s))))
        return int(statuses[0].split()[0]), value

    def recover(self):
        with sqlite3.connect(self.path) as db:
            page, previous = db.execute('SELECT page,snapshot FROM card_tariff_bindings').fetchone()
            previous = json.loads(previous)
            incoming = copy.deepcopy(previous)
            incoming['prices'] = copy.deepcopy(self.ten['prices'])
            html, snapshot = update.prepare_recovery(page, previous, incoming,
                applied_revision=8, snapshot_revision=10, price_source='card')
            recovery = copy.deepcopy(self.ten)
            recovery['event_id'] = str(uuid4())  # Публикация снимка, не публикация события 10.
            self.publisher(recovery, html, snapshot)
            db.execute('UPDATE card_tariff_bindings SET page=?,snapshot=?,state=?',
                (html, json.dumps(snapshot), json.dumps(update.recovery_receipt(10, self.ten['prices']))))

    def test_recovery_repeat_nine_then_eleven_once_and_restart(self):
        self.recover()
        before = (self.publisher.root / 'current.json').stat().st_mtime_ns
        status, result = self.call(self.nine)
        self.assertEqual(status, 409)
        self.assertEqual(result, {'published': False, 'error': 'stale', 'event_id': self.nine['event_id'],
            'recovery': {'hotel_id': self.hotel, 'slug': self.slug, 'price_source': 'card',
                         'revision': 10, 'prices': self.ten['prices']}})
        self.router = self.make_router()
        self.assertEqual(self.call(self.nine), (409, result))
        self.assertEqual(self.call(self.nine), (409, result))
        self.assertEqual((self.publisher.root / 'current.json').stat().st_mtime_ns, before)
        eleven = self.next_event(11)
        self.assertEqual(self.call(eleven)[0], 200)
        self.assertEqual(self.call(eleven)[0], 200)
        self.assertEqual(self.purges.count(eleven['event_id']), 1)
        self.assertNotIn('recovery', self.call(self.nine)[1])
        self.assertEqual(len(self.purges), 3)  # 8, recovery 10, 11.
        with sqlite3.connect(self.path) as db:
            self.assertEqual(json.loads(db.execute('SELECT state FROM card_tariff_bindings').fetchone()[0])['revision'], 11)
            self.assertEqual(db.execute('SELECT total FROM reservations').fetchone()[0], 111)
            self.assertEqual(db.execute('SELECT total FROM applications').fetchone()[0], 222)

    def test_no_ack_from_sqlite_alone_or_unconfirmed_purge(self):
        self.assertEqual(self.call(self.ten)[0], 409)  # Разрыв не запускает публикацию.
        self.assertNotIn('recovery', self.call(self.ten)[1])
        self.recover()
        pointer = json.loads((self.publisher.root / 'current.json').read_text())
        (self.publisher.root / pointer['event_id'] / 'receipt.json').unlink()
        self.assertEqual(self.call(self.nine)[0], 409)
        self.assertNotIn('recovery', self.call(self.nine)[1])

    def test_mismatch_object_source_and_binding(self):
        self.recover()
        for key, value in [('hotel_id', str(uuid4())), ('slug', 'other'), ('source', 'telegram')]:
            request = copy.deepcopy(self.nine)
            request[key] = value
            with self.subTest(key=key):
                code, body = self.call(request)
                self.assertNotEqual(code, 200)
                self.assertNotIn('recovery', body)
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE card_tariff_bindings SET source='telegram'")
        self.assertNotIn('recovery', self.call(self.nine)[1])

    def test_sqlite_revision_content_and_reconciled_mismatch(self):
        self.recover()
        with sqlite3.connect(self.path) as db:
            original = db.execute('SELECT page,snapshot,state FROM card_tariff_bindings').fetchone()
        for kind in ('revision', 'state_prices', 'snapshot_prices', 'html', 'not_reconciled', 'price_source'):
            page, snap, state = original[0], json.loads(original[1]), json.loads(original[2])
            if kind == 'revision': state['revision'] = 11
            if kind == 'state_prices': state['prices'] = {'description': 'wrong', 'groups': []}
            if kind == 'snapshot_prices': snap['prices'] = {'description': 'wrong', 'groups': []}
            if kind == 'html': page += '<div>wrong</div>'
            if kind == 'not_reconciled': state['reconciled'] = False
            if kind == 'price_source': state['price_source'] = 'telegram'
            with sqlite3.connect(self.path) as db:
                db.execute('UPDATE card_tariff_bindings SET page=?,snapshot=?,state=?', (page, json.dumps(snap), json.dumps(state)))
            with self.subTest(kind=kind):
                self.assertNotIn('recovery', self.call(self.nine)[1])
        with sqlite3.connect(self.path) as db:
            db.execute('UPDATE card_tariff_bindings SET page=?,snapshot=?,state=?', original)
        self.assertIn('recovery', self.call(self.nine)[1])

    def test_false_reconciled_duplicate_is_not_published_ack(self):
        self.recover()
        status, response = self.call(self.ten)
        self.assertEqual(status, 409)
        self.assertIs(response['published'], False)
        self.assertNotIn('recovery', response)

    def test_bad_snapshot_bytes_or_page_not_confirmed(self):
        self.recover()
        pointer = json.loads((self.publisher.root / 'current.json').read_text())
        payload = self.publisher.root / pointer['event_id'] / 'payload.json'
        old = payload.read_bytes()
        damaged = json.loads(old)
        damaged['page'] = '<section id="prices">wrong</section>'
        atomic_json(payload, damaged)
        self.assertNotIn('recovery', self.call(self.nine)[1])
        payload.write_bytes(old)
        self.assertIn('recovery', self.call(self.nine)[1])

    def test_bad_receipt_manifest_or_pointer_not_confirmed(self):
        self.recover()
        pointer = self.publisher.root / 'current.json'
        manifest = json.loads(pointer.read_text())
        generation = self.publisher.root / manifest['event_id']
        for file, key, value in [(generation / 'receipt.json', 'cache_purged', False),
                                  (generation / 'manifest.json', 'revision', 11),
                                  (pointer, 'hotel_id', str(uuid4()))]:
            before = file.read_bytes()
            changed = json.loads(before)
            changed[key] = value
            atomic_json(file, changed)
            with self.subTest(file=file.name):
                self.assertNotIn('recovery', self.call(self.nine)[1])
            file.write_bytes(before)
        self.assertIn('recovery', self.call(self.nine)[1])

    def test_disabled_or_unverified_publisher_no_recovery(self):
        self.recover()
        self.router.enabled = False
        self.assertEqual(self.call(self.nine)[0], 503)
        self.router.enabled = True
        self.router.bindings[self.hotel] = (self.path, lambda *args: {'published': True})
        self.assertNotIn('recovery', self.call(self.nine)[1])

    def test_recovery_read_never_calls_publisher_or_purge(self):
        self.recover()
        count = len(self.purges)
        with patch.object(FilePublisher, '__call__', side_effect=AssertionError('no publish')):
            for _ in range(3):
                self.assertIn('recovery', self.call(self.nine)[1])
        self.assertEqual(len(self.purges), count)


if __name__ == '__main__':
    unittest.main()
