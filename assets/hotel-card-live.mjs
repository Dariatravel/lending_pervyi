// The static page is the last good publication. Only the matching public CRM
// projection can replace it. No credentials, uploads or Telegram lookups here.
const storage = "https://storage.yandexcloud.net/abhazbereg-media/";
const text = value => typeof value === "string" ? value : "";
function el(tag, cls, content) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (content != null) node.textContent = content;
  return node;
}

function prices(doc) {
  const article = el("article", "card price-card");
  article.append(el("h2", "price-card__heading", "ЦЕНЫ:"));
  if (!doc) return article;
  if (doc.description) article.append(el("p", "price-card__description", doc.description));
  const priceKey = line => line.replace(/\s+/gu, "").replace(/[–—]/g, "-");
  for (const group of doc.groups) {
    const block = el("div", "price-card__tariff-group");
    const header = el("div", "price-card__group-header");
    if (group.title.trim()) header.append(el("h3", "price-card__group", group.title));
    if (group.note.trim()) header.append(el("p", "price-card__group-note", group.note));
    if (header.childElementCount) block.append(header);
    const list = el("ul", "price-card__seasons");
    let rows = group.rows.map(row => ({
      line: [row.amount && row.amount + "₽", row.period].filter(Boolean).join(" - "),
      note: row.note, extra: row.extra
    }));
    if (group.mode === "text") {
      const byLine = new Map(rows.map(row => [priceKey(row.line), row]));
      rows = group.freeText.split(/\r?\n/).map(line => ({ ...byLine.get(priceKey(line)), line }));
    }
    for (const { line, note, extra } of rows) {
      if (line.trim()) list.append(el("li", "price-card__season-line" + (extra ? " price-card__extra" : ""),
        line + (note ? " · " + note : "")));
    }
    block.append(list);
    article.append(block);
  }
  return article;
}

function originalKey(node) {
  const file = node.querySelector("source") || node;
  const src = file.dataset.videoSrc || file.dataset.gallerySrc || file.getAttribute("src") || "";
  return node.dataset.crmOriginalKey || src.replace(storage, "").replace(/^https:\/\/media\.xn--80aacbklan7f0b\.xn--p1ai\//, "");
}

function tile(item, existing, title) {
  // Reuse WebP/WebM only while both the file and its source key still match.
  if (existing && originalKey(existing) === item.key) {
    const clone = existing.cloneNode(true);
    // Event listeners and the poster observer are attached to the old node only.
    delete clone.dataset.posterWired;
    return clone;
  }
  const url = storage + item.key;
  const node = el(item.kind === "photo" ? "img" : "video");
  node.dataset.crmMediaId = item.id;
  if (item.kind === "photo") {
    node.loading = "lazy";
    node.alt = title;
    node.src = url;
  } else {
    node.className = "local-video";
    node.setAttribute("role", "button");
    node.tabIndex = 0;
    node.setAttribute("aria-label", "Открыть видео");
    node.playsInline = true;
    node.preload = "none";
    const source = el("source");
    source.dataset.videoSrc = url;
    node.append(source);
  }
  return node;
}

function gallery(main, data) {
  const existing = new Map(Array.from(main.querySelectorAll(".media-group-frame [data-crm-media-id]"),
    node => [node.dataset.crmMediaId, node]));
  const groups = new Map();
  if (!data.groups.some(group => group.title === "")) groups.set("", {badge:"", files:[]});
  for (const group of data.groups) groups.set(group.title,{badge:group.badge, files:[]});
  const seen = new Set();
  const prefixes = [
    "media/hotels/" + data.slug + "/", "media/videos/hotels/" + data.slug + "/",
    "media/photobank/" + data.hotel_id + "/large/", "media/photobank/" + data.hotel_id + "/video/"
  ];
  for (const file of data.media) {
    const key = file.key;
    if (!/^[a-f0-9-]{36}$/.test(file.id) || seen.has(file.id) ||
        !["photo","video"].includes(file.kind) || typeof file.group !== "string" ||
        !/^[a-zA-Z0-9_./-]+$/.test(key) || key.includes("..") ||
        !prefixes.some(prefix => key.startsWith(prefix))) throw new Error("Invalid gallery");
    seen.add(file.id);
    if (!groups.has(file.group)) groups.set(file.group, {badge:"", files:[]});
    groups.get(file.group).files.push(file);
  }
  const frame = el("div", "media-group-frame");
  for (const [name, {badge, files}] of groups) {
    if (!files.length) continue;
    const block = el("section", "card media-group-card");
    const kira = main.hasAttribute("data-kira-guest");
    const title = kira && name === "Номер, цена за троих" ? "Номер" : name;
    const label = badge.trim() || (kira && title === "Номер" ? "Обзор номера" : "");
    if (title && label) block.append(el("p", "media-group-badge", label));
    if (title) block.append(el("h3", "", title));
    const grid = el("div", "media-grid");
    for (const item of files) grid.append(tile(item, existing.get(item.id), data.guest_title || "Фото объекта"));
    block.append(grid);
    frame.append(block);
  }
  return frame;
}

function updateCover(main, data) {
  const hero = main.querySelector(".hotel-card__main-photo");
  const thumbs = main.querySelector(".hotel-card__thumbs");
  if (!hero || !thumbs) return;
  const photos = data.media.filter(m => m.kind === "photo").slice(0,4);
  const current = [ ...hero.querySelectorAll("img"), ...thumbs.querySelectorAll("img") ];
  if (photos.length === current.length && photos.every((m,i) => originalKey(current[i]) === m.key)) return;
  // A reordered photo keeps the sizes verified for that exact public file.
  const choices = new Map(Array.from(main.querySelectorAll(".media-group-frame img[data-crm-media-id]"),
    node => [originalKey(node), node.srcset || node.dataset.gallerySrcset]));
  hero.querySelectorAll("picture,img").forEach(node => node.remove());
  thumbs.replaceChildren();
  photos.forEach((item, index) => {
    const image = el("img");
    image.alt = (data.guest_title || "Фото объекта") + " · фото " + (index + 1);
    if (choices.get(item.key)) {
      image.sizes = index ? "(max-width: 760px) 94px, 180px" : "(max-width: 720px) 92vw, 620px";
      image.srcset = choices.get(item.key);
    }
    image.src = storage + item.key;
    if (index) { image.loading = "lazy"; thumbs.append(image); }
    else hero.prepend(image);
  });
}

// Re-read on return from the CRM tab, including back/forward cache restores.
// Serialise overlapping reads so an old response cannot win a newer save.
export function watchCard(main, initVideos) {
  let running = false, requested = false, last;
  async function update() {
    requested = true;
    if (running) return;
    running = true;
    try {
      while (requested) {
        requested = false;
        try {
          last = await refreshCard(main, initVideos, last) ?? last;
        } catch {
          console.warn("Оставлена последняя публикация карточки");
        }
      }
    } finally { running = false; }
  }
  document.addEventListener("visibilitychange", () => { if (!document.hidden) void update(); });
  window.addEventListener("pageshow", event => { if (event.persisted) void update(); });
  return update();
}

export async function refreshCard(main, initVideos, last) {
  const {liveHotel, liveApi} = main.dataset;
  const match = location.pathname.match(/^\/hotels\/([a-z0-9-]+)\/?$/);
  if (!match || !liveApi || !/^[a-z0-9-]+$/.test(liveApi) || !/^[a-f0-9-]{36}$/.test(liveHotel)) return;
  const endpoint = "https://abhazbereg.online/api/public/" + liveApi + "-layout" + (liveApi === "kira" ? "?version=2" : "");
  const response = await fetch(endpoint, {cache:"no-store", credentials:"omit", signal:AbortSignal.timeout(12000)});
  if (!response.ok) return;
  const data = await response.json();
  if (data.hotel_id !== liveHotel || data.slug !== match[1] || !Object.hasOwn(data,"prices")) return;
  const liveRates = main.querySelector("#prices .gega-live");
  const price = liveRates ? null : prices(data.prices);
  const frame = main.querySelector(".media-group-frame");
  // Older exports cannot distinguish public uploads from private ones.
  const verified = response.headers.get("X-Hotel-Media") === "published-v1";
  const signature = JSON.stringify([verified, data]);
  if (signature === last) return last;
  const next = frame && verified ? gallery(main, data) : null;
  if (!liveRates) main.querySelector("#prices")?.replaceChildren(price);
  updateDetails(main, data);
  if (next) {
    frame.replaceWith(next);
    updateCover(main, data);
    initVideos(next);
  }
  return signature;
}

// Same limited markup as guest_inline in the static exporter. Do not insert
// HTML from a card, even for headings and links.
function inline(tag, value) {
  const block = el(tag);
  const tokens = /\*\*([^*\n]+)\*\*|\*([^*\n]+)\*|\[([^\]\n]+)\]\((https?:\/\/[^\s()<>\\]+)\)|\[\[(u|q)\|([^\]\n]+)\]\]|~~([^~\n]+)~~|`([^`\n]+)`|\|\|([^|\n]+)\|\|/g;
  let start = 0;
  for (const match of value.matchAll(tokens)) {
    block.append(value.slice(start, match.index));
    const [,bold,italic,label,url,kind,special,deleted,code,hidden] = match;
    const node = el(kind || (url ? "a" : bold ? "strong" : italic ? "em" : deleted ? "s" : hidden ? "button" : "code"),
      hidden ? "guest-spoiler" : "", bold || italic || label || special || deleted || code || hidden);
    if (url) { node.href = url; node.rel = "noopener noreferrer"; }
    if (hidden) { node.type = "button"; node.setAttribute("aria-label","Показать скрытый текст"); }
    block.append(node);
    start = match.index + match[0].length;
  }
  block.append(value.slice(start));
  return block;
}

const lines = value => text(value).split(/\r?\n/).map(s => s.trim()).filter(Boolean);
const headings = new Set("номера|номер|домики|домик|территория|отель|рядом|расположение|пляж|питание|кухня|апартаменты|коттеджи|проживание|условия проживания|инфраструктура|об объекте".split("|"));

function descriptions(data) {
  const parts = [];
  const nearby = lines(data.guest_nearby);
  let title = "Об объекте", body = [];
  function flush(explicitNearby = false) {
    if (!body.length || (!explicitNearby && title.toLowerCase() === "рядом" && nearby.length)) return;
    const section = el("section","section hotel-site-concept__detail-section");
    section.dataset.crmDescription = "";
    const card = el("article","card");
    const paragraphs = el("div","paragraph-blocks");
    paragraphs.append(...body.map(line => inline("p",line)));
    card.append(el("h2","","✔️ " + title), paragraphs);
    section.append(card);
    parts.push(section);
  }
  for (const line of lines(data.guest_description)) {
    const heading = line.replace(/^#{1,6}\s+/, "").replace(/^[✔✓✅☑]️?\s*/, "")
      .replace(/^\*\*(.*?)\*\*(:?)$/, "$1$2").trim().replace(/^[✔✓✅☑]️?\s*/, "");
    const candidate = heading.replace(/:+$/, "").trim();
    if (candidate.length && candidate.length <= 100 && !/[.!?;<>]/.test(candidate) &&
        (/^#{1,6}\s+/.test(line) || heading.endsWith(":") || headings.has(candidate.toLowerCase()))) {
      flush();
      title = candidate;
      body = [];
    } else body.push(line);
  }
  flush();
  if (nearby.length) { title = "Рядом"; body = nearby; flush(true); }
  return parts;
}

function updateDetails(main, data) {
  const title = text(data.guest_title).trim();
  if (title && main.querySelector("h1")) {
    main.querySelector("h1").textContent = title;
    document.title = title + " — обзор, фото, видео и цены";
  }
  const location = main.querySelector("p.location");
  if (location && "beach_text" in data && "capacity_text" in data) {
    location.replaceChildren();
    for (const [icon, key] of [["📍","guest_address"],["🏖️","beach_text"],["👥","capacity_text"]]) {
      const value = text(data[key]).trim().replace(/^(📍|🏖️?|👥)\s*/,"");
      if (value) {
        if (location.childNodes.length) location.append(el("br"));
        location.append(icon + " " + value);
      }
    }
  } else if (location && data.guest_address) {
    const old = Array.from(location.childNodes).find(n => n.nodeType === 3 && n.textContent.trim().startsWith("📍"));
    const address = "📍 " + data.guest_address;
    if (old) old.textContent = address;
    else location.prepend(address,el("br"));
  }
  const media = main.querySelector(".hotel-site-concept__detail-main > .hotel-media-section");
  if (media && "guest_description" in data && "guest_nearby" in data) {
    for (const section of media.parentNode.querySelectorAll(":scope > section")) {
      if (section !== media && section.querySelector(".paragraph-blocks") &&
          !section.querySelector("[data-static-important]")) section.remove();
    }
    media.after(...descriptions(data));
    main.querySelectorAll("[data-crm-summary]").forEach(node => node.remove());
    const summary = lines(data.guest_summary);
    if (summary.length) {
      const block = el("article","section card");
      block.dataset.crmSummary = "";
      block.append(el("h2","","Об объекте"),...summary.map(line => inline("p",line)));
      media.before(block);
    }
  }
  const highlights = Array.from(main.querySelectorAll(".benefit-grid article"))
    .find(node => node.querySelector("strong")?.textContent.trim().replace(/:$/,"") === "Почему выбирают");
  if (highlights && "guest_highlights" in data) {
    const items = lines(data.guest_highlights);
    highlights.hidden = !items.length;
    highlights.querySelector("ul")?.replaceChildren(...items.map(line => inline("li", line)));
  }
  const conditions = main.querySelector(".guest-conditions dl");
  if (!conditions || !data.conditions) return;
  const important = main.querySelector(".guest-important ul");
  const rows = [], facts = [];
  // Only publicly agreed labels. Never iterate over arbitrary internal fields.
  for (const key of ["Заезд с","Выезд до","Минимум ночей","Дети","С питомцами","Питание","Кухня","Удобства",
    "Парковка","Место для курения","Депозит","Курортный сбор","Уборка"]) {
    let value = String(data.conditions[key] ?? "").trim();
    if (!value) continue;
    if (["Заезд с","Выезд до"].includes(key) && /^(?:[01]?\d|2[0-3])$/.test(value)) value = value.padStart(2,"0") + ":00";
    const row = el("div");
    row.append(el("dt","",key+":")," ",el("dd","",value));
    rows.push(row);
    if (["Заезд с","Выезд до","Минимум ночей","С питомцами"].includes(key)) facts.push(el("li","",key+": "+value));
  }
  conditions.replaceChildren(...rows);
  conditions.closest(".guest-conditions").hidden = !rows.length;
  if (important) {
    important.replaceChildren(...facts);
    important.closest(".guest-important").hidden = !facts.length;
  }
}
