"""Чистый обработчик подтверждённого сохранения цен; без сети и публикации."""
import copy
import re
from bs4 import BeautifulSoup
try:
    from .kira_public_export import HOTELS_BY_SLUG, TagEnd, render_prices, validate
except ImportError:
    from kira_public_export import HOTELS_BY_SLUG, TagEnd, render_prices, validate


def prepare_update(page, previous, incoming, *, expected_previous_prices, price_source=None):
    """Обновляет только #prices. Вызывающая сторона обеспечивает транзакцию/CAS."""
    slug = previous.get('slug')
    if price_source != 'card' or slug not in HOTELS_BY_SLUG or previous.get('prices') is None:
        raise ValueError('Объект ещё не получает тарифы из карточки')
    if previous['prices'] != expected_previous_prices:
        raise ValueError('Цены уже изменились: требуется повторное чтение')
    old, new = copy.deepcopy(previous), copy.deepcopy(incoming)
    validate(old, slug)
    validate(new, slug)
    if new['prices'] is None:
        raise ValueError('Событие не содержит опубликованный тариф')
    def line_key(value):
        return re.sub(r"\s+", "", value).replace("–", "-").replace("—", "-")
    for group in new['prices']['groups']:
        if group['mode'] == 'text':
            visible = {line_key(line) for line in group['freeText'].splitlines()}
            for row in group['rows']:
                key = " - ".join(filter(None, ((row['amount'] + '₽') if row['amount'] else '', row['period'])))
                if key and line_key(key) not in visible:
                    raise ValueError('Текстовый режим скрывает строки тарифов')
    sections = BeautifulSoup(page, 'html.parser').select('section#prices')
    if len(sections) != 1:
        raise ValueError('Не найден единственный блок цен')
    section = sections[0]
    offsets = [0] + [m.end() for m in re.finditer('\n', page)]
    start = offsets[section.sourceline - 1] + section.sourcepos
    end = TagEnd(page[start:], 'section').end
    if end is None:
        raise ValueError('Блок цен не закрыт')
    updated = page[:start] + render_prices(new['prices']) + page[start + end:]
    snapshot = copy.deepcopy(previous)
    snapshot['prices'] = copy.deepcopy(new['prices'])
    return updated, snapshot


def event_decision(event, state, *, hotel_id, slug):
    """Порядок уже аутентифицированных событий. Ничего не записывает."""
    if state.get('price_source') != 'card':
        raise ValueError('Действующий источник не card')
    required = {'schema_version', 'type', 'event_id', 'hotel_id', 'slug', 'source',
                'previous_revision', 'revision', 'saved_at', 'prices'}
    if set(event) != required or event['schema_version'] != 1 or event['type'] != 'hotel.card_tariffs.saved':
        raise ValueError('Неизвестный формат события')
    if event['source'] != 'card' or event['hotel_id'] != hotel_id or event['slug'] != slug:
        raise ValueError('Неверный источник или привязка отеля')
    from uuid import UUID
    from datetime import datetime
    UUID(event['event_id'])
    stamp = datetime.fromisoformat(event['saved_at'].replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('Время события должно содержать часовой пояс')
    for key in ('revision', 'previous_revision'):
        if type(event[key]) is not int or event[key] < 0:
            raise ValueError('Неверная ревизия')
    if type(state.get('revision')) is not int or state['revision'] < 0:
        raise ValueError('Нет согласованной базовой ревизии')
    if event['prices'] is None:
        raise ValueError('Отсутствует полный тариф')
    if event['revision'] != event['previous_revision'] + 1:
        raise ValueError('Неверная последовательность ревизий события')
    if event['revision'] < state['revision']:
        return 'stale'
    if event['revision'] == state['revision']:
        if event['prices'] != state.get('prices') or (not state.get('reconciled') and event['event_id'] != state.get('event_id')):
            raise ValueError('Конфликт уже принятой ревизии')
        return 'duplicate'
    if event['previous_revision'] != state['revision']:
        return 'reconcile'
    return 'apply'


def prepare_recovery(page, previous, incoming, *, applied_revision, snapshot_revision, price_source=None):
    """Подготовка после пропущенного события: только доверенный полный снимок."""
    if type(applied_revision) is not int or type(snapshot_revision) is not int or applied_revision < 0:
        raise ValueError('Нет согласованной ревизии для восстановления')
    if snapshot_revision <= applied_revision:
        raise ValueError('Плановый снимок не новее опубликованного')
    return prepare_update(page, previous, incoming, expected_previous_prices=previous.get('prices'), price_source=price_source)


def prepare_event(page, previous, event, state):
    """Адаптер конверта в чистую подготовку HTML, снимка и receipt."""
    decision = event_decision(event, state, hotel_id=previous['hotel_id'], slug=previous['slug'])
    if decision != 'apply':
        return {'decision': decision}
    incoming = copy.deepcopy(previous)
    incoming['prices'] = copy.deepcopy(event['prices'])
    updated, snapshot = prepare_update(page, previous, incoming,
        expected_previous_prices=state['prices'], price_source=state['price_source'])
    return {'decision': 'apply', 'page': updated, 'snapshot': snapshot,
            'state': {'revision': event['revision'], 'event_id': event['event_id'],
                      'prices': copy.deepcopy(event['prices']), 'price_source': 'card'}}


def recovery_receipt(revision, prices):
    """Публиковать атомарно с подготовленным результатом восстановления."""
    if type(revision) is not int or revision < 0:
        raise ValueError('Неверная ревизия')
    return {'revision': revision, 'prices': copy.deepcopy(prices),
            'event_id': None, 'reconciled': True, 'price_source': 'card'}
