"""Источник – готовый раздел цен объекта после обновления из Telegram или CRM."""
import re
from datetime import date
from bs4 import BeautifulSoup


def published(path):
    source = path.read_text(encoding="utf-8")
    match = re.search(r'<section\b[^>]*\bid="prices"[^>]*>(.*?)</section>', source, re.S)
    if not match:
        return [], 1
    block = BeautifulSoup(match[1], "html.parser")
    lines = [" ".join(x.get_text(" ", strip=True).split()) for x in block.select("h3,p,li")]
    text = re.sub("<[^>]+>", " ", source)
    nights = re.findall(r"(?:минимум ночей:?|брон(?:ь|и|ирование) от)\s*(\d+)", text, re.I)
    return list(filter(bool,lines)), max([1]+list(map(int,nights)))


def structured(lines, minimum, today, slug):
    """Однозначные фиксированные тарифы, без допмест и тарифов по запросу."""
    header = re.fullmatch(r"(?:ЦЕНЫ )?\((?:РАННЕЕ )?БРОНИРОВАНИЕ (20\d\d)\):?", lines[0], re.I)
    if not header:
        return []
    year = int(header[1])
    free = 0
    if slug.startswith(("sizon-gostevoy-", "heppi-lend-domiki-")):
        for line in lines:
            child = re.fullmatch(r"Дети до (\d+) лет без (?:предоставления места бесплатно|доп места - размещение бесплатно)\.?",line,re.I)
            if child:
                free = int(child[1])
    periods = {"с 1 августа по 15 сентября":(801,916),"с 16 сентября по 31 октября":(916,1101)}
    for i,month in enumerate("май июнь июль август сентябрь октябрь".split(),5):
        periods[month]=(100*i+1,100*i+101)
    if slug.startswith("klassika-kvartira-"):
        periods["с декабря по апрель"]=(101,501)
    if slug.startswith("sizon-gostevoy-"):
        periods.update({"июнь до 15го":(601,615),"июнь с 15го":(615,701)})
    room = None
    unit = "номер"
    if slug.startswith(("sanset-kvartira-","klassika-kvartira-")):
        unit = room = "квартиру"
        low, high = 1, 5 if "(указаны до 5 человек)" in lines else 2
    rates = []
    for text in lines[1:]:
        line = text.lower().replace("ё","е")
        kind = re.fullmatch(r"(.+) (одно|двух)местное размещение",line)
        if kind and not line.startswith("("):
            room = line
            low = high = 1 if kind[2]=="одно" else 2
        elif line=="(указаны за двухместное размещение)":
            room = "двухместное размещение"
            low = high = 2
            if "domiki" in slug:
                unit = "дом"
        elif room:
            price = re.fullmatch(r"([\d ]+) *₽(?:/сутки)? *[-–—] *(.+)",line)
            if not price or not int(price[1].replace(" ","")):
                continue
            for part in price[2].split(", "):
                if part not in periods:
                    continue
                left,right = periods[part]
                start = date(year,left//100,left%100)
                end = date(year,right//100,right%100)
                if end>today:
                    rates.append(dict(start=max(start,today).isoformat(),end=end.isoformat(),
                                      amount=int(price[1].replace(" ","")),room=room,unit=unit,
                                      min_guests=low,max_guests=high,min_nights=minimum,free_under=free))
    return rates
