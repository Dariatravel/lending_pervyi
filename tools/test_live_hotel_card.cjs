// node --test tools/test_live_hotel_card.cjs (jsdom available in CRM test dependencies)
const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, readdirSync } = require("node:fs");
const { JSDOM } = require("jsdom");
const dir = "data/hotel-public-layout/";
const files = readdirSync(dir).filter(path => path.endsWith(".json"));
const plain = node => node.textContent.replace(/\s+/gu, "");
test("Все 29 карточек, проверка цен и перезаписи галерей без рабочей базы", async () => {
  const {refreshCard} = await import("../assets/hotel-card-live.mjs");
  const original = global.fetch;
  try {
    assert.equal(files.length,29);
    for (const file of files) {
      const data = JSON.parse(readFileSync(dir+file));
      const dom = new JSDOM(readFileSync("hotels/"+data.slug+"/index.html","utf8"),
        {url:"https://абхазберег.рф/hotels/"+data.slug+"/"});
      global.document = dom.window.document;
      global.location = dom.window.location;
      const main = document.querySelector("main[data-live-api]");
      const prices = () => plain(main.querySelector("#prices"));
      const media = () => Array.from(main.querySelectorAll(".media-group-frame [data-crm-media-id]"), el => el.dataset.crmMediaId);
      const oldPrices = prices();
      const oldFiles = media();
      const before = main.innerHTML;
      let payload = {...data,slug:"another"};
      let verified = true;
      global.fetch = async (url, opts) => {
        assert.match(url,/^https:\/\/abhazbereg\.online\/api\/public\/[a-z0-9-]+-layout(\?version=2)?$/);
        assert.equal(opts.credentials,"omit");
        assert.equal(opts.cache,"no-store");
        return Response.json(payload,{headers:verified ? {"X-Hotel-Media":"published-v1"} : {}});
      };
      const refresh = () => refreshCard(main,()=>{});
      await refresh();
      assert.equal(main.innerHTML,before);
      main.querySelectorAll(".media-group-frame video").forEach(v => v.dataset.posterWired = "1");
      payload = data;
      await refresh();
      assert(!main.querySelector(".media-group-frame video[data-poster-wired]"),data.slug);
      const nearby = () => [...main.querySelectorAll("[data-crm-description]")].filter(s => s.querySelector("h2").textContent.includes("Рядом"));
      if (data.guest_nearby?.trim()) assert.equal(nearby().length,1,data.slug);
      assert.equal(prices(),oldPrices,data.slug);
      assert.deepEqual(media(),oldFiles,data.slug);
      const id = "00000000-0000-0000-0000-000000000001";
      const photo = {id,group:"",kind:"photo",key:"media/photobank/"+data.hotel_id+"/large/"+"a".repeat(64)+".jpg"};
      const video = {...photo,kind:"video",id:id.slice(0,-1)+"2",key:"media/photobank/"+data.hotel_id+"/video/intro.mp4"};
      payload = {...data,media:[photo,video],groups:[],guest_description:"Домики:\n**Новый текст**\n<img src=x>",guest_nearby:"",
        conditions:{"Заезд с":9,"Условия":"PRIVATE","Условия отмены":"PRIVATE","Условия предоплаты":"PRIVATE"},
        prices:{description:"Новые цены",groups:[{title:"Лето",note:"",mode:"rows",rows:[{amount:"7777",period:"Май",note:"",extra:true}]}]}};
      payload = {...payload,guest_description:payload.guest_description+"\nРядом:\nСтарое",guest_nearby:"Набережная"};
      verified=false;
      await refresh();
      assert.deepEqual(media(),oldFiles);
      assert.equal(nearby().length,1);
      assert.equal(nearby()[0].querySelector("p").textContent,"Набережная");
      assert.match(prices(),/7777₽/);
      assert.equal(main.querySelector(".price-card__extra").textContent,"7777₽ - Май");
      assert(!main.textContent.includes("PRIVATE"));
      assert(!main.querySelector('img[src="x"]'));
      assert.equal(main.querySelector("[data-crm-description] strong").textContent,"Новый текст");
      verified=true;
      await refresh();
      assert.deepEqual(media(),[photo.id,video.id]);
      assert(main.querySelector(".hotel-card__main-photo img").src.endsWith(photo.key));
      assert(main.querySelector(".media-grid video source").dataset.videoSrc.endsWith(video.key));
      const tile = main.querySelector(".media-group-frame img");
      tile.srcset = "a.webp 480w, b.webp 960w, c.webp 1440w";
      const other = {...photo, id: id.slice(0,-1)+"3", key: photo.key.replace("/large/a","/large/b")};
      payload = {...payload,media:[other,photo]};
      await refresh();
      assert.equal(main.querySelector(".hotel-card__main-photo img").srcset, "");
      const thumb = main.querySelector(".hotel-card__thumbs img");
      assert.equal(thumb.srcset, tile.srcset);
      assert.match(thumb.sizes, /94px/);
      payload = {...payload,media:[{...photo,key:other.key}]};
      await refresh();
      assert.equal(main.querySelector(".media-group-frame img").srcset, "");
      assert.equal(main.querySelector(".hotel-card__main-photo img").srcset, "");
      const saved = main.innerHTML;
      global.fetch = async () => new Response(null,{status:503});
      await refresh();
      assert.equal(main.innerHTML,saved);
      global.fetch = async () => Response.json({...payload,media:[],prices:null},{headers:{"X-Hotel-Media":"published-v1"}});
      await refresh();
      assert.deepEqual(media(),[]);
      assert(!main.querySelector("#prices li, .hotel-card__gallery img"));
      dom.window.close();
    }
  } finally {global.fetch=original; delete global.document; delete global.location;}
});

test("Раннее бронирование выделяется при открытии и замене цен из CRM", async () => {
  const script = readFileSync("scripts.js", "utf8");
  const block = script.slice(script.indexOf("/* Выделение раннего бронирования"),script.indexOf("/* Виртуальный 3D-тур:"));
  const dom = new JSDOM('<div id="prices">Раннее бронирование 2027</div>',{runScripts:"outside-only"});
  const doc = dom.window.document;
  const observers = [];
  dom.window.MutationObserver = class extends dom.window.MutationObserver {
    constructor(callback) { super(callback); observers.push(this); }
  };
  try {
    await new Promise(resolve => dom.window.addEventListener("load",resolve,{once:true}));
    dom.window.eval(block);
    const prices = doc.querySelector("#prices");
    assert.equal(prices.querySelector("strong.early-booking-emphasis").textContent,"Раннее бронирование 2027");
    const line = doc.createElement("li");
    line.textContent = "Июль · раннее бронирование";
    prices.replaceChildren(line);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(prices.querySelector("strong.early-booking-emphasis").textContent,"раннее бронирование");
    assert.equal(prices.textContent,"Июль · раннее бронирование");
  } finally {
    observers.forEach(observer => observer.disconnect());
    dom.window.close();
  }
});
