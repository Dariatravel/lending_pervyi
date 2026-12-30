"""Регрессия Watch 52807638950. Рабочие страницы не читаются и не записываются."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import resort_facts as facts
import resort_pages as pages


@pytest.fixture(params=[
    (1063, "tis-kottedzhi-u-zapovednika-3372"),
    (1064, "tis-mini-otel-u-zapovednika-3381"),
])
def tis(request, tmp_path, monkeypatch):
    number, slug = request.param
    snapshot = tmp_path / "catalog-snapshot.json"
    row = dict(id=number, slug=slug, title="ТИС", city="Лдзаа", details={})
    snapshot.write_text(json.dumps(dict(listings=[row], listings_total=1, generated_at="2026-12-30")))
    monkeypatch.setattr(facts, "SNAPSHOT_PATH", snapshot)
    monkeypatch.setattr(facts, "_catalog", lambda stamp: ({slug: row}, "2026-12-30"))
    monkeypatch.setattr(facts, "load_hidden_slugs", set)
    layout = tmp_path / "hotel-public-layout" / (slug + ".json")
    layout.parent.mkdir()
    card = SimpleNamespace(href=f"/hotels/{slug}/", title="ТИС",
                           filters={"city": {"ldzaa"}, "food": {"cafe"}})
    return card, layout


@pytest.mark.parametrize("meal", ["Кафе нет", "Кафе рядом", "Кафе на территории не работает"])
def test_no_onsite_cafe(tis, meal):
    card, layout = tis
    layout.write_text(json.dumps({"conditions": {"Питание": meal}}))
    assert not {"cafe", "own_cafe"} & facts.facts(card)["tags"]


def test_preserve_cafe_link(tis, tmp_path, monkeypatch):
    card, layout = tis
    layout.write_text(json.dumps({"conditions": {"Питание": "Кафе на территории"}}))
    tags = facts.facts(card)["tags"]
    assert "cafe" in tags
    assert not {"own_cafe", "breakfast", "meal"} & tags
    page = tmp_path / card.href.strip("/") / "index.html"
    page.parent.mkdir(parents=True)
    links = [("Всё жильё в Лдзаа", "/podborki/ldzaa-vse-varianty/"),
             ("С кафе", "/podborki/pitanie-v-otele-ili-svoe-kafe/")]
    page.write_text("<main>" + pages.MARK + pages.nav(links) + "<!-- /resort-selection --></main>")
    (tmp_path / "data").mkdir()
    (tmp_path / "data/objects-map-points.json").write_text('{"points":[]}')
    monkeypatch.setattr(pages, "ROOT", tmp_path)
    monkeypatch.setattr(pages, "render", lambda *args: "")
    monkeypatch.setattr(pages, "published", lambda path: ([], None))
    monkeypatch.setattr(pages, "price_for", lambda row: dict(text="", amount=None, rates=[]))
    gen = SimpleNamespace(SNAPSHOT_PATH=facts.SNAPSHOT_PATH, PODBORKI_DIR=tmp_path / "podborki",
                          card_sort_key=lambda c: c.title, href_slug=lambda url: url.split("/")[-2])
    for _ in range(2):
        pending = {gen.PODBORKI_DIR / slug / "index.html": '<main><h1>Тест</h1></main>'
                   for slug in pages.GENERAL}
        pending[gen.PODBORKI_DIR / "pitanie-v-otele-ili-svoe-kafe/index.html"] = (
            f'<main><h1>Кафе</h1><a class="catalog-card podborki-catalog-card" href="{card.href}"></a></main>'
        )
        pages.build(gen, [card], pending, [], [])
        assert page not in pending


def test_missing_cafe_filter(tis):
    card, layout = tis
    card.filters["food"].clear()
    layout.write_text(json.dumps({"conditions": {"Питание": "Кафе на территории"}}))
    assert "cafe" not in facts.facts(card)["tags"]
