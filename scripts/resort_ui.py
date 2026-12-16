"""Интерфейс подборки. Карточки остаются доступными без JavaScript."""


def controls() -> str:
    return """
<section id="resort-ui" aria-label="Подбор жилья" hidden>
  <div class="ru-row">
    <strong role="status"></strong>
    <button type="button" id="ru-map">На карте</button>
    <button type="button" id="ru-show">Сравнить</button>
  </div>
  <details>
    <summary>Даты и гости</summary>
    <div class="ru-fields">
      <label>Заезд<input id="ru-start" type="date"></label>
      <label>Выезд<input id="ru-end" type="date"></label>
      <label>Взрослые<select id="ru-adults"></select></label>
      <label>Дети<select id="ru-kids"></select></label>
    </div>
    <div class="ru-fields" id="ru-ages"></div>
    <button type="button" id="ru-clear">Очистить даты</button>
    <p>Наличие уточняется. Расчёт на один номер или дом.</p>
  </details>
  <details>
    <summary>Фильтры и сортировка</summary>
    <div class="ru-fields" id="ru-filters">
      <label><span id="ru-budget"></span><input id="ru-max" type="number" min="1" inputmode="numeric" placeholder="Без ограничения"></label>
      <label>Пешком до моря<select id="ru-minutes"><option value="">Неважно</option></select></label>
      <label>Сначала<select id="ru-sort"><option value="">Как в подборке</option>
      <option value="price">Дешевле</option><option value="minutes">Ближе к морю</option></select></label>
    </div>
    <p>Если цена неизвестна, вариант останется в списке.</p>
  </details>
  <div role="alert"></div>
  <button type="button" id="ru-reset" hidden>Сбросить фильтры</button>
  <dialog aria-labelledby="ru-heading">
    <div class="ru-row"><h2 id="ru-heading"></h2><button type="button" id="ru-close">Закрыть</button></div>
    <div id="ru-body"></div>
  </dialog>
</section>
"""


def assets() -> str:
    return r"""
<style>
#resort-ui,#resort-ui dialog{color:var(--ink,#223028);background:var(--paper-strong,#fffaf2);border:1px solid #cad7ca;border-radius:18px;padding:12px;box-sizing:border-box;overflow-wrap:anywhere;min-width:0}
#resort-ui{margin:12px 0}
#resort-ui [hidden],#resort-ui[hidden],#resort-grid .ru-shortcut[hidden],#resort-grid .resort-card[hidden]{display:none!important}
#resort-ui .ru-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
#resort-ui .ru-row>:first-child{margin:0 auto 0 0;font-size:1rem}
#resort-ui :is(input,select,button,a),#resort-grid .resort-actions :is(.resort-compare,.ru-shortcut,.resort-contact,.resort-open){
 box-sizing:border-box;min-width:0;max-width:100%;min-height:44px;font:inherit;white-space:normal;overflow-wrap:anywhere}
#resort-ui :is(input,select,button,a),#resort-grid .resort-actions :is(.resort-compare,.ru-shortcut){
 border:1px solid #adbfad;border-radius:12px;padding:9px;color:inherit;background:white;font-size:16px}
#resort-ui :is(a,button),#resort-grid .resort-actions :is(.resort-compare,.ru-shortcut,.resort-contact,.resort-open){
 display:inline-flex;justify-content:center;align-items:center;cursor:pointer;text-align:center}
#resort-ui :is(button,a):not(:disabled):hover,#resort-ui #ru-show:enabled,#resort-grid .resort-compare[aria-pressed=true]{background:var(--accent,#b7cf52);color:#223028}
#resort-ui button:disabled{opacity:.6;cursor:default}
#resort-ui summary{cursor:pointer;padding:12px 0;min-height:44px;box-sizing:border-box;font-weight:700}
#resort-ui details{border-top:1px solid #dae2d6;margin-top:6px}
#resort-ui .ru-fields{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr));gap:10px;margin-bottom:10px}
#resort-ui label{min-width:0;font-size:14px}
#resort-ui :is(input,select){display:block;width:100%;margin-top:4px}
#resort-ui [role=alert]:not(:empty){padding:10px 0;color:#873520}
#resort-ui dialog{width:min(920px,96vw);max-width:96vw;max-height:90vh;overscroll-behavior:contain}
#resort-ui dialog::backdrop{background:#13291db3}
#resort-ui dialog>.ru-row{position:sticky;top:-12px;background:inherit;padding:8px 0;z-index:1}
#resort-ui iframe{width:100%;height:min(45vh,420px);border:0}
#resort-ui .ru-pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(235px,100%),1fr));gap:12px}
#resort-ui article{min-width:0;padding:10px;border:1px solid #cad7ca;border-radius:14px}
#resort-ui article img{width:100%;height:145px;object-fit:cover;border-radius:10px}
#resort-ui article p{margin:8px 0}
#resort-ui article :is(a,button){width:100%;margin-top:6px}
@media(max-width:600px){
 #resort-grid .resort-actions{flex-wrap:wrap}
 #resort-grid .resort-actions :is(.resort-compare,.ru-shortcut,.resort-contact,.resort-open){width:100%;flex:1 1 100%}
 #resort-ui .ru-row strong{width:100%}
 #resort-ui .ru-row button{flex:auto}
 #resort-ui dialog .ru-row button{flex:none}
}
</style>
<script>
(()=>{
'use strict';
const DAY=86400000;
const iso=t=>new Date(t).toISOString().slice(0,10);
const today=()=>iso(Date.now()+3*3600000);
const unknown={amount:null,text:'Стоимость уточняется'};

// Как в resort_prices.price_for: одна категория на весь срок, конец периода исключён.
function quote(d,trip){
  const {start,end,adults,ages}=trip;
  if(trip.error) return unknown;
  if(!start && adults===2 && !ages.length && !d.tariffs?.length)
    return d.price>0 && d.priceText ? {amount:d.price,text:d.priceText}:unknown;
  const rooms=new Map(), first=Date.parse(start||today());
  const count=start?(Date.parse(end)-first)/DAY:0;
  for(const r of d.tariffs||[]){
    if(!(r.min_guests<=adults && adults<=r.max_guests) ||
       ages.length>1 || (ages.length && !(ages[0]<r.free_under))) continue;
    if(!rooms.has(r.room)) rooms.set(r.room,new Map());
    const nights=rooms.get(r.room), until=Date.parse(r.end);
    for(let t=Math.max(first,Date.parse(r.start));t<until;t+=DAY){
      if(nights.has(t) && JSON.stringify(nights.get(t))!==JSON.stringify(r)) nights.set(t,null);
      else nights.set(t,r);
    }
  }
  let best;
  for(const nights of rooms.values()){
    for(const [t,r] of nights){
      if(!r || (start && t!==first)) continue;
      const n=count||r.min_nights;
      if(!(n>=1 && n<=366)) continue;
      let total=0;
      for(let i=0;i<n;i++){
        const a=nights.get(t+i*DAY);
        if(!a || !(a.min_nights<=n && a.amount>0) || a.unit!==r.unit){total=0;break}
        total+=a.amount;
      }
      if(!total) continue;
      const month=iso(t).slice(0,7), amount=start?total:r.amount;
      if(!best || month<best.month || (month===best.month &&
        (amount<best.amount || (amount===best.amount && r.room<best.r.room)))) best={month,amount,r,t};
    }
  }
  if(!best) return unknown;
  const {amount,r,t}=best;
  const guests='гостей – '+(adults+ages.length)+(ages.length?', ребёнок без места':'');
  const money=String(amount).replace(/\B(?=(\d{3})+(?!\d))/g,' ')+' ₽ за '+r.unit;
  const month='январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь'.split(' ')[new Date(t).getUTCMonth()]+' '+iso(t).slice(0,4);
  const text=start?money+' за весь срок, '+guests:
    'от '+money+' в сутки, '+guests+', '+month+(r.min_nights>1?', минимум ночей – '+r.min_nights:'');
  return {amount,text};
}

function init(){
  const ui=document.querySelector('#resort-ui'), grid=document.querySelector('#resort-grid');
  if(!ui||!grid) return;
  const $=id=>ui.querySelector('#ru-'+id);
  const make=(parent,tag,text='')=>{
    const el=document.createElement(tag);
    el.textContent=text;
    parent.append(el);
    return el;
  };
  function track(action){
    try{window.ym?.(108214677,'reachGoal','resort_'+action)}catch{}
    try{window.gtag?.('event','resort_'+action)}catch{}
  }
  const cards=[];
  for(const el of grid.querySelectorAll('article.resort-card[data-info]')){
    try{
      const d=JSON.parse(el.dataset.info);
      if(d.id) cards.push({el,d,btn:el.querySelector('.resort-compare')});
    }catch{}
  }
  if(!cards.length) return;
  const key='resort:v1:'+location.pathname;
  let saved={};
  try{saved=JSON.parse(sessionStorage.getItem(key))||{}}catch{}
  const selected=new Set(cards.filter(c=>saved.ids?.includes(c.d.id)).map(c=>c.d.id));
  const fields={type:'Тип жилья',beach:'Пляж',food:'Питание',pool:'Бассейн'};
  for(const [k,name] of Object.entries(fields)){
    const label=make($('filters'),'label',name);
    const select=make(label,'select');
    select.id='ru-'+k;
    select.add(new Option('Все',''));
    for(const value of new Set(cards.map(c=>c.d[k]).filter(Boolean))) select.add(new Option(value,value));
  }
  for(const m of [5,10,15,20,30]) $('minutes').add(new Option('До '+m+' минут',m));
  function range(select,min,max){
    for(let i=min;i<=max;i++) select.add(new Option(i,i));
  }
  range($('adults'),1,20);
  range($('kids'),0,10);
  $('adults').value='2';
  const filters=[...Object.keys(fields),'max','minutes','sort'];
  const keys=['start','end','adults','kids',...filters];
  for(const k of keys) if(saved[k]!=null) $(k).value=saved[k];
  function ages(){
    return Array.from($('ages').children,l=>l.firstElementChild.value);
  }
  function resize(values){
    $('ages').replaceChildren();
    for(let i=0;i<+$('kids').value;i++){
      const label=make($('ages'),'label','Возраст ребёнка '+(i+1)+' (лет)');
      const select=make(label,'select');
      select.add(new Option('Укажите',''));
      range(select,0,17);
      select.value=values[i]??'';
    }
  }
  resize(saved.ages||[]);
  function save(){
    const state={ages:ages(),ids:[...selected]};
    for(const k of keys) state[k]=$(k).value;
    try{sessionStorage.setItem(key,JSON.stringify(state))}catch{}
  }
  const [dates,options]=ui.querySelectorAll('summary');
  const dialog=ui.querySelector('dialog'), body=$('body');
  let visible=[],lastTrip='',order=cards;
  function refresh(){
    const start=$('start').value,end=$('end').value,adults=+$('adults').value;
    $('start').min=today();
    $('end').min=iso(Date.parse(start||today())+DAY);
    const error=start && start<today()?'Выберите заезд с сегодняшнего дня.':
      !!start!==!!end?'Укажите обе даты.':start && end<=start?'Выезд должен быть позже заезда.':
      Date.parse(end)-Date.parse(start)>366*DAY?'Расчёт доступен до 366 ночей.':
      ages().includes('')?'Укажите возраст каждого ребёнка.':'';
    const trip={start,end,adults,ages:ages().map(Number),error};
    const stamp=JSON.stringify(trip)+today();
    const sort=$('sort').value,max=+$('max').value,minutes=+$('minutes').value;
    const active=filters.filter(k=>$(k).value).length;
    $('budget').textContent=start||end?'За весь срок до, ₽':'В сутки до, ₽';
    $('reset').hidden=!active;
    dates.textContent=(start&&end&&!error?[start,end].map(s=>s.split('-').reverse().join('.')).join(' – '):'Даты')+
      ' · взрослых '+adults+' · детей '+trip.ages.length;
    options.textContent='Фильтры и сортировка'+(active?' ('+active+')':'');
    for(const c of cards){
      const {d,el,btn}=c;
      if(lastTrip!==stamp){
        c.cost=quote(d,trip);
        const price=el.querySelector('.resort-price');
        if(price) price.textContent=c.cost.text;
      }
      el.hidden=Object.keys(fields).some(k=>$(k).value && $(k).value!==d[k]) ||
        (minutes>0 && (d.minutes==null || d.minutes>minutes)) ||
        (max>0 && c.cost.amount>max);
      if(btn){
        const on=selected.has(d.id);
        el.querySelector('.ru-shortcut').hidden=!on;
        btn.setAttribute('aria-pressed',String(on));
        btn.textContent=on?'Убрать из сравнения':'Добавить к сравнению';
      }
    }
    lastTrip=stamp;
    const value=c=>(sort==='price'?c.cost.amount:c.d.minutes)??Infinity;
    const sorted=sort?[...cards].sort((a,b)=>value(a)-value(b)):cards;
    if(sorted.some((c,i)=>order[i]!==c)) for(const c of sorted) grid.append(c.el);
    order=sorted;
    visible=order.filter(c=>!c.el.hidden);
    ui.querySelector('strong').textContent='Найдено '+visible.length+' из '+cards.length;
    ui.querySelector('[role=alert]').textContent=[error,!visible.length?'Ничего не найдено. Измените условия или сбросьте фильтры.':''].join(' ').trim();
    $('map').disabled=!visible.length;
    $('show').disabled=!selected.size;
    $('show').textContent='Сравнить ('+selected.size+')';
    save();
    return !error && !!start;
  }

  function openPanel(title){
    $('heading').textContent=title;
    body.replaceChildren();
    if(!dialog.open) dialog.showModal();
    dialog.scrollTop=0;
  }
  $('close').onclick=()=>dialog.close();
  function link(parent,c,kind,label){
    const source=c.el.querySelector('.resort-actions a.resort-'+kind)||c.el.querySelector('a.resort-'+kind);
    if(!source?.href) return;
    const a=make(parent,'a',label);
    a.href=source.href;
    a.target=source.target;
    a.rel='noopener';
    a.onclick=()=>track(kind+'_click');
  }
  function compare(){
    openPanel('Сравнение');
    if(selected.size===1) make(body,'p','Добавьте ещё один вариант из списка для сравнения.');
    const list=make(body,'div');
    list.className='ru-pair';
    for(const c of cards.filter(c=>selected.has(c.d.id))){
      const d=c.d, item=make(list,'article');
      const img=c.el.querySelector('img');
      if(img?.src) make(item,'img').src=img.currentSrc||img.src;
      make(item,'h3',d.title);
      make(item,'b',c.cost.text);
      make(item,'p','Наличие уточняется');
      for(const [k,name] of Object.entries({type:'Тип',district:'Район',beach:'Пляж',distance:'До моря',
        minutes:'Пешком',route:'Маршрут',capacity:'Вместимость',children:'Дети',food:'Питание',pool:'Бассейн'})){
        const p=make(item,'p');
        make(p,'b',name+' · ');
        p.append(k==='minutes' && d.minutes!=null?d.minutes+' мин':d[k]||'Уточняется');
      }
      link(item,c,'open','Посмотреть номера');
      link(item,c,'contact','Уточнить наличие');
      make(item,'button','Убрать из сравнения').onclick=()=>{
        selected.delete(d.id);
        refresh();
        if(selected.size) compare(); else dialog.close();
      };
    }
  }
  $('show').onclick=()=>{track('compare');compare()};
  $('map').onclick=()=>{
    track('map');
    openPanel('На карте');
    const points=visible.filter(({d})=>Number.isFinite(+d.lat)&&Number.isFinite(+d.lon)&&
      +d.lat!==0 && +d.lon!==0 && Math.abs(d.lat)<=85 && Math.abs(d.lon)<=180);
    if(!points.length){make(body,'p','Для этих вариантов пока нет проверенных координат.');return}
    const frame=make(body,'iframe');
    frame.title='Расположение жилья';
    frame.referrerPolicy='no-referrer';
    const note=make(body,'p');
    const nav=make(body,'div'), list=make(body,'div');
    nav.className='ru-row';
    const prev=make(nav,'button','Назад'), next=make(nav,'button','Далее');
    let offset=0;
    function page(){
      const group=points.slice(offset,offset+10);
      note.textContent='На карте '+(offset+1)+'–'+(offset+group.length)+' из '+points.length+
        (points.length<visible.length?'. Остальные варианты без координат.':'');
      nav.hidden=points.length<=10;
      prev.disabled=!offset;
      next.disabled=offset+10>=points.length;
      const markers=group.map(({d},i)=>[+d.lon,+d.lat,'pm2gnm'+(i+1)].join(','));
      frame.src='https://yandex.ru/map-widget/v1/?lang=ru_RU&pt='+encodeURIComponent(markers.join('~'));
      list.replaceChildren();
      group.forEach((c,i)=>link(make(list,'p'),c,'open',(i+1)+'. '+c.d.title));
    }
    prev.onclick=()=>{offset-=10;page()};
    next.onclick=()=>{offset+=10;page()};
    page();
  };
  dialog.onclose=()=>body.replaceChildren();
  for(const {btn,d,el} of cards){
    for(const kind of ['open','contact']) el.querySelectorAll(kind==='open'?'a.resort-open,a.resort-photo':'a.resort-contact').forEach(a=>
      a.addEventListener('click',()=>track(kind+'_click')));
    if(!btn) continue;
    btn.type='button';
    const shortcut=make(btn.parentElement,'button');
    shortcut.type='button';
    shortcut.className='ru-shortcut';
    shortcut.textContent='Открыть сравнение';
    shortcut.onclick=$('show').onclick;
    shortcut.hidden=!selected.has(d.id);
    btn.onclick=()=>{
      if(selected.has(d.id)) selected.delete(d.id);
      else {selected.add(d.id);track('compare_add')}
      refresh();
    };
  }
  ui.onchange=e=>{
    if(e.target===$('kids')) resize(ages());
    const valid=refresh();
    if(e.target.closest('#ru-filters')) track('filter');
    else if(valid && (e.target===$('start') || e.target===$('end'))) track('dates');
  };
  $('max').oninput=refresh;
  $('reset').onclick=()=>{for(const k of filters) $(k).value='';refresh()};
  $('clear').onclick=()=>{$('start').value=$('end').value='';refresh()};
  refresh();
  ui.hidden=false;
  window.addEventListener('pageshow',refresh);
}
if(document.readyState==='loading') document.addEventListener('DOMContentLoaded',init);
else init();
})();
</script>
"""
