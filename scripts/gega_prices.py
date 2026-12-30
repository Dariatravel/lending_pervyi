"""Legacy source parser for offline checks. Guest pages only use live rates."""
from __future__ import annotations

import re

if __package__:
    from .shambala_prices import apply_to_page_html as apply_live_prices
else:
    from shambala_prices import apply_to_page_html as apply_live_prices

SLUG = 'gega-otel-s-basseynom-i-zavtrakami-5510'
ROOMS = {
    'Стандарт без балкона', 'Стандарт с раздельными кроватями без балкона',
    'Стандарт с выходом к бассейну', 'Большой стандарт с выходом к бассейну',
    'Стандарт с балконом', 'Делюкс с балконом', 'Полулюкс с балконом',
    'Семейный полулюкс с балконом', 'Люкс',
}


def parse_lines(lines):
    periods, notes = [], []
    current = None
    for value in lines:
        line = value.strip()
        if not line or line == 'Цены с 30 апреля:':
            continue
        meal = re.search(r'\s+(?:-\s*)?с\s+завтрак.*$', line, re.I)
        if re.match(r'^[СC]\s+\d', line) and '₽' not in line:
            title = line[:meal.start()].strip(' -–') if meal else line
            food = meal.group().strip(' -–').replace('. Новый год 🎄', '') if meal else ''
            if 'Новый год' in line and 'Новый год' not in title:
                title += ' · Новый год'
            current = {'title': title, 'food': food, 'rows': []}
            periods.append(current)
            continue
        match = re.fullmatch(r'(\d[\d \u00a0]*)\s*₽\s*[-–]\s*(.+)', line)
        if match and match[2] in ROOMS:
            if current is None:
                raise ValueError('Gega tariff without period')
            room = match[2]
            if any(row['room'] == room for row in current['rows']):
                raise ValueError('Gega duplicate room in period')
            current['rows'].append({'room': room, 'amount': int(match[1].replace(' ', '').replace('\u00a0', '')),
                                    'guests': 3 if room.startswith(('Семейный полулюкс', 'Люкс')) else 2})
        else:
            # Never silently classify a new room or malformed tariff as an extra.
            if match and not re.match(r'Дети\b|ужин\b', match[2], re.I):
                raise ValueError('Unknown Gega tariff line')
            notes.append(line)
    if not periods or any(len(p['rows']) != 8 or not p['food'] for p in periods):
        raise ValueError('Incomplete Gega tariff period')
    return periods, notes


def apply_to_page_html(page_html: str, slug: str) -> str:
    return apply_live_prices(page_html, slug) if slug == SLUG else page_html
