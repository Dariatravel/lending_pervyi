import copy
import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.card_tariff_runtime import FilePublisher, ConnectionRouter
from scripts.card_tariff_receiver import Receiver
from scripts import card_tariff_update as update
from test_card_tariff_receiver import ReceiverTests

class RuntimeTests(ReceiverTests):
    def setUp(self):
        super().setUp()
        self.temp=tempfile.TemporaryDirectory(prefix='card-tariff-test-')
        self.root=Path(self.temp.name);self.path=self.root/'hotel.sqlite'
        with sqlite3.connect(self.path) as db:self.db.backup(db)
        self.purges=[]
        self.publisher=FilePublisher(self.root/'public',self.hotel,lambda e:self.purges.append(e['event_id']) or True)
        self.router=ConnectionRouter({self.hotel:(self.path,self.publisher)},self.secret,enabled=True,clock=self.receiver.clock)
    def tearDown(self):
        super().tearDown();self.temp.cleanup()
    def request_wsgi(self):
        body,headers=self.request();status=[]
        env={'REQUEST_METHOD':'POST','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body),'HTTP_X_CARD_TIMESTAMP':headers['X-Card-Timestamp'],'HTTP_X_CARD_SIGNATURE':headers['X-Card-Signature'],'HTTP_IDEMPOTENCY_KEY':headers['Idempotency-Key']}
        result=json.loads(b''.join(self.router.wsgi(env,lambda s,h:status.append(s))))
        return status[0],result
    def test_full_path_real_local_generation_and_repeat(self):
        self.assertEqual(self.request_wsgi()[0],'200 OK')
        pointer=self.publisher.root/'current.json';stamp=pointer.stat().st_mtime_ns
        self.assertIn('16–30 июня',self.publisher.read()['page'])
        self.assertEqual(self.request_wsgi()[0],'200 OK')
        self.assertEqual(pointer.stat().st_mtime_ns,stamp);self.assertEqual(len(self.purges),1)
        with sqlite3.connect(self.path) as db:
            state=json.loads(db.execute('SELECT state FROM card_tariff_bindings').fetchone()[0]);self.assertEqual(state['revision'],8)
    def test_crash_after_publication_before_database_commit(self):
        def interrupted(event,page,snapshot):
            self.publisher(event,page,snapshot)
            raise RuntimeError('synthetic crash')
        self.router.bindings[self.hotel]=(self.path,interrupted)
        self.assertEqual(self.request_wsgi()[0],'503 Service Unavailable')
        pointer=self.publisher.root/'current.json';stamp=pointer.stat().st_mtime_ns
        self.router.bindings[self.hotel]=(self.path,self.publisher)
        self.assertEqual(self.request_wsgi()[0],'200 OK')
        self.assertEqual(pointer.stat().st_mtime_ns,stamp);self.assertEqual(len(self.purges),1)
    def test_unconfirmed_purge_recovered_on_retry(self):
        self.publisher.purge=lambda event:False
        self.assertEqual(self.request_wsgi()[0],'503 Service Unavailable')
        self.publisher.purge=lambda event:True
        self.assertEqual(self.request_wsgi()[0],'200 OK')
    def test_scheduled_snapshot_recovery_and_old_event_not_acknowledged(self):
        self.assertEqual(self.request_wsgi()[0],'200 OK')
        with sqlite3.connect(self.path) as db:
            page,snapshot,state=db.execute('SELECT page,snapshot,state FROM card_tariff_bindings').fetchone()
            previous=json.loads(snapshot);incoming=copy.deepcopy(previous)
            incoming['prices']['description']='trusted full snapshot at revision 10'
            html,snap=update.prepare_recovery(page,previous,incoming,applied_revision=8,snapshot_revision=10,price_source='card')
            event=copy.deepcopy(self.event);event.update(revision=10,previous_revision=9,event_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',prices=incoming['prices'])
            self.publisher(event,html,snap)
            state=update.recovery_receipt(10,incoming['prices'])
            db.execute('UPDATE card_tariff_bindings SET page=?,snapshot=?,state=?',(html,json.dumps(snap),json.dumps(state)));db.commit()
        self.assertIn('revision 10',self.publisher.read()['page'])
        self.assertEqual(self.request_wsgi()[0],'409 Conflict')
        event.update(revision=11,previous_revision=10,event_id='bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb')
        self.assertEqual(self.router.handle(*self.request(event))[0],200)

    def test_concurrent_requests_get_independent_connections_and_one_publish(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=4) as workers:
            results=list(workers.map(lambda _: self.router.handle(*self.request()),range(4)))
        self.assertTrue(all(status==200 for status,body in results))
        self.assertEqual(len(self.purges),1)

    def test_control_telegram_and_existing_reservations_unchanged(self):
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE reservations(total INTEGER)');db.execute('INSERT INTO reservations VALUES(12345)')
            db.execute('CREATE TABLE applications(total INTEGER)');db.execute('INSERT INTO applications VALUES(23456)')
            before=db.execute('SELECT page,snapshot,state FROM card_tariff_bindings').fetchone()
            db.execute("UPDATE card_tariff_bindings SET source='telegram'");db.commit()
        self.assertEqual(self.request_wsgi()[0],'409 Conflict')
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT page,snapshot,state FROM card_tariff_bindings').fetchone(),before)
            self.assertEqual(db.execute('SELECT total FROM reservations').fetchone()[0],12345)
            self.assertEqual(db.execute('SELECT total FROM applications').fetchone()[0],23456)
            db.execute("UPDATE card_tariff_bindings SET source='card'");db.commit()
        self.assertEqual(self.request_wsgi()[0],'200 OK')
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute('SELECT total FROM reservations').fetchone()[0],12345)
            self.assertEqual(db.execute('SELECT total FROM applications').fetchone()[0],23456)


    def test_event_id_reuse_cannot_move_pointer(self):
        self.assertEqual(self.request_wsgi()[0],'200 OK')
        second=copy.deepcopy(self.event);second.update(revision=9,previous_revision=8,event_id='cccccccc-cccc-4ccc-8ccc-cccccccccccc')
        original=self.publisher.read()
        self.publisher(second,'newer page',original['snapshot'])
        pointer=(self.publisher.root/'current.json').read_bytes()
        forged=copy.deepcopy(self.event);forged.update(revision=10,previous_revision=9)
        with self.assertRaises(ValueError):self.publisher(forged,original['page'],original['snapshot'])
        self.assertEqual((self.publisher.root/'current.json').read_bytes(),pointer)
        self.assertEqual(self.publisher.read()['page'],'newer page')


    def test_retry_resynchronizes_existing_receipt_after_sync_error(self):
        from scripts import card_tariff_runtime as runtime
        original=runtime.atomic_json
        failed=[False]
        def fail_after_receipt(path,value):
            original(path,value)
            if path.name=='receipt.json' and not failed[0]:
                failed[0]=True
                raise OSError('synthetic directory fsync failure after visible receipt')
        with patch.object(runtime,'atomic_json',side_effect=fail_after_receipt):
            self.assertEqual(self.request_wsgi()[0],'503 Service Unavailable')
        real_fsync=runtime.os.fsync
        with patch.object(runtime.os,'fsync',wraps=real_fsync) as sync:
            self.assertEqual(self.request_wsgi()[0],'200 OK')
            self.assertGreaterEqual(sync.call_count,4)
        self.assertEqual(len(self.purges),1)


if __name__=='__main__':unittest.main()
