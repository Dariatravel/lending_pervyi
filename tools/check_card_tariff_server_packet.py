"""Изолированная проверка stdout --sample сервера через полный WSGI сайта."""
import io
import json
import sys
import time
from test_card_tariff_runtime import RuntimeTests

packet = json.load(sys.stdin)
case = RuntimeTests()
case.setUp()
try:
    if json.loads(packet['body'])['hotel_id'] != case.hotel:
        raise ValueError('Допускается только синтетический отель')
    case.router.clock = time.time
    case.router.bindings[case.hotel] = (case.path, case.publisher)
    case.sample = packet
    def invoke():
        body=packet['body'].encode();status=[]
        env={'REQUEST_METHOD':'POST','CONTENT_LENGTH':str(len(body)),'wsgi.input':io.BytesIO(body),
             'HTTP_X_CARD_TIMESTAMP':packet['timestamp'],'HTTP_X_CARD_SIGNATURE':packet['signature'],
             'HTTP_IDEMPOTENCY_KEY':json.loads(packet['body'])['event_id']}
        result=json.loads(b''.join(case.router.wsgi(env,lambda s,h:status.append(s))))
        assert status==['200 OK'],(status,result)
        return result
    first=invoke();second=invoke()
    assert first==second
    page=case.publisher.read()['page']
    assert '4000₽ - 1–15 июня' in page and '5000₽ - 16–30 июня' in page
    assert len(case.purges)==1
    print('OK: backend packet → HMAC → WSGI → SQLite → local page → purge → receipt → duplicate')
finally:
    case.tearDown()
