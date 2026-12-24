"""Сквозная локальная проверка sender→WSGI→FilePublisher→RPC recovery, без HTTP.

Запуск: PGLITE_MODULE=/путь/к/pglite/index.js python3 -B tools/test_card_tariff_pair_recovery.py /путь/к/отправителю .
Сторона отправителя только читается. Никаких копий репозитория и рабочих данных.
"""
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time


def receive():
    root = Path.cwd()
    sys.path.insert(0, str(root / 'tools'))
    from test_card_tariff_runtime import RuntimeTests, ConnectionRouter, FilePublisher, update
    data = json.load(sys.stdin)
    base = Path(os.environ['PAIR_TEMP'])
    path = base / 'fixture.sqlite'
    case = RuntimeTests()
    case.setUp()
    try:
        if not path.exists():
            with sqlite3.connect(path) as db:
                case.db.backup(db)
        purges = []
        publisher = FilePublisher(base / 'public', case.hotel, lambda e: purges.append(1) or True)
        router = ConnectionRouter({case.hotel: (path, publisher)}, case.secret, enabled=True, clock=time.time)
        if 'recover' in data:
            s = data['recover']
            assert (s['hotel_id'], s['slug'], s['price_source']) == (case.hotel, case.slug, 'card')
            with sqlite3.connect(path) as db:
                page, old, state = db.execute('select page,snapshot,state from card_tariff_bindings').fetchone()
                old, state = json.loads(old), json.loads(state)
                assert state['revision'] == 8 and s['revision'] == 10
                html, snap = update.prepare_recovery(page, old, dict(old, prices=s['prices']),
                    applied_revision=8, snapshot_revision=10, price_source='card')
                event = dict(case.event, revision=10, previous_revision=9,
                             event_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', prices=s['prices'])
                publisher(event, html, snap)
                receipt = update.recovery_receipt(10, s['prices'])
                db.execute('update card_tariff_bindings set page=?,snapshot=?,state=?',
                           (html, json.dumps(snap), json.dumps(receipt)))
            print('{}')
            return
        body = data['body'].encode()
        headers = data['headers']
        environ = {'REQUEST_METHOD': 'POST', 'CONTENT_LENGTH': str(len(body)), 'wsgi.input': io.BytesIO(body)}
        environ.update({'HTTP_'+k.upper().replace('-', '_'): v for k,v in headers.items()})
        statuses = []
        ack = json.loads(b''.join(router.wsgi(environ, lambda status, h: statuses.append(int(status[:3])))))
        with sqlite3.connect(path) as db:
            state = json.loads(db.execute('select state from card_tariff_bindings').fetchone()[0])
        current = publisher.read()
        assert '<aside>keep</aside>' in current['page']
        assert current['snapshot']['prices'] == state['prices']
        if statuses == [200]:
            assert state['prices'] == json.loads(body)['prices']
        print(json.dumps(dict(code=statuses[0], ack=ack, revision=state['revision'], purges=len(purges))))
    finally:
        case.tearDown()


def main(sender, site):
    fixture = (sender / 'scripts/test-card-tariffs.mjs').read_text()
    # Используем штатные миграции, редактор и адаптер RPC. Переносим третье
    # сохранение перед доставкой, чтобы в очереди одновременно были 8, 9 и 10.
    first = fixture[:fixture.index('   const packet=')].replace("'./card-tariff-worker.mjs'", "'./scripts/card-tariff-worker.mjs'").replace("'../src/", "'./src/")
    first = first.replace('assert.equal(event.revision,10);','assert.ok([10,11].includes(event.revision));')
    first = first.replace("else {const {p_event,p_lease}=JSON.parse(body);result=await get('select confirm_site_tariff($1,$2) v',[p_event,p_lease]);}",
        "else {const {p_event,p_lease,p_snapshot}=JSON.parse(body);result=url.pathname.endsWith('/confirm_site_tariff_recovery') ? await get('select confirm_site_tariff_recovery($1,$2,$3) v',[p_event,p_lease,JSON.stringify(p_snapshot)]) : await get('select confirm_site_tariff($1,$2) v',[p_event,p_lease]);}")
    first = first.replace('{deliverOne}', '{deliverOne,signature}')
    editor = fixture[fixture.index('await run("set test.actor=\'admin\';update'):fixture.index("await run('reset role');\nassert.equal(await deliverOne")]
    source = first + r"""
   const packet={headers,body};
   packets[event.revision]=packet;
   const r=site(packet);
   console.log('POST',event.revision,r.code,r.ack.error||'ok','публикаций',r.purges);
   if(fail){assert.equal(r.code,200);assert.equal(r.purges,1);fail=false;throw Error('lost_ack')}
   if(event.revision===8)assert.equal(r.purges,0);
   if(r.code===409){assert.equal(r.revision,10);assert.equal(r.purges,0)}
   if(process.env.RESTORE==='yes' && event.revision===9 && loseRecovery){loseRecovery=false;firstRecovery=r.ack;throw Error('lost_recovery_ack')}
   if(process.env.RESTORE==='yes' && event.revision===11){
     if(loseEleven){assert.equal(r.purges,1);loseEleven=false;throw Error('lost_eleven_ack')}
     assert.equal(r.purges,0);
   }
   return Response.json(r.ack,{status:r.code});
 }
 return Response.json(result);
};
const packets={};
let loseRecovery=true, loseEleven=true, firstRecovery;
function site(packet){
 const p=spawnSync(process.env.PY,['-B',process.env.PAIR,'receive'],{cwd:process.env.SITE,
   input:JSON.stringify(packet),encoding:'utf8'});
 assert.equal(p.status,0,p.stderr);
 return JSON.parse(p.stdout);
}
""" + editor + r"""
await run('reset role');
const snapshot=await get('select site_tariff_snapshot('+h+') v');
assert.equal(snapshot.revision,10);
const retry=()=>run('update app_private.tariff_outbox set available_at=now() where delivered_at is null');
await assert.rejects(deliverOne(env,send),/lost_ack/);
assert.equal(await deliverOne(env,send),'idle');
await retry();
assert.equal(await deliverOne(env,send),'confirmed');
const pending=()=>get('select json_agg(revision order by revision) v from app_private.tariff_outbox where delivered_at is null and superseded_at is null');
async function nextPrice(){
 const group=JSON.parse(JSON.stringify(edited.group).replaceAll('4200','4300'));
 await run('set role authenticated');
 await get(`select save_guest_price_editor(${h},5,$1,'Прайс') v`,[JSON.stringify([group])]);
 await run('reset role');
 const next=await get('select site_tariff_snapshot('+h+') v');
 assert.equal(next.revision,11);
 assert.ok(next.prices.groups[0].rows.some(r=>r.amount==='4300'));
}
assert.deepEqual(await pending(),[9,10]);
if(process.env.RESTORE==='yes'){
 site({recover:snapshot});
 const ten=await get("select jsonb_build_object('schema_version',1,'type','hotel.card_tariffs.saved','event_id',event_id,'hotel_id',hotel_id,'slug',slug,'source','card','previous_revision',9,'revision',10,'saved_at',saved_at,'prices',prices) v from app_private.tariff_outbox where revision=10");
 const tenBody=JSON.stringify(ten), timestamp=String(Math.floor(Date.now()/1000));
 const tenResult=site({body:tenBody,headers:{'X-Card-Timestamp':timestamp,'X-Card-Signature':signature(tenBody,timestamp,env.CARD_TARIFF_HMAC),'Idempotency-Key':ten.event_id}});
 assert.equal(tenResult.code,409);assert.equal(tenResult.ack.published,false);assert.equal(tenResult.ack.recovery,undefined);assert.equal(tenResult.purges,0);
 await nextPrice();
 assert.deepEqual(await pending(),[9,10,11]);
 await assert.rejects(deliverOne(env,send),/lost_recovery_ack/);
 assert.deepEqual(await pending(),[9,10,11]);
 const repeated=site(packets[9]);
 assert.equal(repeated.code,409);
 assert.equal(repeated.purges,0);
 assert.deepEqual(repeated.ack,firstRecovery);
 await retry();
 assert.equal(await deliverOne(env,send),'superseded');
 assert.deepEqual(await pending(),[11]);
 const rows=(await db.query('select revision, delivered_at is not null delivered, superseded_at is not null superseded from app_private.tariff_outbox order by revision')).rows;
 assert.deepEqual(rows,[{revision:8,delivered:true,superseded:false},{revision:9,delivered:false,superseded:true},{revision:10,delivered:false,superseded:true},{revision:11,delivered:false,superseded:false}]);
 await assert.rejects(deliverOne(env,send),/lost_eleven_ack/);
 assert.deepEqual(await pending(),[11]);
 await retry();
 assert.equal(await deliverOne(env,send),'confirmed');
 assert.equal(await deliverOne(env,send),'idle');
 assert.equal(await pending(),null);
 const duplicate=site(packets[11]);
 assert.deepEqual([duplicate.code,duplicate.revision,duplicate.purges],[200,11,0]);
 console.log('ВОССТАНОВЛЕНИЕ 8→10: ответ 9 повторён без публикации; 9/10 superseded, 11 опубликована ровно один раз');
}else{
 assert.equal(await deliverOne(env,send),'confirmed');
 assert.equal(await deliverOne(env,send),'confirmed');
 assert.equal(await pending(),null);
 const stale=site(packets[9]);
 assert.deepEqual([stale.code,stale.revision,stale.purges],[409,10,0]);
 const duplicate=site(packets[10]);
 assert.deepEqual([duplicate.code,duplicate.purges],[200,0]);
 await nextPrice();
 assert.equal(await deliverOne(env,send),'confirmed');
 assert.equal(await pending(),null);
 const gap=siteWithFreshState(packets[10]);
 function siteWithFreshState(packet){
   process.env.PAIR_TEMP=process.env.GAP;
   const r=site(packets[8]);assert.equal(r.revision,8);
   return site(packet);
 }
 assert.deepEqual([gap.code,gap.revision,gap.purges],[409,8,0]);
 console.log('Пропуск 9 отклонён, версия 8 сохранена');
}
assert.deepEqual((await db.query('select price from reserves order by price')).rows,[{price:111},{price:222}]);
console.log('Бронь и заявка: 111, 222 без изменений');
}finally{await db.close()}
"""
    for restore in ('no','yes'):
        with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as gap:
            env = dict(PATH=os.environ['PATH'], PY=sys.executable, PAIR=str(Path(__file__).resolve()),
                       SITE=str(site), PAIR_TEMP=temp, GAP=gap, RESTORE=restore,
                       PGLITE_MODULE=os.environ.get('PGLITE_MODULE','@electric-sql/pglite'))
            subprocess.run(['node','--input-type=module'],input=source,text=True,cwd=sender,env=env,check=True)

if __name__ == '__main__':
    if sys.argv[1]=='receive':
        receive()
    else:
        main(*(Path(p).resolve() for p in sys.argv[1:]))
