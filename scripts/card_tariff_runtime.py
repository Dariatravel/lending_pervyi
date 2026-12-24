"""Изолируемый файловый publisher и фабрика соединений; сами сервер не запускают."""
import fcntl
import hashlib
import json
import os
import sqlite3
import uuid
import time
from pathlib import Path
from contextlib import closing
from .card_tariff_receiver import Receiver, Rejected, verified_event


def durable_mkdir(path):
    path = Path(path)
    if path.parent != path:
        durable_mkdir(path.parent)
    if not path.is_dir():
        try:
            path.mkdir()
        except FileExistsError:
            if not path.is_dir():
                raise
    descriptor = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if path.parent != path:
        parent = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)


def sync_publication(generation, pointer):
    for path in (generation / 'manifest.json', generation / 'payload.json', generation / 'receipt.json', pointer):
        with path.open('rb') as stream:
            os.fsync(stream.fileno())
    durable_mkdir(generation)


def atomic_json(path, value):
    temporary = path.with_name(path.name + '.' + str(uuid.uuid4()) + '.tmp')
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        temporary.unlink(missing_ok=True)


class FilePublisher:
    """Версионная публикация только в явно заданный корень; purge обязателен.

    current.json атомарно выбирает целое поколение (HTML + snapshot). Читатель
    обязан читать файлы выбранного поколения, а не фиксированный index.html.
    Не является адаптером рабочего S3/CDN и не меняет файлы репозитория.
    """
    def __init__(self, root, hotel_id, purge):
        self.root = Path(root) / str(uuid.UUID(hotel_id))
        self.hotel_id, self.purge = hotel_id, purge

    def __call__(self, event, page, snapshot):
        if event['hotel_id'] != self.hotel_id:
            raise ValueError('Неверный отель publisher')
        event_id = str(uuid.UUID(event['event_id']))
        durable_mkdir(self.root)
        with (self.root / '.publish.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            pointer = self.root / 'current.json'
            current = json.loads(pointer.read_text()) if pointer.exists() else None
            revision = event['revision']
            if current and (current['revision'] > revision or
                            (current['revision'] == revision and current['event_id'] != event_id)):
                raise ValueError('Поздняя публикация или конфликт')
            generation = self.root / event_id
            durable_mkdir(generation)
            payload = {'page': page, 'snapshot': snapshot}
            digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            manifest = {'event_id': event_id, 'hotel_id': self.hotel_id, 'revision': revision, 'sha256': digest}
            identity = generation / 'manifest.json'
            if identity.exists():
                if json.loads(identity.read_text()) != manifest:
                    raise ValueError('Повтор event_id с другой ревизией или содержимым')
            else:
                atomic_json(identity, manifest)
            receipt = generation / 'receipt.json'
            ack = {**Receiver.ack(event), 'cache_purged': True}
            if receipt.exists() and json.loads(receipt.read_text()) != ack:
                raise ValueError('Повреждён receipt публикации')
            stored = generation / 'payload.json'
            if stored.exists():
                if json.loads(stored.read_text()) != payload:
                    raise ValueError('Повтор event_id с другим содержимым')
            else:
                atomic_json(stored, payload)
            if current and current['event_id'] == event_id and current != manifest:
                raise ValueError('Конфликт опубликованного поколения')
            if current != manifest:
                atomic_json(pointer, manifest)
            receipt = generation / 'receipt.json'
            ack = {**Receiver.ack(event), 'cache_purged': True}
            if receipt.exists():
                if json.loads(receipt.read_text()) != ack:
                    raise ValueError('Повреждён receipt публикации')
                sync_publication(generation, pointer)
                return ack
            if self.purge(event) is not True:
                raise RuntimeError('Очистка кэша не подтверждена')
            atomic_json(receipt, ack)
            sync_publication(generation, pointer)
            return ack

    def _checked_generation(self, publication_id):
        publication_id = str(uuid.UUID(publication_id))
        generation = self.root / publication_id
        manifest = json.loads((generation / 'manifest.json').read_text())
        payload = json.loads((generation / 'payload.json').read_text())
        receipt = json.loads((generation / 'receipt.json').read_text())
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if (set(manifest) != {'event_id', 'hotel_id', 'revision', 'sha256'}
                or manifest['event_id'] != publication_id or manifest['hotel_id'] != self.hotel_id
                or type(manifest['revision']) is not int or manifest['revision'] < 0
                or manifest['sha256'] != digest
                or receipt != {'published': True, 'event_id': publication_id, 'hotel_id': self.hotel_id,
                               'revision': manifest['revision'], 'cache_purged': True}):
            raise ValueError('Поколение публикации не подтверждено')
        return manifest, payload

    def checked_snapshot(self, request, *, lock_timeout=None):
        """Только чтение: pointer + manifest + payload + receipt, под publish lock."""
        from .card_tariff_update import prepare_update
        if request['hotel_id'] != self.hotel_id or request['source'] != 'card':
            raise ValueError('Неверный объект/источник подтверждения')
        with (self.root / '.publish.lock').open('r') as lock:
            if lock_timeout is None:
                fcntl.flock(lock, fcntl.LOCK_EX)
            else:
                deadline = time.monotonic() + max(0, float(lock_timeout))
                while True:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError('Публикация занята')
                        time.sleep(min(0.01, remaining))
            current = json.loads((self.root / 'current.json').read_text())
            checked_current, _ = self._checked_generation(current['event_id'])
            if current != checked_current or current['revision'] != request['snapshot_revision']:
                raise ValueError('Текущий указатель не подтверждён')
            identity = current['event_id']
            manifest, payload = self._checked_generation(identity)
            if manifest['revision'] != request['snapshot_revision']:
                raise ValueError('Версия опубликованного снимка не совпадает')
            snapshot, page = payload['snapshot'], payload['page']
            if (snapshot['hotel_id'] != self.hotel_id or snapshot['slug'] != request['slug']
                    or snapshot['prices'] != request['prices']):
                raise ValueError('Опубликованы другие цены/объект')
            rendered, _ = prepare_update(page, snapshot, snapshot,
                expected_previous_prices=snapshot['prices'], price_source='card')
            if rendered != page:
                raise ValueError('HTML не соответствует снимку цен')
            return {'publication_id': identity, 'publication_sha256': manifest['sha256'],
                    'snapshot': snapshot, 'page': page}

    def read(self):
        pointer = json.loads((self.root / 'current.json').read_text())
        return json.loads((self.root / pointer['event_id'] / 'payload.json').read_text())


class ConnectionRouter(Receiver):
    """Доверенная конфигурация hotel_id -> (отдельный путь БД, publisher)."""
    def __init__(self, bindings, secret, *, enabled=False, clock):
        self.bindings, self.secret, self.enabled, self.clock = bindings, secret, enabled, clock

    def handle(self, body, headers):
        if not self.enabled:
            return 503, {'published': False, 'error': 'delivery_disabled'}
        try:
            event = verified_event(body, headers, self.secret, self.clock())
        except Rejected:
            return 401, {'published': False, 'error': 'request_rejected'}
        binding = self.bindings.get(event.get('hotel_id'))
        if binding is None:
            return 409, {'published': False, 'error': 'binding_rejected'}
        database, publisher = binding
        try:
            # mode=rw исключает случайное создание/подключение пустой рабочей БД.
            with closing(sqlite3.connect(Path(database).resolve().as_uri() + '?mode=rw', uri=True, timeout=5)) as db:
                return Receiver(db, self.secret, publisher, enabled=True, clock=self.clock).handle(body, headers)
        except sqlite3.Error:
            return 503, {'published': False, 'error': 'storage_unavailable'}
