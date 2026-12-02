"""Публикация свежих цен Столицы для двух взрослых."""
import gzip
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from export_gega_live_prices import load_env, read_json


def build(rows, now):
    today = now.astimezone(timezone(timedelta(hours=3))).date()
    nights = {}
    for row in rows:
        day = date.fromisoformat(row['night'])
        if not today <= day < today + timedelta(days=365):
            continue
        stamp = datetime.fromisoformat(row['checked_at'].replace('Z', '+00:00'))
        if not 0 <= (now - stamp).total_seconds() <= 7200:
            continue
        categories = []
        seen = set()
        for item in row['categories']:
            name, available = item['category'], item['available']
            if not isinstance(name, str) or not name.strip() or name in seen:
                raise ValueError('Неоднозначная категория Столицы')
            seen.add(name)
            if available is not None and (type(available) is not int or available < 0):
                raise ValueError('Некорректный остаток Столицы')
            offers = []
            for tariff in item['tariffs'] if available else []:
                rate, price = tariff['rate'], tariff['price']
                if not isinstance(rate, str) or not rate.strip() or type(price) not in (int, float):
                    raise ValueError('Некорректный тариф Столицы')
                if not 0 < price < 10_000_000:
                    continue
                label = 'Без питания' if 'без питания' in rate.casefold() else 'Питание уточняется'
                offers.append({'name': rate, 'price': price, 'meal': label})
            categories.append({'category': name, 'available': available or 0, 'tariffs': offers})
        if not categories:
            raise ValueError('Пустой справочник Столицы')
        nights[day.isoformat()] = {'checked_at': row['checked_at'], 'categories': categories}
    if not nights:
        raise ValueError('Нет свежих цен Столицы')
    return {'version': 1, 'hotel': 'stolitsa', 'adults': 2, 'children': 0, 'nights': nights}


def main():
    config = Path.home() / '.config/rental-ai'
    load_env(config / 'chessmate-cron.env')
    key = os.environ['SUPABASE_SERVICE_ROLE_KEY']
    rows = read_json(os.environ['NEXT_PUBLIC_SUPABASE_URL'].rstrip('/') +
                     '/rest/v1/stolitsa_daily?select=night,categories,checked_at&order=night',
                     {'apikey': key, 'Authorization': 'Bearer ' + key})
    snapshot = build(rows, datetime.now(timezone.utc))
    if sys.argv[1:] == ['--publish']:
        import boto3
        load_env(config / 'yandex-s3.env')
        client = boto3.client('s3', endpoint_url=os.environ['YANDEX_S3_ENDPOINT'],
                              region_name=os.environ.get('YANDEX_S3_REGION', 'ru-central1'),
                              aws_access_key_id=os.environ['YANDEX_S3_ACCESS_KEY_ID'],
                              aws_secret_access_key=os.environ['YANDEX_S3_SECRET_ACCESS_KEY'])
        body = json.dumps(snapshot, ensure_ascii=False, allow_nan=False).encode()
        client.put_object(Bucket='abhazbereg-media', Key='media/stolitsa-live-prices/v1.json',
                          Body=gzip.compress(body, mtime=0), ContentEncoding='gzip',
                          ContentType='application/json; charset=utf-8', CacheControl='no-cache, max-age=0')
    print(len(snapshot['nights']), 'ночей,', sum(
        bool(c['tariffs']) for n in snapshot['nights'].values() for c in n['categories']), 'категорий с ценой')


if __name__ == '__main__':
    main()
