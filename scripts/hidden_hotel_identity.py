"""Распознавание скрытых объектов до побочных действий синка."""
from __future__ import annotations

import html
import math
import re
import unicodedata
from urllib.parse import unquote
from typing import Any

from listing_visibility import load_hidden_slugs

AKIRTAVA_FLAT = 'akirtava-kvartira-3k-suhum-931'
MIMOZA_FLAT = 'mimoza-3k-kvartira-1499'
TIHAYA_HOTEL = 'tihaya-obitel-dom-pod-klyuch-4230'
TIHAYA_FLAT = 'tihaya-obitel-dom-pod-klyuch-1477'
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
                               location: Any = '', topic_id: int | None = None,
                               hidden_slugs: set[str] | None = None) -> str | None:
    """Ручные исключения действуют только пока объект в списке скрытых."""
    if source_kind not in {'hotel', 'kvartira'}:
        return None
    hidden = load_hidden_slugs() if hidden_slugs is None else hidden_slugs
    numeric_id = str(source_id).strip()
    if not numeric_id.isdecimal():
        return None
    message_id = int(numeric_id)
    # Номера постов уникальны только внутри канала.
    is_hotel = source_kind == 'hotel'
    # Старое объявление abhazbooking/1227 может попасть в точечный импорт независимо от даты.
    if is_hotel and message_id == 1227 and AKIRTAVA_FLAT in hidden:
        return AKIRTAVA_FLAT
    if not is_hotel and AKIRTAVA_FLAT in hidden:
        # 931 — суффикс URL. У квартиры пост 923 в теме 484.
        if message_id == 923 or str(topic_id) == '484':
            return AKIRTAVA_FLAT
        name = _words(title)
        address = unicodedata.normalize('NFKC', str(location or '').replace('№', ' ')).casefold()
        if (re.search(r'\bакиртава\b', name)
                and re.search(r'\b3\s*к(?:омн(?:атная)?)?\b', name)
                and re.search(r'\bсухуми?\b', _words(address))
                and re.search(r'\bакиртава[\s,;]*(?:(?:дом|д)\.?\s*)?38(?!\w|\s*[/–—-])', address)):
            return AKIRTAVA_FLAT
    if not is_hotel and MIMOZA_FLAT in hidden:
        if message_id == 1499 or topic_id == 1498:
            return MIMOZA_FLAT
        # Новая тема: проверяем и название, и точный адрес квартиры в Пицунде.
        address = unicodedata.normalize('NFKC', str(location or '').replace('№', ' ')).casefold()
        name = _words(title)
        if (re.search(r'\bмимоза\b', name)
                and re.search(r'\b3\s*к(?:омн(?:атная)?)?\b', name)
                and 'пицунда' in _words(address).split()
                and re.search(r'\bагрба[\s,;]*(?:(?:дом|д)\.?\s*)?23\s*/\s*1(?!\w|\s*[/–—-])', address)):
            return MIMOZA_FLAT
    tihaya = TIHAYA_HOTEL if is_hotel else TIHAYA_FLAT
    if tihaya in hidden:
        if is_hotel and message_id == 4230:
            return tihaya
        # В квартирной теме при замене сообщения сохраняется ID темы.
        if not is_hotel and (message_id == 1477 or topic_id == 1476):
            return tihaya
        # Перевыкладка с новым ID. Одного совпадения названия недостаточно.
        address = unicodedata.normalize('NFKC', str(location or '').replace('№', ' ')).casefold()
        if (re.search(r'\bтихая обитель\b', _words(title))
                and re.search(r'\bсухуми?\b', _words(location))
                and re.search(r'\bпхазария[\s,;]*(?:(?:дом|д)\.?\s*)?7'
                              r'(?!\w|\s*[/–—-]|\s*[,;]?\s*(?:корп|стр\.|к\.|строение|\.\s*\d))', address)):
            return tihaya
    if not is_hotel:
        return None
    # МИРА Пицунда: исключение привязано к решению о скрытии исходного 2956.
    # Изначальный ID проверяем до active-only lookup и до смены slug.
    mira_slug = 'mira-domiki-i-nomera-u-ozera-2956'
    if mira_slug in hidden:
        if message_id == 2956:
            return mira_slug
        # Явно другие объекты, в том числе дом Мира в Сухуме.
        if message_id not in {1345, 1336, 3143, 2830, 4550}:
            name = set(_words(title).split())
            address_words = set(_words(location).split())
            if ({'мира', 'mira'} & name
                    and not {'сухум', 'сухуми', 'suhum', 'sukhum', 'sukhumi'} & (name | address_words)):
                # Только точная улица и дом; 16А/1 и 16А-Б не совпадают.
                address = html.unescape(unicodedata.normalize('NFKC', str(location or '').replace('№', ' '))).casefold()
                house = re.search(
                    r'\b(?:агрба|agrba)\s*[,;]?\s*(?:(?:дом|house|д)\.?\s*)?16\s*[аa]'
                    r'(?!\w|\s*[/\\\-–—]|\s*[,;]?\s*(?:корпус|корп\.|к\.|строение|стр\.|\.\s*\d))',
                    address,
                )
                if house and {'пицунда', 'pitsunda'} & address_words:
                    return mira_slug
    if LAZURIT_SUHUM_SLUG not in hidden:
        return None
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
