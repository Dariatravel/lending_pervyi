"""Отключённый по умолчанию серверный адаптер. Сеть/публикацию не запускает."""
import hashlib
import hmac
import json
import time
from .card_tariff_update import prepare_event

MAX_BODY = 1024 * 1024

class Rejected(ValueError):
    pass


def verified_event(body, headers, secret, now):
    if not isinstance(secret, bytes) or len(secret) < 32:
        raise Rejected('Неверная серверная конфигурация')
    if len(body) > MAX_BODY:
        raise Rejected('Слишком большой запрос')
    try:
        timestamp = headers['X-Card-Timestamp']
        if abs(float(now) - int(timestamp)) > 300:
            raise Rejected('Время запроса вне окна')
        expected = 'sha256=' + hmac.new(secret, timestamp.encode('ascii') + b'.' + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, headers['X-Card-Signature']):
            raise Rejected('Подпись не подтверждена')
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise Rejected('Повтор поля JSON')
                result[key] = value
            return result
        event = json.loads(body, object_pairs_hook=unique)
        if not isinstance(event, dict) or headers['Idempotency-Key'] != event.get('event_id'):
            raise Rejected('Неверный ключ повторной доставки')
        return event
    except (KeyError, UnicodeError, json.JSONDecodeError, TypeError, OverflowError, ValueError) as error:
        raise Rejected('Запрос не прошёл проверку') from error


class Receiver:
    """SQLite содержит отдельную подтверждённую привязку и опубликованное состояние.

    publisher обязан идемпотентно публиковать по event_id и подтверждать очистку
    кэша. Если процесс упал между публикацией и commit, повтор использует тот же
    event_id. Конструктор не создаёт привязок и не читает рабочие файлы сайта.
    """
    def __init__(self, connection, secret, publisher, *, enabled=False, clock=time.time):
        self.db, self.secret, self.publisher = connection, secret, publisher
        self.enabled, self.clock = enabled, clock

    def handle(self, body, headers):
        if not self.enabled:
            return 503, {'published': False, 'error': 'delivery_disabled'}
        try:
            event = verified_event(body, headers, self.secret, self.clock())
        except Rejected:
            return 401, {'published': False, 'error': 'request_rejected'}
        try:
            if self.db.execute('SELECT COUNT(*) FROM card_tariff_bindings').fetchone()[0] != 1:
                return 503, {'published': False, 'error': 'isolated_hotel_storage_required'}
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute('SELECT slug, source, page, snapshot, state FROM card_tariff_bindings WHERE hotel_id=?',
                                  (event.get('hotel_id'),)).fetchone()
            if row is None or row[0] != event.get('slug') or row[1] != 'card':
                self.db.rollback()
                return 409, {'published': False, 'error': 'binding_rejected'}
            page, snapshot, state = row[2], json.loads(row[3]), json.loads(row[4])
            result = prepare_event(page, snapshot, event, state)
            if result['decision'] == 'stale':
                from .card_tariff_recovery import recovery_details
                recovery = recovery_details(self, event, page, snapshot, state)
                self.db.rollback()
                response = {'published': False, 'error': 'stale'}
                if recovery is not None:
                    response.update(event_id=event['event_id'], recovery=recovery)
                return 409, response
            if result['decision'] == 'duplicate':
                self.db.rollback()
                if state.get('reconciled'):
                    return 409, {'published': False, 'error': 'recovery_proof_required'}
                return 200, self.ack(event)
            if result['decision'] != 'apply':
                self.db.rollback()
                return 409, {'published': False, 'error': result['decision']}
            confirmation = self.publisher(event, result['page'], result['snapshot'])
            if confirmation != {**self.ack(event), 'cache_purged': True}:
                raise Rejected('Публикация не подтверждена')
            self.db.execute('UPDATE card_tariff_bindings SET page=?, snapshot=?, state=? WHERE hotel_id=?',
                            (result['page'], json.dumps(result['snapshot']), json.dumps(result['state']), event['hotel_id']))
            self.db.commit()
            return 200, self.ack(event)
        except (ValueError, KeyError, TypeError):
            self.db.rollback()
            return 409, {'published': False, 'error': 'event_or_publication_rejected'}
        except Exception:
            self.db.rollback()
            return 503, {'published': False, 'error': 'retry_required'}

    @staticmethod
    def ack(event):
        return {'published': True, 'event_id': event['event_id'], 'hotel_id': event['hotel_id'], 'revision': event['revision']}

    def wsgi(self, environ, start_response):
        if environ.get('REQUEST_METHOD') != 'POST':
            status, payload = 405, {'published': False, 'error': 'post_required'}
        else:
            try:
                length = int(environ.get('CONTENT_LENGTH', '0'))
                if length <= 0 or length > MAX_BODY:
                    raise ValueError()
                body = environ['wsgi.input'].read(length)
                if len(body) != length:
                    raise ValueError()
                headers = {'X-Card-Timestamp': environ.get('HTTP_X_CARD_TIMESTAMP', ''),
                           'X-Card-Signature': environ.get('HTTP_X_CARD_SIGNATURE', ''),
                           'Idempotency-Key': environ.get('HTTP_IDEMPOTENCY_KEY', '')}
                status, payload = self.handle(body, headers)
            except (ValueError, KeyError, TypeError):
                status, payload = 400, {'published': False, 'error': 'invalid_body'}
        encoded = json.dumps(payload).encode()
        labels = {200:'OK',400:'Bad Request',401:'Unauthorized',405:'Method Not Allowed',409:'Conflict',503:'Service Unavailable'}
        start_response(f'{status} {labels[status]}', [('Content-Type','application/json'),('Content-Length',str(len(encoded))),('Cache-Control','no-store')])
        return [encoded]


class HotelReceiverRouter(Receiver):
    """Один endpoint; отдельные БД/соединения по доверенному реестру отелей."""
    def __init__(self, receivers, secret, *, enabled=False, clock=time.time):
        self.receivers, self.secret, self.enabled, self.clock = receivers, secret, enabled, clock

    def handle(self, body, headers):
        if not self.enabled:
            return 503, {'published': False, 'error': 'delivery_disabled'}
        try:
            event = verified_event(body, headers, self.secret, self.clock())
        except Rejected:
            return 401, {'published': False, 'error': 'request_rejected'}
        receiver = self.receivers.get(event.get('hotel_id'))
        if receiver is None:
            return 409, {'published': False, 'error': 'binding_rejected'}
        return receiver.handle(body, headers)
