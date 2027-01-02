import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import card_tariff_update as update

class CardTariffUpdateTests(unittest.TestCase):
    def test_periods_and_other_fields_are_preserved(self):
        old = {'slug':'test','prices':{'description':'old','groups':[]},'booking':{'total':5000},'summary':'old'}
        new = copy.deepcopy(old)
        new['prices']={'description':'new','groups':[{'title':'Номер','note':'','mode':'rows','freeText':'','rows':[{'amount':'4000','period':'1–15 июня','note':''},{'amount':'5000','period':'16–30 июня','note':''}]}]}
        new['summary']='should not publish'
        before=copy.deepcopy(old)
        page='<header>same</header><section id="prices">old</section><footer>same</footer>'
        with patch.dict(update.HOTELS_BY_SLUG, {'test':'id'}), patch.object(update,'validate'):
            html,snapshot=update.prepare_update(page,old,new,expected_previous_prices=old['prices'],price_source='card')
        self.assertIn('1–15 июня',html);self.assertIn('16–30 июня',html)
        self.assertTrue(html.startswith('<header>same</header>'));self.assertTrue(html.endswith('<footer>same</footer>'))
        self.assertEqual(snapshot['summary'],'old');self.assertEqual(snapshot['booking']['total'],5000)
        self.assertEqual(old,before);self.assertEqual(snapshot['prices'],new['prices'])

    def test_other_source_and_stale_event_rejected(self):
        with self.assertRaises(ValueError):update.prepare_update('',{'slug':'telegram','prices':{}},{},expected_previous_prices={},price_source='card')
        with patch.dict(update.HOTELS_BY_SLUG, {'test':'id'}):
            with self.assertRaises(ValueError):update.prepare_update('',{'slug':'test','prices':None},{},expected_previous_prices=None,price_source='card')
            with self.assertRaises(ValueError):update.prepare_update('',{'slug':'test','prices':{'description':'new'}},{},expected_previous_prices={'description':'old'},price_source='card')


class CardTariffEventTests(unittest.TestCase):
    def event(self, revision=8):
        return {'schema_version':1,'type':'hotel.card_tariffs.saved',
                'event_id':'11111111-1111-4111-8111-111111111111',
                'hotel_id':'test-hotel','slug':'synthetic','source':'card',
                'previous_revision':revision-1,'revision':revision,
                'saved_at':'2026-12-23T09:00:00Z','prices':{'description':'test','groups':[]}}

    def test_receive_repeat_order_gap(self):
        event=self.event();state={'revision':7,'price_source':'card'}
        decide=lambda e,s:update.event_decision(e,s,hotel_id='test-hotel',slug='synthetic')
        self.assertEqual(decide(event,state),'apply')
        accepted={'price_source':'card','revision':8,'event_id':event['event_id'],'prices':copy.deepcopy(event['prices'])}
        self.assertEqual(decide(event,accepted),'duplicate')
        self.assertEqual(decide(self.event(7),accepted),'stale')
        self.assertEqual(decide(self.event(10),accepted),'reconcile')
        changed=copy.deepcopy(event);changed['prices']['description']='different'
        with self.assertRaises(ValueError):decide(changed,accepted)
        self.assertEqual(state,{'revision':7,'price_source':'card'})

    def test_other_source_binding_and_extra_fields(self):
        for field,value in [('source','telegram'),('hotel_id','other'),('slug','other'),('revision',True)]:
            event=self.event();event[field]=value
            with self.assertRaises(ValueError):update.event_decision(event,{'revision':7,'price_source':'card'},hotel_id='test-hotel',slug='synthetic')
        event=self.event();event['bookings']=[]
        with self.assertRaises(ValueError):update.event_decision(event,{'revision':7,'price_source':'card'},hotel_id='test-hotel',slug='synthetic')


class CardTariffRecoveryTests(unittest.TestCase):
    def test_schedule_recovers_gap_without_other_fields(self):
        previous={'slug':'test','prices':{'description':'old','groups':[]},'application_total':6000}
        incoming=copy.deepcopy(previous);incoming['prices']['description']='new complete snapshot'
        page='<section id="prices">old</section><aside>unchanged</aside>'
        with patch.dict(update.HOTELS_BY_SLUG, {'test':'id'}), patch.object(update,'validate'):
            html,snapshot=update.prepare_recovery(page,previous,incoming,applied_revision=8,snapshot_revision=10,price_source='card')
            self.assertIn('new complete snapshot',html)
            self.assertTrue(html.endswith('<aside>unchanged</aside>'))
            self.assertEqual(snapshot['application_total'],6000)
            self.assertEqual(previous['prices']['description'],'old')
            with self.assertRaises(ValueError):update.prepare_recovery(page,previous,incoming,applied_revision=10,snapshot_revision=8,price_source='card')


class RealValidationTests(unittest.TestCase):
    def inputs(self):
        from public_guest_layout import PUBLIC_CONDITIONS
        previous = {'hotel_id':'test-hotel','slug':'synthetic',
                    'guest_title':None,'guest_address':None,'guest_description':None,'guest_nearby':None,'guest_summary':None,'guest_highlights':None,
                    'conditions':dict.fromkeys((*PUBLIC_CONDITIONS,'Уборка')), 'media':[], 'groups':[],
                    'prices':{'description':'old','groups':[]}}
        event = CardTariffEventTests().event()
        event['prices']={'description':'new','groups':[{'title':'Номер','note':'','mode':'rows','freeText':'',
            'rows':[{'amount':'4000','period':'1–15 июня','note':''},
                    {'amount':'5000','period':'16–30 июня','note':''}]}]}
        state={'revision':7,'price_source':'card','prices':copy.deepcopy(previous['prices'])}
        return previous,event,state

    def test_full_envelope_without_mocked_validator(self):
        previous,event,state=self.inputs()
        page='<main><section id="prices">old</section><aside>unchanged</aside></main>'
        with patch.dict(update.HOTELS_BY_SLUG, {'synthetic':'test-hotel'}):
            result=update.prepare_event(page,previous,event,state)
            self.assertEqual(result['decision'],'apply')
            self.assertIn('1–15 июня',result['page']);self.assertIn('16–30 июня',result['page'])
            self.assertIn('<aside>unchanged</aside>',result['page'])
            self.assertEqual(update.event_decision(event,result['state'],hotel_id='test-hotel',slug='synthetic'),'duplicate')
            for source in ['telegram',None]:
                with self.assertRaises(ValueError):
                    update.prepare_update(page,previous,previous,expected_previous_prices=previous['prices'],price_source=source)
            event['prices']['groups'][0]['mode']='text'
            with self.assertRaises(ValueError):update.prepare_event(page,previous,event,state)
            event['prices']['groups'][0]['freeText']='4000₽ - 1–15 июня'
            with self.assertRaises(ValueError):update.prepare_event(page,previous,event,state)
            event['prices']['groups'][0]['freeText']='4000₽ - 1–15 июня\n5000₽ - 16–30 июня'
            self.assertIn('16–30 июня',update.prepare_event(page,previous,event,state)['page'])
            with self.assertRaises(ValueError):
                update.prepare_event('<section data-id="prices">do not remove</section>',previous,event,state)


    def test_repeat_after_schedule_recovery(self):
        previous,event,state=self.inputs()
        event['revision']=10;event['previous_revision']=9
        receipt=update.recovery_receipt(10,event['prices'])
        self.assertEqual(update.event_decision(event,receipt,hotel_id='test-hotel',slug='synthetic'),'duplicate')
        event['prices']['description']='conflict'
        with self.assertRaises(ValueError):update.event_decision(event,receipt,hotel_id='test-hotel',slug='synthetic')

if __name__=='__main__':
    unittest.main()
