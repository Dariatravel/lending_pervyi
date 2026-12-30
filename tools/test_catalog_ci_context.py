"""Изолированный CI: shallow, точный fetch, события и устаревшие эталоны."""
import copy
import hashlib
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import catalog_ci_context as ci
from catalog_id_integrity import validate

BEFORE='1'*40
HEAD='2'*40
PRHEAD='3'*40
OLD='4'*40
MIDDLE='5'*40
REPO={'full_name':ci.REPOSITORY}


def counted(rows):
    active=[r for r in rows if r.get('is_active',True)]
    return dict(listings=rows,listings_total=len(active),listings_hotels=sum(r['source_kind']=='hotel' for r in active),listings_kvartira=sum(r['source_kind']=='kvartira' for r in active))


def row(number=3143,channel='abhazbooking',kind='hotel',slug='miraslava-mini-otel-3143',topic=None):
    return dict(source_kind=kind,source_channel=channel,source_message_id=number,source_topic_id=topic,slug=slug,is_active=True)


class FakeGit(ci.Git):
    """Имитирует транспорт Git, сохраняя настоящий код fetch/blob/context."""
    def __init__(self, kind='pull_request', history=False):
        self.current=HEAD
        self.calls=[]
        self.available={HEAD,BEFORE,OLD,MIDDLE} if history else {HEAD}
        self.parents_map={HEAD:[BEFORE,PRHEAD] if kind=='pull_request' else [BEFORE],BEFORE:[OLD],OLD:[],MIDDLE:[BEFORE]}
        self.refs={ci.ACCEPTED_REF:BEFORE,'refs/pull/58/head':PRHEAD,'refs/pull/58/merge':HEAD,'refs/heads/fix/pr58':HEAD}
        self.snapshots={v:counted([row()]) for v in self.parents_map}
        self.fail_fetch=False
        self.fail_hash=False
        self.race=False
        self.lookups=0
    def run(self,*args,data=None):
        self.calls.append(args)
        if args==('remote','get-url','origin'):return ('https://github.com/'+ci.REPOSITORY+'.git\n').encode()
        if args==('rev-parse','HEAD'):return (self.current+'\n').encode()
        if args[:1]==('ls-remote',):
            ref=args[-1];value=self.refs.get(ref)
            if not value:raise ValueError('Нет remote ref')
            self.lookups+=1
            if self.race and self.lookups>3:value=OLD
            return f'{value}\t{ref}\n'.encode()
        if args[:1]==('fetch',):
            if self.fail_fetch:raise ValueError('Fetch недоступен')
            if args[:4]!=('fetch','--no-tags','--depth=1','origin') or args[-1] not in self.snapshots:raise AssertionError(args)
            self.available.add(args[-1]);return b''
        if args[:2]==('cat-file','-t'):
            if args[-1] not in self.available:raise ValueError('Нет Gitobject')
            return b'commit\n'
        if args[:2]==('cat-file','commit'):
            if args[-1] not in self.available:raise ValueError('Нет родительского Gitobject')
            return ('tree '+'a'*40+'\n'+''.join('parent '+p+'\n' for p in self.parents_map[args[-1]])+'\nfixture').encode()
        if args[:1]==('rev-parse',) and ':data/catalog-snapshot.json' in args[-1]:
            value=args[-1].split(':')[0]
            if value not in self.available:raise ValueError('Нет снимка')
            raw=json.dumps(self.snapshots[value],sort_keys=True).encode()
            digest=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
            self.blob=(digest,raw);return (digest+'\n').encode()
        if args[:2]==('cat-file','blob'):
            if args[-1]!=self.blob[0]:raise AssertionError(args)
            return self.blob[1]
        if args==('hash-object','--stdin'):
            digest=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
            return (('0'*40 if self.fail_hash else digest)+'\n').encode()
        raise AssertionError(args)


def scenario(kind='pull_request'):
    git=FakeGit(kind)
    env=dict(GITHUB_REPOSITORY=ci.REPOSITORY,GITHUB_SHA=HEAD,GITHUB_REF='refs/pull/58/merge')
    event={'repository':copy.deepcopy(REPO)}
    if kind=='pull_request':
        event.update(number=58,pull_request={'base':{'repo':REPO,'ref':'main','sha':BEFORE},'head':{'sha':PRHEAD}})
    elif kind=='push':
        env['GITHUB_REF']=ci.ACCEPTED_REF;git.refs[ci.ACCEPTED_REF]=HEAD
        event.update(ref=ci.ACCEPTED_REF,before=BEFORE,after=HEAD,deleted=False,forced=False,created=False,commits=[{'id':HEAD}],head_commit={'id':HEAD})
    else:
        env['GITHUB_REF']='refs/heads/fix/pr58'
    return git,env,event


class ContextTests(unittest.TestCase):
    def test_pr_shallow_fetch_exact_then_read_without_fetch(self):
        git,env,event=scenario()
        with self.assertRaisesRegex(ValueError,'Gitobject'):ci.context('pull_request',event,env,git)
        proof=ci.context('pull_request',event,env,git,prepare=True)
        self.assertEqual(proof['previous'],BEFORE)
        self.assertEqual([c for c in git.calls if c[0]=='fetch'],[('fetch','--no-tags','--depth=1','origin',BEFORE)])
        self.assertEqual(ci.context('pull_request',event,env,git),proof)
    def test_push_shallow_uses_before(self):
        git,env,event=scenario('push')
        self.assertEqual(ci.context('push',event,env,git,prepare=True)['previous'],BEFORE)
    def test_multicommit_push_fetches_intermediate(self):
        git,env,event=scenario('push');git.parents_map[HEAD]=[MIDDLE]
        event['commits']=[{'id':MIDDLE},{'id':HEAD}]
        self.assertEqual(ci.context('push',event,env,git,prepare=True)['previous'],BEFORE)
        self.assertIn(('fetch','--no-tags','--depth=1','origin',MIDDLE),git.calls)
    def test_push_stale_before_ancestor_rejected(self):
        git,env,event=scenario('push');event['before']=OLD
        with self.assertRaisesRegex(ValueError,'Подменён before'):ci.context('push',event,env,git,prepare=True)
    def test_manual_branch_uses_latest_accepted_main(self):
        git,env,event=scenario('workflow_dispatch')
        self.assertEqual(ci.context('workflow_dispatch',event,env,git,prepare=True)['previous'],BEFORE)
    def test_manual_main_reads_previous_not_current(self):
        git,env,event=scenario('workflow_dispatch');env['GITHUB_REF']=ci.ACCEPTED_REF;git.refs[ci.ACCEPTED_REF]=HEAD
        self.assertEqual(ci.context('workflow_dispatch',event,env,git,prepare=True)['previous'],BEFORE)
    def test_manual_input_cannot_override_previous(self):
        git,env,event=scenario('workflow_dispatch');event['inputs']={'CATALOG_PREVIOUS_ACCEPTED_SHA':OLD,'base_sha':HEAD}
        self.assertEqual(ci.context('workflow_dispatch',event,env,git,prepare=True)['previous'],BEFORE)
    def test_old_env_override_rejected_for_all_events(self):
        for kind in ['pull_request','push','workflow_dispatch']:
            git,env,event=scenario(kind);env['CATALOG_PREVIOUS_ACCEPTED_SHA']=OLD
            with self.subTest(event=kind),self.assertRaisesRegex(ValueError,'Произвольный'):ci.context(kind,event,env,git,prepare=True)
    def test_old_pr_metadata_cannot_select_old_snapshot(self):
        git,env,event=scenario();git.available.add(OLD);event['pull_request']['base']['sha']=OLD
        proof=ci.context('pull_request',event,env,git,prepare=True)
        self.assertEqual(proof['previous'], BEFORE)
        git.parents_map[HEAD]=[OLD,PRHEAD]
        with self.assertRaisesRegex(ValueError,'Merge commit'):
            ci.context('pull_request',event,env,git,prepare=True)
    def test_changed_pr_head_rejected(self):
        git,env,event=scenario();git.refs['refs/pull/58/head']=OLD
        with self.assertRaisesRegex(ValueError,'Merge commit'):
            ci.context('pull_request',event,env,git,prepare=True)
    def test_pr_merge_ref_stale_rejected(self):
        git,env,event=scenario();git.refs[env['GITHUB_REF']]=OLD
        with self.assertRaisesRegex(ValueError,'Устаревшее'):ci.context('pull_request',event,env,git,prepare=True)
    def test_pr_wrong_parent_rejected(self):
        git,env,event=scenario();git.parents_map[HEAD]=[OLD,PRHEAD]
        with self.assertRaisesRegex(ValueError,'Merge commit'):ci.context('pull_request',event,env,git,prepare=True)
    def test_checkout_sha_substitution_rejected(self):
        git,env,event=scenario();git.current=OLD
        with self.assertRaisesRegex(ValueError,'Checkout'):ci.context('pull_request',event,env,git,prepare=True)
    def test_push_after_substitution_rejected(self):
        git,env,event=scenario('push');event['after']=OLD
        with self.assertRaisesRegex(ValueError,'Устаревшее'):ci.context('push',event,env,git,prepare=True)
    def test_push_current_as_before_rejected(self):
        git,env,event=scenario('push');event['before']=HEAD
        with self.assertRaises(ValueError):ci.context('push',event,env,git,prepare=True)
    def test_push_forced_deleted_created_rejected(self):
        for flag in ['forced','deleted','created']:
            git,env,event=scenario('push');event[flag]=True
            with self.subTest(flag=flag),self.assertRaisesRegex(ValueError,'push'):ci.context('push',event,env,git,prepare=True)
    def test_push_to_unaccepted_branch_rejected(self):
        git,env,event=scenario('push');env['GITHUB_REF']='refs/heads/fix/pr58';event['ref']=env['GITHUB_REF']
        with self.assertRaisesRegex(ValueError,'push'):ci.context('push',event,env,git,prepare=True)
    def test_stale_manual_ref_rejected(self):
        git,env,event=scenario('workflow_dispatch');git.refs[env['GITHUB_REF']]=OLD
        with self.assertRaisesRegex(ValueError,'Устаревший'):ci.context('workflow_dispatch',event,env,git,prepare=True)
    def test_manual_branch_not_based_on_current_main_rejected(self):
        git,env,event=scenario('workflow_dispatch');git.parents_map[HEAD]=[OLD]
        with self.assertRaisesRegex(ValueError,'цепочке'):ci.context('workflow_dispatch',event,env,git,prepare=True)
    def test_fetch_failure_is_not_fallback_to_current(self):
        git,env,event=scenario();git.fail_fetch=True
        with self.assertRaisesRegex(ValueError,'Fetch'):ci.context('pull_request',event,env,git,prepare=True)
    def test_race_remote_tip_changed_after_fetch(self):
        git,env,event=scenario();git.race=True
        with self.assertRaisesRegex(ValueError,'изменилась'):ci.context('pull_request',event,env,git,prepare=True)
    def test_wrong_repository_rejected(self):
        git,env,event=scenario();event['repository']={'full_name':'someone/other'}
        with self.assertRaisesRegex(ValueError,'репозитория'):ci.context('pull_request',event,env,git,prepare=True)
    def test_no_event_no_arbitrary_sha_fallback(self):
        with patch.dict(os.environ,{},clear=True),self.assertRaisesRegex(ValueError,'контекст'):ci.load_previous()
    def test_unknown_event_rejected(self):
        git,env,event=scenario()
        with self.assertRaisesRegex(ValueError,'Не поддерживается'):ci.context('schedule',event,env,git,prepare=True)
    def test_blob_hash_mismatch(self):
        git,env,event=scenario();ci.context('pull_request',event,env,git,prepare=True);git.fail_hash=True
        with self.assertRaisesRegex(ValueError,'хеш'):git.snapshot(BEFORE)
    def test_real_loader_from_event_file_then_integrity(self):
        git,env,event=scenario()
        with TemporaryDirectory() as folder:
            path=Path(folder)/'event.json';path.write_text(json.dumps(event));env.update(GITHUB_EVENT_NAME='pull_request',GITHUB_EVENT_PATH=str(path))
            with patch.dict(os.environ,env,clear=True),patch.object(ci,'Git',return_value=git):
                ci.load_context(prepare=True,git=git)
                previous=ci.load_previous()
                current=copy.deepcopy(git.snapshots[HEAD]);current['listings']=[];current=counted(current['listings'])
                with self.assertRaisesRegex(ValueError,'потеря ID'):validate(current,[],previous)


if __name__=='__main__':unittest.main()
