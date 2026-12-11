"""Подставить гостевую вместимость в готовый HTML перед загрузкой сайта."""
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
API = 'https://abhazbereg.online/api/public/hotel-capacity'
PENDING = 'Вместимость уточняется'
LOCATION = re.compile(r'(<p class="location">)(.*?)(</p>)', re.S)
FACTS = re.compile(r'(<p class="catalog-card__facts">)(.*?)(</p>)', re.S)
CARD = re.compile(r'<a\b[^>]*\bclass="catalog-card"[^>]*>.*?</a>', re.S)
HOTEL = re.compile(r'href="/hotels/([a-z0-9-]+)/"')
CLAIM = re.compile(r'(?:\s*с\s+возможностью\s+)?(?:размещения|размещение|вместимость(?:ю)?)\s*[:–-]?\s*(?:от\s+\d+\s+)?(?:до\s+)?\d+(?:\s*[-–/]\s*\d+)?(?:-?х)?\s+чел(?:овек[аи]?)?\b', re.I)


def label(count):
    if count is None:
        return PENDING
    word = 'человека' if count % 10 == 1 and count % 100 != 11 else 'человек'
    # После «до» числительное управляет родительным падежом.
    return f'Размещение до {count} {word}'


def facts(match, text):
    lines = re.split(r'<br\s*/?>', match[2], flags=re.I)
    lines = [line for line in lines if line.strip() and not line.lstrip().startswith('👥')]
    lines.append('👥 ' + text)
    return match[1] + '<br>'.join(lines) + match[3]


def hotel_page(page, count):
    location = LOCATION.search(page)
    if not location:
        return page
    text = label(count)
    old = [line.strip()[1:].strip() for line in re.split(r'<br\s*/?>', location[2], flags=re.I)
           if line.strip().startswith('👥')]
    page = LOCATION.sub(lambda m: facts(m, text), page, count=1)
    # Шапка, поисковое описание и микроразметка используют одну исходную фразу.
    head, sep, body = page.partition('</head>')
    for phrase in old:
        if phrase.rstrip('.'):
            head = re.sub(re.escape(phrase.rstrip('.')), lambda _: text, head, flags=re.I)
    if count is None:
        # Убираем неподтверждённое обещание из описательных абзацев и преимуществ.
        # Тарифы за определённое число гостей сохраняют свой первоначальный смысл.
        def prose(m):
            snippet = m[0]
            if re.search(r'₽|\bруб\b|\bцен[аыуе]\b', snippet, re.I):
                return snippet
            return CLAIM.sub(lambda hit: '' if hit[0].lstrip().lower().startswith('с возможностью') else PENDING, snippet)
        body = re.sub(r'<(?:p|li)\b[^>]*>[^<>]*</(?:p|li)>', prose, body, flags=re.I)
        head = CLAIM.sub(PENDING, head)
    return head + sep + body


def catalog_page(page, capacities):
    def card(m):
        source = m[0]
        slug = HOTEL.search(source.partition('>')[0])
        if not slug or slug[1] not in capacities:
            return source
        text = label(capacities[slug[1]])
        return FACTS.sub(lambda f: facts(f, text), source)
    return CARD.sub(card, page)


def load(slugs):
    result = {}
    for i in range(0, len(slugs), 25):
        chunk = slugs[i:i + 25]
        url = API + '?' + urlencode({'slug': chunk}, doseq=True)
        for attempt in range(3):
            try:
                with urlopen(url, timeout=25) as response:
                    batch = json.load(response)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2 ** attempt)
        if not isinstance(batch, dict) or set(batch) != set(chunk) or any(
                v is not None and (type(v) is not int or v < 1) for v in batch.values()):
            raise ValueError('Некорректный ответ о вместимости')
        result.update(batch)
    return result


def main():
    hotels = {p.parent.name: p for p in (ROOT / 'hotels').glob('*/index.html')
              if LOCATION.search(p.read_text(encoding='utf-8'))}
    if not hotels:
        raise ValueError('Не найдены гостевые страницы')
    capacities = load(sorted(hotels))
    index = ROOT / 'data/catalog-index.json'
    catalog = json.loads(index.read_text(encoding='utf-8'))
    for row in catalog['listings']:
        if row.get('source_kind') == 'hotel':
            count = capacities.get(row.get('slug'))
            row['capacity_text'] = label(count)
            if count is None and isinstance(row.get('summary'), str):
                row['summary'] = CLAIM.sub(PENDING, row['summary'])
    index.write_text(json.dumps(catalog, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    for slug, path in hotels.items():
        old = path.read_text(encoding='utf-8')
        new = hotel_page(old, capacities[slug])
        if new != old:
            path.write_text(new, encoding='utf-8')
    for path in [ROOT / 'index.html', *ROOT.glob('*/index.html'), *(ROOT / 'podborki').glob('*/index.html')]:
        old = path.read_text(encoding='utf-8')
        new = catalog_page(old, capacities)
        if new != old:
            path.write_text(new, encoding='utf-8')
    print(f'Проверена вместимость на {len(hotels)} страницах')


if __name__ == '__main__':
    main()
