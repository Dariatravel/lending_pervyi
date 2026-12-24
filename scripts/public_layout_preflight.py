"""Ранняя проверка полного импорта Регин, без записи, сети и подстановок."""
import copy
from bs4 import BeautifulSoup

REGINA_SLUGS = frozenset(('regina-pervyy-korpus-otel-s-zavtrakami-4957', 'regina-otel-vtoroy-korpus-4987'))


def check_public_layout(page, incoming, slug, *, validator, render_prices):
    """Применяется только к полным DTO двух Регин, не к tariff-event v1.

    Блокировка любой дельты price markup консервативна: это не утверждение об
    ошибке ставок. Разрешение этой дельты — отдельное решение, не флаг обхода.
    """
    if slug not in REGINA_SLUGS or 'beach_text' not in incoming:
        return
    data = validator(copy.deepcopy(incoming), slug)
    for key, icon in (('guest_title', ''), ('guest_address', '📍'), ('beach_text', '🏖️'), ('capacity_text', '👥')):
        value = data.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Нет подтверждённого публичного поля: ' + key)
        if icon and not value.strip().removeprefix(icon.rstrip('️')).lstrip('️ ').strip():
            raise ValueError('Публичное поле содержит только значок: ' + key)
    existing = BeautifulSoup(page, 'html.parser').select('section#prices')
    if len(existing) != 1:
        raise ValueError('Нет единственного опубликованного блока цен')
    if data.get('prices') is None:
        raise ValueError('Пустой прайс полной карточки требует отдельного подтверждения')
    proposed = BeautifulSoup(render_prices(data['prices']), 'html.parser').select_one('section#prices')
    if str(existing[0]) != str(proposed):
        raise ValueError('Изменение блока цен полной карточкой требует отдельного подтверждения')
