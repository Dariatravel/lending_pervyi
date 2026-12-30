"""Small, self-contained enhancements for the generated pages, not for CRM."""
from __future__ import annotations

from html import escape as esc

from site_editorial_feed import CDN, TAGS


def rich(doc, inline=False):
    parts = []
    for block in doc["content"]:
        fragments = []
        for run in block.get("content", []):
            value = esc(run["text"]).replace("\n", "<br>")
            for mark in run.get("marks", []):
                if mark["type"] == "siteLink":
                    if not inline:
                        value = f'<a href="{esc(mark["attrs"]["path"])}">{value}</a>'
                else:
                    tag = TAGS[mark["type"]]
                    value = f"<{tag}>{value}</{tag}>"
            fragments.append(value)
        if fragments:
            tag = "span" if inline else ("h2" if block["type"] == "heading" else "p")
            parts.append(f'<{tag}>{"".join(fragments)}</{tag}>')
    return ("<br>" if inline else "").join(parts)


def plain(doc):
    return " ".join(
        "".join(run["text"] for run in block.get("content", [])) for block in doc["content"]
    ).strip()


def limit(day):
    return f' data-ed-through="{day}"' if day else ""


def badge(row):
    if not row.get("badge", "").strip():
        return ""
    start, end, text = row["colors"]
    return (f'<span class="ed-label" style="background:linear-gradient(110deg,{start},{end});'
            f'color:{text}">{esc(row["badge"])}</span>')


def cover(row):
    photo = next((m["url"] for m in row["media"] if m["kind"] == "photo"), "")
    return photo or (CDN + "blog/" + row["cover"] if row["cover"] else "")


def gallery(row, *, card=False):
    files = row["media"]
    if not files and row["cover"]:
        files = [{"kind": "photo", "url": cover(row)}]
    if not files:
        return ""
    frames = []
    for i, file in enumerate(files):
        hidden = " hidden" if i else ""
        url = esc(file["url"])
        if file["kind"] == "video":
            controls = "muted" if card else "controls"
            preload = "none" if i else "metadata"
            tag = f'<video playsinline {controls} preload="{preload}" src="{url}"{hidden}></video>'
        else:
            tag = f'<img src="{url}" alt="{esc(row["title"])}" loading="lazy" decoding="async"{hidden}>'
        frames.append(tag)
    actions = ""
    if len(files) > 1:
        for step, title, symbol in [(-1, "Предыдущий кадр", "‹"), (1, "Следующий кадр", "›")]:
            actions += (f'<span role="button" tabindex="0" data-ed-step="{step}" '
                        f'aria-label="{title}">{symbol}</span>')
    label = badge(row) if card else ""
    if card and any(m["kind"] == "video" for m in files):
        hide = "" if files[0]["kind"] == "video" else " hidden"
        actions += f'<span class="ed-play" aria-hidden="true"{hide}>▶</span>'
    kind = "catalog-card__media-wrap" if card else "ed-detail"
    return f'<div class="ed-gallery {kind}">{"".join(frames)}{actions}{label}</div>'


def post_card(row):
    location = esc(row["location"])
    intro = rich(row["intro"], inline=True)
    caption = "<br>".join(x for x in (location, intro) if x)
    price = esc(row["offer_text"]).replace("\n", "<br>")
    return (
        f'<a class="catalog-card podborki-catalog-card ed-post" href="/posts/{row["slug"]}/"'
        f'{limit(row["until_day"])}>{gallery(row, card=True)}<h3>{esc(row["title"])}</h3>'
        + (f'<p class="catalog-card__facts">{caption}</p>' if caption else "")
        + (f'<p class="catalog-card__price">{price}</p>' if price else "") + "</a>"
    )


def hotel_card(row):
    media = esc(row.get("cover_url") or "")
    text = esc(row.get("summary") or row.get("location_text") or "")
    image = f'<div class="catalog-card__media-wrap"><img src="{media}" alt="" loading="lazy"></div>' if media else ""
    return (f'<a class="catalog-card podborki-catalog-card" href="/hotels/{esc(row["slug"])}/">'
            f'{image}<h3>{esc(row["title"])}</h3><p class="catalog-card__facts">{text}</p></a>')


STYLE = """
.ed-gallery{position:relative;overflow:hidden;border-radius:16px;background:#edf3ef}
.ed-gallery [hidden],[data-ed-group][hidden]{display:none!important}
.ed-gallery>img,.ed-gallery>video{display:block;width:100%;height:100%;object-fit:cover}
.ed-gallery.ed-detail{margin:0 auto 1.3rem;max-width:860px;aspect-ratio:16/10}
.ed-gallery.ed-detail>video{object-fit:contain;background:#142620}
.ed-gallery [data-ed-step],.ed-play{position:absolute;z-index:3;top:50%;transform:translateY(-50%);
display:grid;place-items:center;background:#122e28b8;color:#fff;width:34px;height:34px;
border-radius:50%;font:26px/1 system-ui;cursor:pointer;user-select:none}
.ed-gallery [data-ed-step="-1"]{left:6px}.ed-gallery [data-ed-step="1"]{right:6px}
.ed-play{left:50%;transform:translate(-50%,-50%);font-size:15px;pointer-events:none}
.ed-label{position:absolute;left:10px;bottom:10px;max-width:90%;z-index:2;
padding:5px 12px;font:600 12px/1.35 Manrope,sans-serif;overflow-wrap:anywhere;border-radius:30px}
.podborki-page .podborki-hero.ed-post-hero h1{font-size:clamp(22px,3vw,40px);line-height:1.2;overflow-wrap:anywhere}
.ed-post,.ed-content,.ed-hotel{min-width:0;overflow-wrap:anywhere}
.ed-hotel{margin-block:24px}.ed-hotel h2{margin-bottom:14px}
.ed-offer{white-space:pre-line;font-weight:650}.ed-content{margin:0 auto;max-width:860px}
.ed-content p,.ed-content h2{margin:1em 0;line-height:1.6}
.ed-general{margin-bottom:18px}.ed-section{margin-block:16px}
@media(max-width:520px){.ed-gallery [data-ed-step]{width:26px;height:28px}
.ed-label{left:4px;bottom:4px;font-size:10px;padding:3px 6px}}
"""

SCRIPT = """
(() => {
  function frame(event) {
    const button = event.target.closest('[data-ed-step]');
    if (!button || (event.type === 'keydown' && !['Enter',' '].includes(event.key))) return;
    event.preventDefault();
    event.stopPropagation();
    const gallery = button.closest('.ed-gallery');
    const items = [...gallery.querySelectorAll('img,video')];
    const index = items.findIndex(x => !x.hidden);
    const next = (index + Number(button.dataset.edStep) + items.length) % items.length;
    items.forEach((item, i) => {
      if (item.tagName === 'VIDEO' && i !== next) item.pause();
      if (item.tagName === 'VIDEO' && i === next && item.preload === 'none') item.preload = 'metadata';
      item.hidden = i !== next;
    });
    const play = gallery.querySelector('.ed-play');
    if (play) play.hidden = items[next].tagName !== 'VIDEO';
  }
  document.addEventListener('click', frame, true);
  document.addEventListener('keydown', frame, true);

  const filters = ['active-filters','selection-podborka-view','filter-empty'].map(x => document.getElementById(x)).filter(Boolean);
  const search = document.getElementById('catalog-name-search');
  const general = document.querySelector('.ed-general');
  function filter() {
    if (general) general.hidden = filters.some(el => !el.hidden) || Boolean(search?.value.trim());
  }
  const clock = new Intl.DateTimeFormat('sv-SE', {timeZone:'Europe/Moscow'});
  let lastDay;
  function refresh() {
    const day = clock.format(new Date());
    if (day === lastDay) return;
    lastDay = day;
    for (const node of document.querySelectorAll('[data-ed-through]')) {
      if (node.dataset.edThrough < day) {
        if (node.hasAttribute('data-ed-page')) {
          location.replace(node.dataset.edPage);
          return;
        }
        node.remove();
      }
    }
    for (const group of document.querySelectorAll('[data-ed-group]')) {
      if (!group.querySelector('a[href]')) group.remove();
    }
    filter();
  }
  if (general) {
    const watcher = new MutationObserver(filter);
    filters.forEach(x => watcher.observe(x, {attributes:true, attributeFilter:['hidden']}));
    search?.addEventListener('input', filter);
  }
  refresh();
  window.addEventListener('pageshow', refresh);
  document.addEventListener('visibilitychange', refresh);
  if (document.querySelector('[data-ed-through]')) setInterval(refresh, 15000);
})();
"""
