"""Потеря ID, канала и нового принятого объекта при согласованных счётчиках."""
import copy
import unittest
from pathlib import Path
from catalog_id_integrity import validate, EXCEPTIONS


def row(kind,channel,number,topic,slug):
    return dict(source_kind=kind,source_channel=channel,source_message_id=number,source_topic_id=topic,slug=slug,is_active=True)


def recount(data):
    active=[r for r in data['listings'] if r.get('is_active',True)]
    data.update(listings_total=len(active),listings_hotels=sum(r['source_kind']=='hotel' for r in active),listings_kvartira=sum(r['source_kind']=='kvartira' for r in active))
    return data


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.previous=recount({'listings':[
            row('hotel','abhazbooking',3143,None,'miraslava-mini-otel-3143'),
            row('kvartira','abhkvartira',1336,1335,'mira-dom-suhum-1345'),
            *[row(*key) for key in sorted(EXCEPTIONS)],
        ]})
        self.current=copy.deepcopy(self.previous)
        self.hidden=[]
    def validate(self):return validate(self.current,self.hidden,self.previous)
    def test_unchanged_passes(self):self.assertTrue(self.validate())
    def test_lost_id_recounted_rejected(self):
        self.current['listings'].pop(0);recount(self.current)
        with self.assertRaisesRegex(ValueError,'потеря ID'):self.validate()
    def test_channel_substitution_rejected(self):
        self.current['listings'][0]['source_channel']='other-channel'
        with self.assertRaisesRegex(ValueError,'потеря ID'):self.validate()
    def test_new_id_does_not_replace_old_id(self):
        self.current['listings'][0]['source_message_id']=999999
        with self.assertRaisesRegex(ValueError,'потеря ID'):self.validate()
    def test_added_in_previous_then_lost_recounted_rejected(self):
        added=row('hotel','abhazbooking',999999,None,'newly-accepted')
        self.previous['listings'].append(added);recount(self.previous)
        self.current['listings'].append(copy.deepcopy(added));recount(self.current)
        self.assertTrue(self.validate())
        self.current['listings'].pop();recount(self.current)
        with self.assertRaisesRegex(ValueError,'потеря ID'):self.validate()
    def test_legitimate_addition_passes(self):
        self.current['listings'].append(row('hotel','abhazbooking',999999,None,'new'));recount(self.current)
        self.assertTrue(self.validate())
    def test_explicit_hidings_pass(self):
        for listing in self.current['listings']:
            if tuple(listing.get(k) for k in ['source_kind','source_channel','source_message_id','source_topic_id','slug']) in EXCEPTIONS:
                listing['is_active']=False;self.hidden.append(listing['slug'])
        recount(self.current);self.assertTrue(self.validate())
    def test_hiding_each_requires_explicit_slug(self):
        for identity in EXCEPTIONS:
            with self.subTest(identity=identity):
                previous=recount({'listings':[row(*identity)]})
                current=copy.deepcopy(previous);current['listings'][0]['is_active']=False;recount(current)
                with self.assertRaisesRegex(ValueError,'потеря ID'):validate(current,[],previous)
                self.assertTrue(validate(current,[identity[-1]],previous))
    def test_exception_does_not_allow_other_channel_or_topic_or_id(self):
        for identity in EXCEPTIONS:
            for field in ['source_channel','source_message_id','source_topic_id']:
                with self.subTest(identity=identity,field=field):
                    previous=recount({'listings':[row(*identity)]})
                    previous['listings'][0][field]='other' if field=='source_channel' else 999999
                    current=recount({'listings':[]})
                    with self.assertRaisesRegex(ValueError,'потеря ID'):validate(current,[identity[-1]],previous)
    def test_hiding_list_cannot_remove_protected_ids(self):
        for slug in ['mira-dom-suhum-1345','miraslava-mini-otel-3143']:
            current=copy.deepcopy(self.current);current['listings']=[r for r in current['listings'] if r['slug']!=slug];recount(current)
            with self.assertRaisesRegex(ValueError,'потеря ID'):validate(current,[slug]+[i[-1] for i in EXCEPTIONS],self.previous)
    def test_exception_does_not_allow_deleting_history(self):
        for identity in EXCEPTIONS:
            previous=recount({'listings':[row(*identity)]})
            with self.assertRaisesRegex(ValueError,'потеря ID'):validate(recount({'listings':[]}),[identity[-1]],previous)
    def test_akirtava_hidden_but_akira_loss_rejected(self):
        target = row('kvartira','abhkvartira',923,484,'akirtava-kvartira-3k-suhum-931')
        control = row('kvartira','abhkvartira',1623,1622,'akira-2k-kvartira-1623')
        previous = recount({'listings': [target, control]})
        current = recount({'listings': [dict(target, is_active=False), control]})
        hidden = [target['slug']]
        self.assertTrue(validate(current, hidden, previous))
        current['listings'].pop()
        recount(current)
        with self.assertRaisesRegex(ValueError, 'потеря ID.*1623'):
            validate(current, hidden, previous)

    def test_wrong_counts_still_rejected(self):
        self.current['listings_total']+=1
        with self.assertRaisesRegex(ValueError,'счётчики'):self.validate()
    def test_duplicate_identity_rejected(self):
        self.current['listings'].append(copy.deepcopy(self.current['listings'][0]));recount(self.current)
        with self.assertRaisesRegex(ValueError,'Повтор'):self.validate()


def test_repeated_loss_does_not_become_baseline():
    import pytest
    from unittest.mock import Mock
    from catalog_id_integrity import ANCHOR, validate_history
    control = row('kvartira','abhkvartira',1623,1622,'akira-2k-kvartira-1623')
    added = row('hotel','abhazbooking',55555,None,'new')
    good = recount({'listings': [control, added]})
    broken = recount({'listings': [control]})
    git = Mock()
    git.snapshot.side_effect = {'broken': broken, 'good': good, ANCHOR: broken}.__getitem__
    git.parents.side_effect = {'broken': ['good'], 'good': [ANCHOR]}.__getitem__
    for previous in ('good', 'broken'):
        with pytest.raises(ValueError, match='потеря ID.*55555'):
            validate_history(broken, [], git, previous)
    assert validate_history(good, [], git, 'broken')


if __name__=='__main__':unittest.main()
