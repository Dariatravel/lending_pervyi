#!/usr/bin/env python3
"""Отправить фактический итог smoke и проверить подтверждение Telegram."""
import json
import os
from pathlib import Path
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]

def message():
    reports = sorted((ROOT / 'output').glob('post-deploy-smoke-*.json'))
    lines = ['Проверка сайта: обнаружены проблемы.']
    if reports:
        report = json.loads(reports[-1].read_text())
        lines.extend(str(error) for error in report.get('errors', []))
        if not report.get('errors'):
            lines.append('Основная проверка завершилась без ошибок; сбой в последующих шагах.')
    else:
        lines.append('Фактический отчёт основной проверки отсутствует; результат неизвестен.')
    for name, key in [('Основная проверка', 'SMOKE_OUTCOME'), ('Ключевые страницы', 'PAGES_OUTCOME'), ('Дополнительные медиа', 'MEDIA_OUTCOME')]:
        outcome = os.getenv(key, 'unknown')
        label = {'success': 'пройдена', 'failure': 'ошибка', 'skipped': 'пропущена', 'cancelled': 'отменена'}.get(outcome, 'результат неизвестен')
        lines.append(f'{name}: {label}.')
    lines.append(os.environ.get('RUN_URL', ''))
    return '\n'.join(lines)[:4000]

def main():
    token, chat = os.getenv('TG_BOT_TOKEN'), os.getenv('TG_REPORT_CHAT_ID')
    if not token or not chat:
        raise SystemExit('Уведомление не отправлено: отсутствуют настройки Telegram.')
    body = urllib.parse.urlencode({'chat_id': chat, 'text': message()}).encode()
    with urllib.request.urlopen(f'https://api.telegram.org/bot{token}/sendMessage', data=body, timeout=30) as response:
        result = json.load(response)
    if not result.get('ok') or not result.get('result', {}).get('message_id'):
        raise SystemExit('Telegram не подтвердил отправку уведомления.')
    print('Telegram подтвердил отправку уведомления.')

if __name__ == '__main__':
    main()
