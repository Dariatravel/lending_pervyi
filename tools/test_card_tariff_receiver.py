import copy
import hashlib
import hmac
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.card_tariff_receiver import Receiver, HotelReceiverRouter, verified_event
from scripts import card_tariff_update as update
from scripts.public_guest_layout import PUBLIC_CONDITIONS

class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.sample=json.loads((Path(__file__).parent/'fixtures/card-tariff-server-sample.json').read_text())
        self.secret=b'fixture-only-not-secret-1234567890'
        self.event=json.loads(self.sample['body'])
        self.hotel=self.event['hotel_id'];self.slug=self.event['slug'];self.calls=[]
        self.db=sqlite3.connect(':memory:')
        self.db.execute('CREATE TABLE card_tariff_bindings(hotel_id TEXT PRIMARY KEY,slug TEXT,source TEXT,page TEXT,snapshot TEXT,state TEXT)')
        previous={'hotel_id':self.hotel,'slug':self.slug,'guest_title':None,'guest_address':None,'guest_description':None,'guest_nearby':None,'guest_summary':None,'guest_highlights':None,
                  'conditions':dict.fromkeys((*PUBLIC_CONDITIONS,'Уборка')),'media':[],'groups':[],'prices':{'description':'old','groups':[]}}
        state={'revision':7,'price_source':'card','prices':previous['prices']}
        self.db.execute('INSERT INTO card_tariff_bindings VALUES(?,?,?,?,?,?)',(self.hotel,self.slug,'card','<section id="prices">old</section><aside>keep</aside>',json.dumps(previous),json.dumps(state)));self.db.commit()
        self.binding=patch.dict(update.HOTELS_BY_SLUG,{self.slug:self.hotel});self.binding.start()
        def publisher(event,page,snapshot):
            self.calls.append((event['event_id'],page,snapshot))
            return {**Receiver.ack(event),'cache_purged':True}
        self.receiver=Receiver(self.db,self.secret,publisher,enabled=True,clock=lambda:int(self.sample['timestamp']))
    def tearDown(self):self.binding.stop();self.db.close()
    def request(self,event=None):
        body=(self.sample['body'] if event is None else json.dumps(event)).encode()
        stamp=self.sample['timestamp']
        headers={'X-Card-Timestamp':stamp,'X-Card-Signature':'sha256='+hmac.new(self.secret,stamp.encode()+b'.'+body,hashlib.sha256).hexdigest(),'Idempotency-Key':(event or self.event)['event_id']}
        return body,headers
    def test_exact_server_fixture(self):
        b,h=self.request();h['X-Card-Signature']=self.sample['signature']
        self.assertEqual(verified_event(b,h,self.secret,int(h['X-Card-Timestamp'])),self.event)
    def test_receive_ack_repeat_and_periods(self):
        b,h=self.request();code,ack=self.receiver.handle(b,h)
        self.assertEqual(code,200);self.assertEqual(ack,Receiver.ack(self.event))
        self.assertIn('1–15 июня',self.calls[0][1]);self.assertIn('16–30 июня',self.calls[0][1]);self.assertIn('<aside>keep</aside>',self.calls[0][1])
        self.assertEqual(self.receiver.handle(b,h),(200,ack));self.assertEqual(len(self.calls),1)
    def test_disabled_bad_signature_expiry_and_binding(self):
        b,h=self.request();self.receiver.enabled=False;self.assertEqual(self.receiver.handle(b,h)[0],503);self.receiver.enabled=True
        bad=dict(h);bad['X-Card-Signature']='sha256=wrong';self.assertEqual(self.receiver.handle(b,bad)[0],401)
        self.receiver.clock=lambda:int(self.sample['timestamp'])+301;self.assertEqual(self.receiver.handle(b,h)[0],401)
        self.receiver.clock=lambda:int(self.sample['timestamp']);self.db.execute("UPDATE card_tariff_bindings SET source='telegram'");self.db.commit()
        self.assertEqual(self.receiver.handle(b,h)[0],409);self.assertEqual(self.calls,[])
    def test_gap_old_and_conflict(self):
        self.receiver.handle(*self.request())
        for revision in [7,10]:
            e=copy.deepcopy(self.event);e['revision']=revision;e['previous_revision']=revision-1
            self.assertEqual(self.receiver.handle(*self.request(e))[0],409)
        e=copy.deepcopy(self.event);e['prices']['description']='conflict';self.assertEqual(self.receiver.handle(*self.request(e))[0],409)
        self.assertEqual(len(self.calls),1)
    def test_unconfirmed_publish_never_acknowledged(self):
        self.receiver.publisher=lambda *args: {'published':True}
        self.assertFalse(self.receiver.handle(*self.request())[1]['published'])
        state=json.loads(self.db.execute('SELECT state FROM card_tariff_bindings').fetchone()[0]);self.assertEqual(state['revision'],7)
    def test_wsgi_post(self):
        body,headers=self.request();statuses=[]
        env={'REQUEST_METHOD':'POST','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body),'HTTP_X_CARD_TIMESTAMP':headers['X-Card-Timestamp'],'HTTP_X_CARD_SIGNATURE':headers['X-Card-Signature'],'HTTP_IDEMPOTENCY_KEY':headers['Idempotency-Key']}
        response=b''.join(self.receiver.wsgi(env,lambda status,headers:statuses.append(status)))
        self.assertEqual(statuses,['200 OK']);self.assertTrue(json.loads(response)['published'])

    def test_other_hotel_storage_not_blocked_by_publisher(self):
        other=sqlite3.connect(':memory:')
        try:
            self.db.backup(other)
            second=Receiver(other,self.secret,lambda e,p,s:{**Receiver.ack(e),'cache_purged':True},enabled=True,clock=self.receiver.clock)
            def first_publisher(event,page,snapshot):
                self.assertEqual(second.handle(*self.request())[0],200)
                return {**Receiver.ack(event),'cache_purged':True}
            self.receiver.publisher=first_publisher
            self.assertEqual(self.receiver.handle(*self.request())[0],200)
        finally:
            other.close()


    def test_router_requires_registered_hotel(self):
        router=HotelReceiverRouter({self.hotel:self.receiver},self.secret,enabled=True,clock=self.receiver.clock)
        self.assertEqual(router.handle(*self.request())[0],200)
        event=copy.deepcopy(self.event);event['hotel_id']='unregistered'
        self.assertEqual(router.handle(*self.request(event))[0],409)
        self.assertEqual(len(self.calls),1)

    def test_shared_database_topology_rejected(self):
        self.db.execute('INSERT INTO card_tariff_bindings SELECT ?,slug,source,page,snapshot,state FROM card_tariff_bindings',('another',));self.db.commit()
        status,body=self.receiver.handle(*self.request())
        self.assertEqual(status,503);self.assertFalse(body['published']);self.assertEqual(self.calls,[])


if __name__=='__main__':unittest.main()
