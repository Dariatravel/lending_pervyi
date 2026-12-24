"""WSGI-прототип чтения проверенных поколений; не включает рабочие маршруты."""
import json
import os
import stat
import sqlite3
from contextlib import closing
from pathlib import Path


class PublicCardReader:
    """Точный реестр path -> (hotel_id, slug, SQLite, publisher), enabled=False.

    Статика резервирует неподключённые/Telegram-карточки и исходный baseline.
    Повреждение уже опубликованного card-состояния даёт 503, а не старую цену.
    Все ответы no-store: настройка рабочего CDN в этот прототип не входит.
    """
    def __init__(self, static_root, bindings, *, enabled=False):
        self.static_root = Path(static_root).resolve()
        self.bindings = dict(bindings)
        self.enabled = enabled
        for path, binding in list(self.bindings.items()):
            _, slug, _, _ = binding
            aliases = ('/hotels/' + slug + '/', '/hotels/' + slug + '/index.html')
            if path not in aliases:
                raise ValueError('Путь не соответствует доверенной карточке')
            for alias in aliases:
                if alias in self.bindings and self.bindings[alias] != binding:
                    raise ValueError('Конфликт привязок альтернативного URL')
                self.bindings[alias] = binding
        self._static_fd = os.open(self.static_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    def close(self):
        if self._static_fd is not None:
            os.close(self._static_fd)
            self._static_fd = None

    def static(self, path):
        relative = path.lstrip('/') + ('index.html' if path.endswith('/') else '')
        descriptor = None
        try:
            descriptor = os.dup(self._static_fd)
            parts = relative.split('/')
            for part in parts[:-1]:
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                os.close(descriptor)
                descriptor = child
            leaf = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor)
            with os.fdopen(leaf, 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    return 404, b'Not found', 'static'
                body = stream.read(8_388_609)
                if len(body) > 8_388_608:
                    return 503, b'Static unavailable', 'unavailable'
            return 200, body, 'static'
        except FileNotFoundError:
            return 404, b'Not found', 'static'
        except (OSError, TypeError):
            return 503, b'Static unavailable', 'unavailable'
        finally:
            if descriptor is not None:
                os.close(descriptor)

    def resolve(self, path):
        if any(ord(character) < 32 or ord(character) == 127 for character in path):
            return 404, b'Not found', 'rejected'
        if not path.startswith('/') or path.startswith('//') or '\\' in path or '%' in path:
            return 404, b'Not found', 'rejected'
        if any(part in ('.', '..') or part.startswith('.') for part in path.split('/') if part):
            return 404, b'Not found', 'rejected'
        if not (path.endswith('/') or path.endswith('/index.html')):
            return 404, b'Not found', 'rejected'
        if path not in self.bindings:
            return self.static(path)
        hotel_id, slug, database, publisher = self.bindings[path]
        try:
            with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as db:
                db.execute('BEGIN')
                if db.execute('SELECT COUNT(*) FROM card_tariff_bindings').fetchone()[0] != 1:
                    raise ValueError('Требуется изолированная БД')
                row = db.execute('SELECT slug,source,page,snapshot,state FROM card_tariff_bindings WHERE hotel_id=?', (hotel_id,)).fetchone()
                if row is None or row[0] != slug:
                    raise ValueError('Неверная привязка')
                if row[1] == 'telegram':
                    return self.static(path)
                if row[1] != 'card':
                    raise ValueError('Неизвестный источник')
                snapshot, state = json.loads(row[3]), json.loads(row[4])
                if (state.get('price_source') != 'card' or type(state.get('revision')) is not int
                        or state['revision'] < 0 or snapshot.get('hotel_id') != hotel_id
                        or snapshot.get('slug') != slug or snapshot.get('prices') != state.get('prices')):
                    raise ValueError('Противоречивое состояние')
                if not (publisher.root / 'current.json').exists():
                    if not state.get('event_id') and not state.get('reconciled'):
                        return self.static(path)
                    raise ValueError('Потеряно опубликованное поколение')
                evidence = publisher.checked_snapshot({'hotel_id': hotel_id, 'slug': slug, 'source': 'card',
                    'snapshot_revision': state['revision'], 'prices': state['prices']}, lock_timeout=0.25)
                if evidence['page'] != row[2] or evidence['snapshot'] != snapshot:
                    raise ValueError('Публикация не совпадает с SQLite')
                body = evidence['page'].encode('utf-8')
                if not self.enabled:
                    status, fallback, _ = self.static(path)
                    if status != 200 or fallback != body:
                        raise ValueError('Резервная статика не совпадает с последней публикацией')
                    return 200, fallback, 'static-confirmed'
                return 200, body, 'card'
        except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error):
            return 503, b'Publication unavailable', 'unavailable'

    def __call__(self, environ, start_response):
        method = environ.get('REQUEST_METHOD', '')
        if method not in ('GET', 'HEAD'):
            status, body, source = 405, b'Method not allowed', 'rejected'
        else:
            status, body, source = self.resolve(environ.get('PATH_INFO', ''))
        headers = [('Content-Type', 'text/html; charset=utf-8'), ('Content-Length', str(len(body))),
                   ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
                   ('X-Card-Source', source)]
        if status == 405:
            headers.append(('Allow', 'GET, HEAD'))
        start_response(str(status) + ' ' + {200:'OK', 404:'Not Found', 405:'Method Not Allowed', 503:'Service Unavailable'}[status], headers)
        return [] if method == 'HEAD' else [body]
