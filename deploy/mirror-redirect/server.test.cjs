const assert = require('node:assert/strict');
const test = require('node:test');
const { responseFor } = require('./server.cjs');

const canonical = 'https://xn--80aacbklan7f0b.xn--p1ai';
const query = '?utm_source=mirror&a=1&a=2&x=%2B&empty=';
const pairs = [
  ['/tpost/kurort', '/blog/kak-vybrat-kurort-abkhaziya-pervyy-raz/'],
  ['/catalog/tproduct/104733537912-letnyaya-kvartira-3k', '/kvartira/letnyaya-kvartira-3k-suhum-1377/'],
  ['/answers/gagra-staraya-ili-novaya/', '/answers/gagra-staraya-ili-novaya/'],
  ['/pamyatka', '/blog/pamyatka-turistu-abkhazia/'],
  ['/pamyatka/', '/blog/pamyatka-turistu-abkhazia/'],
  ['/pamyatka/index.html', '/blog/pamyatka-turistu-abkhazia/'],
  ['/', '/'],
];

for (const mirror of ['ru', 'com']) {
  for (const [source, destination] of pairs) {
    test(mirror + ' ' + source, () => {
      const result = responseFor(source + query, mirror);
      assert.equal(result.status, 301);
      assert.equal(result.headers.Location, canonical + destination + query);
    });
  }
}

test('Возврат VK ID остаётся на .ru, ответ не кэшируется', () => {
  for (const params of ['code=test&state=test', 'error=access_denied&state=test']) {
    const result = responseFor('/?' + params, 'ru');
    assert.equal(result.status, 200);
    assert.equal(result.headers.Location, undefined);
    assert.equal(result.headers['Cache-Control'], 'private, no-store');
    assert.match(result.body.toString(), /id="vk-url"/);
    assert.equal(responseFor('/?' + params, 'com').status, 301);
  }
});

test('Фрагмент назначения следует после сохранённых параметров', () => {
  for (const suffix of ['', 'index.html']) {
    const result = responseFor('/hotels/bugenvilleya-otel-s-basseynom-3044/' + suffix + query, 'ru');
    assert.equal(result.headers.Location, canonical + '/' + query + '#catalog');
  }
});

test('Пустая строка запроса сохраняется', () => {
  assert.equal(responseFor('/?', 'ru').headers.Location, canonical + '/?');
});

const lakeRoute = '/tproduct/731376524442-mira-kompleks-u-ozera';
const lakeTarget = '/hotels/mira-domiki-i-nomera-u-ozera-2956/';
for (const mirror of ['ru', 'com']) {
  for (const slash of ['', '/']) {
    for (const params of ['', '?utm_source=catalog', query]) {
      test('Точная МИРА2956 ' + mirror + slash + params, () => {
        const result = responseFor(lakeRoute + slash + params, mirror);
        assert.equal(result.status, 301);
        assert.equal(result.headers.Location, canonical + lakeTarget + params);
      });
    }
  }
}
test('МИРА Сухум и Мираслава не подменяются комплексом2956', () => {
  for (const [source, target] of [
    ['/mira/', '/kvartira/mira-dom-suhum-1345/'],
    ['/kvartira/mira-dom-suhum-1345/', '/kvartira/mira-dom-suhum-1345/'],
    ['/hotels/miraslava-mini-otel-3143/', '/hotels/miraslava-mini-otel-3143/'],
    ['/tproduct/738869558002-mira-dom-pod-klyuch', '/kvartira/mira-dom-suhum-1345/'],
    [lakeRoute + '-other', lakeRoute + '-other'],
  ]) {
    assert.equal(responseFor(source + '?utm_source=catalog', 'ru').headers.Location,
      canonical + target + '?utm_source=catalog');
  }
});
