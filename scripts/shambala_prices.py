"""Build the booking-system form without publishing an archived price list."""
from bs4 import BeautifulSoup, NavigableString

if __package__:
    from .external_rates import GEGA, LIVE_HOTELS
    from .hotel_guest_controls import attach_controls
else:
    from external_rates import GEGA, LIVE_HOTELS
    from hotel_guest_controls import attach_controls

SLUG = 'shambala-eko-otel-na-beregu-morya-s-basseynom-5520'


def apply_to_page_html(page_html, slug):
    hotel = LIVE_HOTELS.get(slug)
    if not hotel:
        return page_html
    soup = BeautifulSoup(page_html, 'html.parser')
    grid = soup.select_one('.hotel-site-concept__detail-grid')
    if not grid:
        raise ValueError(f'Нет места для актуальных цен {slug}')
    # A previous export or a partial Telegram update can leave two sections.
    for old in soup.select('#prices, section.hotel-price-section'):
        before, after = old.previous_sibling, old.next_sibling
        if (isinstance(before, NavigableString) and isinstance(after, NavigableString)
                and not before.strip() and not after.strip()):
            before.extract()
        old.decompose()
    if slug == GEGA:
        for node in soup.select('script[data-gega-prices], .gega-original-image'):
            node.decompose()
        for block in soup.select('#supplemental-comments, #room-overviews'):
            for card in block.select('.room-overview-card'):
                heading = card.find('h3')
                if heading and heading.get_text(strip=True).lower().startswith('цены'):
                    card.decompose()
            if not block.select('.room-overview-card'):
                block.decompose()
    section = BeautifulSoup('''<section id="prices" class="section hotel-price-section gega-prices">
      <article class="card gega-live" data-hotel="shambala">
      <h2>Актуальные цены на выбранную ночь</h2>
      <p>Стоимость номера за одну ночь для 2 взрослых без детей. Для другого состава гостей обратитесь к менеджеру.</p>
      <div class="gega-price-picker"><label for="shambala-night">Дата ночи проживания</label>
      <input id="shambala-night" type="date" disabled></div>
      <div class="gega-price-picker"><label for="shambala-meal">Питание</label>
      <select id="shambala-meal" data-live-meal disabled><option value="">Любое питание</option></select></div>
      <p data-gega-status role="status">Загружаем цены отеля…</p>
      <div data-gega-live-table></div>
      <p class="gega-price-note">Показываем самую низкую цену для выбранного питания. Название тарифа указано рядом с ценой. В тарифах с пометкой «Завтрак включён» он входит в указанную цену.</p>
      <p class="gega-price-note">Окончательную стоимость поездки и условия бронирования подтвердит менеджер.</p>
      <noscript>Для просмотра актуальных цен включите JavaScript или напишите менеджеру.</noscript>
      </article>
      </section>''', 'html.parser').section
    grid.insert(0, section)
    prefix = 'gega' if hotel == 'gega' else 'shambala'
    for name in ('prices', 'live'):
        marker = f'data-{prefix}-{name}'
        if not soup.select_one('link[' + marker + ']'):
            href = '/assets/gega-live-prices-v1.css' if name == 'live' else '/assets/gega-prices-v1.css'
            soup.head.append(soup.new_tag('link', attrs={'rel': 'stylesheet', 'href': href, marker: ''}))
    marker = f'data-{prefix}-live'
    if not soup.select_one('script[' + marker + ']'):
        soup.body.append(soup.new_tag('script', attrs={'defer': '', marker: ''}))
    live = section.select_one('.gega-live')
    if hotel == 'gega':
        live.select_one('label[for="shambala-meal"]').parent.decompose()
        live.select_one('.gega-price-note').string = 'Питание зависит от тарифа. Уточните условия у менеджера.'
    if hotel != 'shambala':
        for field in ('night', 'meal'):
            element = live.select_one(f'#shambala-{field}')
            if element:
                element['id'] = f'{hotel}-{field}'
                live.select_one(f'label[for="shambala-{field}"]')['for'] = element['id']
    attach_controls(soup, live, hotel)
    if hotel == 'stolitsa':
        live.find('p').string = 'Стоимость за одну ночь для двух взрослых без детей. Для другого состава гостей уточните цену у менеджера.'
        live.select_one('.hotel-guest-grid')['hidden'] = ''
        live.select_one('.hotel-guest-grid')['style'] = 'display:none'
        live.select_one('.gega-price-note').string = 'Питание указано, когда оно подтверждается названием тарифа.'
    return str(soup)
