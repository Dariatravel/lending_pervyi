"""Add verified WebP choices before lazy-loading markup is generated on Yandex."""
import re
import sys
from html.parser import HTMLParser
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from hotel_photos import ensure_photos, inventory, photo_key, srcset
from media_urls import LEGACY_MEDIA_BASE
from yandex_storage import _s3_client

HERO = "(max-width: 720px) 92vw, 620px"
THUMB = "(max-width: 760px) 94px, 180px"
GRID = "(max-width: 720px) 92vw, (max-width: 1180px) 45vw, 520px"


class PagePhotos(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=False)
        self.html = html
        self.lines = [0]
        self.divs = []
        self.tags = []
        self.keys = set()
        for line in html.splitlines(keepends=True):
            self.lines.append(self.lines[-1] + len(line))
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "div":
            self.divs.append(set((values.get("class") or "").split()))
            return
        preload = tag == "link" and values.get("rel") == "preload" and values.get("as") == "image"
        if tag not in ("img", "source") and not preload:
            return
        key = values.get("data-crm-original-key")
        url = values.get("href") if preload else values.get("src")
        if key:
            url = LEGACY_MEDIA_BASE + "/" + key
        # Legacy picture/source and preload tags can point directly at a
        # size that disappeared. Drop those hints if repair failed.
        choice = (values.get("srcset") if tag == "source" else url) or ""
        if tag == "source" or preload:
            jpg = re.sub(r"-(?:480|960|1440)\.webp$", ".jpg", choice)
            if jpg != choice and photo_key(jpg):
                line, column = self.getpos()
                self.tags.append((self.lines[line-1] + column, photo_key(jpg), tag, values,
                                  self.get_starttag_text(), None))
                return
            if tag == "source":
                return
        key = photo_key(url or "")
        if not key:
            return
        self.keys.add(key)
        sizes = GRID
        if preload or any("hotel-card__main-photo" in classes for classes in self.divs):
            sizes = HERO
        elif any("hotel-card__thumbs" in classes for classes in self.divs):
            sizes = THUMB
        line, column = self.getpos()
        offset = self.lines[line - 1] + column
        self.tags.append((offset, key, tag, values, self.get_starttag_text(), sizes))

    def handle_endtag(self, tag):
        if tag == "div" and self.divs:
            self.divs.pop()

    def render(self, ready):
        html = self.html
        for offset, key, tag, values, raw, sizes in reversed(self.tags):
            prefix = "image" if tag == "link" else ""
            if key not in ready:
                if sizes is None and key in self.keys:
                    html = html[:offset] + html[offset + len(raw):]
                elif prefix+"srcset" in values:
                    # Do not advertise missing variants, even on an old page.
                    attrs = "".join(" " + name + (f'="{escape(val)}"' if val is not None else "")
                                    for name, val in values.items()
                                    if name not in (prefix+"srcset", prefix+"sizes"))
                    html = html[:offset] + "<" + tag + attrs + ">" + html[offset + len(raw):]
                continue
            if sizes is None or prefix+"srcset" in values:
                continue
            attrs = f' {prefix}srcset="{srcset(ready[key])}"'
            if prefix+"sizes" not in values:
                attrs += f' {prefix}sizes="{sizes}"'
            pos = offset + 1 + len(tag)
            html = html[:pos] + attrs + html[pos:]
        return html


def main():
    targets = [ROOT / "index.html"]
    for folder in ("hotels", "kvartira"):
        targets.extend((ROOT / folder).glob("*/index.html"))
    pages = {path: PagePhotos(path.read_text()) for path in targets}
    keys = set().union(*(p.keys for p in pages.values()))
    client = _s3_client()
    try:
        available = inventory(client, {k.split("/")[1] for k in keys})
    except Exception as exc:
        print(f"::warning::Нет списка фото ({type(exc).__name__}), оставлена исходная разметка")
        return
    ready = ensure_photos(client, keys, available)
    print(f"WebP готовы для {len(ready)} из {len(keys)} фото", flush=True)
    if len(ready) < len(keys):
        print(f"::warning::Оставлены резервные ссылки для {len(keys)-len(ready)} фото")
    for path, page in pages.items():
        html = page.render(ready)
        if html != page.html:
            path.write_text(html)


if __name__ == "__main__":
    main()
