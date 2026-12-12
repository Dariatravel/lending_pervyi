import assert from "node:assert/strict";
import { test } from "node:test";
import { appendPublishedCrmMedia, openVirtualTour } from "../../assets/crm-catalog-media.mjs";

const el = () => ({
  children: [], dataset: {}, classList: { contains: () => false },
  append(...children) { this.children.push(...children); },
  appendChild(child) { this.append(child); },
  get childElementCount() { return this.children.length; },
  setAttribute(name, value) { this[name] = value; },
});

test("loads listed public media once and preserves the existing gallery", async () => {
  const anchor = el();
  const existing = el();
  existing.dataset.crmMediaId = "already";
  anchor.after = section => anchor.append(section);
  globalThis.document = {
    createElement: el,
    querySelector: () => ({ querySelector: () => anchor, querySelectorAll: () => [existing] }),
  };
  globalThis.window = { location: { pathname: "/hotels/test" } };
  const key = "media/photobank/" + "a".repeat(36) + "/web-v1/" + "b".repeat(64) + ".webp";
  globalThis.fetch = async url => {
    assert.match(url, /crm-catalog\/v1\/hotels\/test\.json$/);
    return { ok: true, json: async () => [
      { id: "already", kind: "photo", key },
      { id: "new", kind: "photo", key },
      { id: "untrusted", kind: "photo", key: "https://example.test/other.webp" },
    ] };
  };
  await appendPublishedCrmMedia();
  const [heading, grid] = anchor.children[0].children;
  assert.equal(heading.textContent, "Фото и видео отеля");
  assert.deepEqual(grid.children.map(figure => figure.dataset.crmMediaId), ["new"]);
  assert.equal(grid.children[0].children[0].loading, "lazy");
});

test("virtual tour creates one iframe even if clicked more than once", () => {
  globalThis.document = { createElement: el };
  const wrap = el();
  wrap.getAttribute = key => key === "data-tour-url" ? "https://example.test/tour" : null;
  const button = { closest: () => wrap };
  openVirtualTour(button);
  openVirtualTour(button);
  assert.equal(wrap.childElementCount, 1);
  assert.equal(wrap.children[0].src, "https://example.test/tour");
});
