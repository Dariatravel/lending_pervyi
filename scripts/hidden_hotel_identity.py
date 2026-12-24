"""Точечное распознавание скрытого Лазурита Сухум до побочных действий синка."""
from __future__ import annotations

import html
import math
import re
import unicodedata
from urllib.parse import unquote
from typing import Any

from listing_visibility import load_hidden_slugs

LAZURIT_SUHUM_SLUG = 'lazurit-suhum-otel-s-basseynom-i-zavtrakami-5414'
LAZURIT_SUHUM_ID = 5414
LAZURIT_LDZAA_ID = 2583
# Публичный пост abhazbooking/5414, проверен 24.12.2026.
LAZURIT_SUHUM_COORDS = (42.879091, 41.098381)
_COORD_PAIR = re.compile(r'(?<![\d.])(-?\d{1,3}\.\d{4,})\s*[,; ]\s*(-?\d{1,3}\.\d{4,})(?![\d.])')


def _words(value: Any) -> str:
    text = html.unescape(unicodedata.normalize('NFKC', str(value or '').replace('№', ' '))).casefold().replace('ё', 'е')
    return re.sub(r'[^a-zа-я0-9]+', ' ', text).strip()


def _near_lazurit(location: str) -> bool:
    decoded = unquote(location)
    for match in _COORD_PAIR.finditer(decoded):
        lat, lon = map(float, match.groups())
        if re.search(r'\bll\s*=\s*$', decoded[:match.start()], re.I):
            lat, lon = lon, lat  # Yandex ll=longitude,latitude.
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        ref_lat, ref_lon = LAZURIT_SUHUM_COORDS
        dlat = math.radians(lat - ref_lat)
        dlon = math.radians(lon - ref_lon)
        value = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat)) * math.cos(math.radians(ref_lat)) * math.sin(dlon / 2) ** 2
        distance = 2 * 6371000 * math.asin(math.sqrt(min(1.0, value)))
        if distance <= 30:
            return True
    return False


def hidden_hotel_identity_slug(*, source_kind: str, source_id: Any, title: Any,
                               location: Any = '', hidden_slugs: set[str] | None = None) -> str | None:
    """Без записи/сети. Правило действует лишь пока канонический 5414 скрыт.

    Новый ID без бренда Лазурит не скрываем по одному адресу/координатам.
    Полное переименование с новым ID требует отдельного подтверждения.
    """
    if source_kind != 'hotel':
        return None
    hidden = load_hidden_slugs() if hidden_slugs is None else hidden_slugs
    if LAZURIT_SUHUM_SLUG not in hidden:
        return None
    numeric_id = str(source_id).strip()
    if not numeric_id.isdecimal():
        return None
    message_id = int(numeric_id)
    if message_id == LAZURIT_SUHUM_ID:
        return LAZURIT_SUHUM_SLUG
    if message_id == LAZURIT_LDZAA_ID:
        return None
    name = set(_words(title).split())
    address = _words(location)
    address_words = set(address.split())
    # Два явно других объекта: не переносим исключение по общему бренду/улице.
    if {'лдзаа', 'ldzaa'} & (name | address_words):
        return None
    if ({'терра', 'terra'} & name) and ({'ривьера', 'ривера', 'riviera', 'rivera'} & name):
        return None
    if not {'лазурит', 'lazurit'} & name:
        return None
    if {'сухум', 'сухуми', 'suhum', 'sukhumi', 'sukhum'} & name:
        return LAZURIT_SUHUM_SLUG
    raw_address = html.unescape(unicodedata.normalize('NFKC', str(location or '').replace('№', ' '))).casefold()
    # Не теряем разделители: 2А/1, 2А-Б и корпус после 2А — другой/неясный адрес.
    house = re.search(
        r'\b(?:морская|morskaya)\b[\s,;]*(?:(?:дом|house|д)\.?\s*)?2\s*[аa]'
        r'(?!\w|\s*[/\\\-–—]|\s*[,;]?\s*(?:корпус|корп\.|к\.|строение|стр\.|\.\s*\d))',
        raw_address,
    )
    exact_address = bool({'дранда', 'dranda'} & address_words) and house is not None
    if exact_address or _near_lazurit(str(location or '')):
        return LAZURIT_SUHUM_SLUG
    return None
