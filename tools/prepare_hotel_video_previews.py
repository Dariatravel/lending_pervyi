"""Prepare hotel HTML for first paint and version gallery assets by their contents."""
import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GALLERIES = {"media-grid", "hotel-card__gallery", "comment-media-grid", "comment-review-grid", "hotel-media-section"}
VOID = set("area base br col embed hr img input link meta param source track wbr".split())


class HotelPreview(HTMLParser):
    def __init__(self, page, versions):
        super().__init__(convert_charrefs=False)
        self.page = page
        self.versions = versions
        self.offsets = [0]
        for line in page.splitlines(keepends=True):
            self.offsets.append(self.offsets[-1] + len(line))
        self.stack = []
        self.edits = []
        self.marked_embeds = set()

    def source_offset(self):
        line, column = self.getpos()
        return self.offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        start = self.source_offset()
        raw = self.get_starttag_text()
        attr = {"script": "src", "link": "href"}.get(tag)
        if attr:
            url = values.get(attr) or ""
            m = re.fullmatch(r'((?:\.\./|\./|/)*(scripts\.min\.js|styles\.min\.css))(?:\?(.*))?', url)
            if m:
                params = [x for x in (m[3] or "").split("&") if x and not x.startswith("v=")]
                params.append("v=" + self.versions[m[2]])
                target = m[1] + "?" + "&amp;".join(params)
                self.edits.append((start, len(raw), re.sub(r'(\s' + attr + r'=["\x27])[^"\x27]*', lambda x: x[1] + target, raw, count=1, flags=re.I)))
        classes = set((values.get("class") or "").split())
        ancestors = set().union(*(entry[1] for entry in self.stack))
        wrap = False
        if tag == "video" and GALLERIES & ancestors and "hotel-video-tile" not in ancestors:
            embed = next((e for e in reversed(self.stack) if "video-embed" in e[1]), None)
            if embed:
                _, _, offset, markup, _ = embed
                if offset not in self.marked_embeds:
                    self.marked_embeds.add(offset)
                    self.edits.append((offset, len(markup), re.sub(r'(\sclass=["\x27])', r'\1hotel-video-tile ', markup, count=1)))
            else:
                self.edits.append((start, 0, '<span class="hotel-video-tile">'))
                wrap = True
        if tag not in VOID:
            self.stack.append((tag, classes, start, raw, wrap))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                if self.stack[i][4]:
                    end = self.page.index(">", self.source_offset()) + 1
                    self.edits.append((end, 0, "</span>"))
                del self.stack[i:]
                return


def prepare(page, versions):
    parser = HotelPreview(page, versions)
    parser.feed(page)
    parser.close()
    for start, length, replacement in reversed(sorted(parser.edits, key=lambda edit: edit[0])):
        page = page[:start] + replacement + page[start + length:]
    return page


def asset_versions():
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()[:16]
            for name in ("styles.min.css", "scripts.min.js")}


if __name__ == "__main__":
    versions = asset_versions()
    for path in (ROOT / "hotels").glob("*/index.html"):
        source = path.read_text()
        result = prepare(source, versions)
        if source != result:
            path.write_text(result)
