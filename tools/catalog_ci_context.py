"""Доверенный предыдущий снимок по событию GitHub, без произвольного SHA."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = 'Dariatravel/lending_pervyi'
ACCEPTED_REF = 'refs/heads/main'


def sha(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{40}', value) or value == '0' * 40:
        raise ValueError('Требуется ненулевой полный SHA GitHub')
    return value


class Git:
    def __init__(self, root=ROOT):
        self.root = root

    def run(self, *args, data=None):
        try:
            return subprocess.check_output(['git', '-C', str(self.root), *args], input=data, stderr=subprocess.PIPE)
        except subprocess.CalledProcessError as error:
            raise ValueError('Не выполнена Git-проверка: ' + ' '.join(args[:2])) from error

    def check_origin(self):
        origin = self.run('remote', 'get-url', 'origin').decode().strip()
        if origin not in {f'https://github.com/{REPOSITORY}', f'https://github.com/{REPOSITORY}.git', f'git@github.com:{REPOSITORY}.git'}:
            raise ValueError('Недоверенный origin')

    def tip(self, ref):
        rows = self.run('ls-remote', '--exit-code', 'origin', ref).decode().splitlines()
        exact = [line.split()[0] for line in rows if len(line.split()) == 2 and line.split()[1] == ref]
        if len(exact) != 1:
            raise ValueError('Не найден точный удалённый ref')
        return sha(exact[0])

    def ensure(self, value, fetch=False):
        value = sha(value)
        if fetch:
            # Только выбранный объект, не HEAD/main вместо него и не вся история.
            self.run('fetch', '--no-tags', '--depth=1', 'origin', value)
        if self.run('cat-file', '-t', value).strip() != b'commit':
            raise ValueError('База не является коммитом')

    def ensure_history(self, value):
        try:
            self.ensure(value)
        except ValueError:
            self.run('fetch', '--no-tags', '--depth=32', 'origin', sha(value))
            self.ensure(value)

    def parents(self, value):
        # Читаем raw commit: обычный rev-list скрывает родителей shallow checkout.
        header = self.run('cat-file', 'commit', sha(value)).split(b'\n\n', 1)[0]
        return [sha(line[7:].decode()) for line in header.splitlines() if line.startswith(b'parent ')]

    def head(self):
        return sha(self.run('rev-parse', 'HEAD').decode().strip())

    def snapshot(self, value):
        blob = sha(self.run('rev-parse', sha(value) + ':data/catalog-snapshot.json').decode().strip())
        raw = self.run('cat-file', 'blob', blob)
        if self.run('hash-object', '--stdin', data=raw).decode().strip() != blob:
            raise ValueError('Не совпадает хеш предыдущего снимка')
        return json.loads(raw)


def context(event_name, event, env, git, prepare=False):
    if 'CATALOG_PREVIOUS_ACCEPTED_SHA' in env:
        raise ValueError('Произвольный SHA эталона запрещён')
    if env.get('GITHUB_REPOSITORY') != REPOSITORY or event.get('repository', {}).get('full_name') != REPOSITORY:
        raise ValueError('Несовпадение репозитория события')
    git.check_origin()
    current = sha(env.get('GITHUB_SHA'))
    if git.head() != current:
        raise ValueError('Checkout не соответствует GITHUB_SHA')
    git.ensure(current)
    ref = env.get('GITHUB_REF')
    anchors = {}

    def anchor(name):
        value = git.tip(name)
        anchors[name] = value
        return value

    if event_name == 'pull_request':
        pr = event.get('pull_request', {})
        base = pr.get('base', {})
        head = pr.get('head', {})
        if base.get('repo', {}).get('full_name') != REPOSITORY or base.get('ref') != 'main':
            raise ValueError('Недоверенная база PR')
        number = event.get('number')
        if not isinstance(number, int) or isinstance(number, bool) or number <= 0 or ref != f'refs/pull/{number}/merge':
            raise ValueError('Несовпадение merge ref PR')
        # У долгоживущего PR base.sha может указывать на исходную базу.
        # Эталон определяют текущая main и первый родитель проверяемого merge.
        sha(base.get('sha'))
        previous = anchor(ACCEPTED_REF)
        if anchor(ref) != current:
            raise ValueError('Устаревшее или подменённое событие PR')
        if git.parents(current) != [previous, sha(head.get('sha'))]:
            raise ValueError('Merge commit не соответствует актуальной main и head PR')
        if anchor(f'refs/pull/{number}/head') != head['sha']:
            raise ValueError('Merge commit не соответствует базе и head PR')
    elif event_name == 'push':
        # before — принятый снимок только для push в принятую ветку main.
        if (ref != ACCEPTED_REF or event.get('ref') != ref
                or any(event.get(flag) is not False for flag in ('deleted', 'forced', 'created'))):
            raise ValueError('Неподдерживаемый или принудительный push')
        if sha(event.get('after')) != current or anchor(ref) != current:
            raise ValueError('Устаревшее или подменённое событие push')
        previous = sha(event.get('before'))
        pushed = {sha(commit.get('id')) for commit in event.get('commits', [])}
        if current not in pushed or previous in pushed or sha(event.get('head_commit', {}).get('id')) != current:
            raise ValueError('Список коммитов push не соответствует before/after')
        if previous == current:
            raise ValueError('Current не может быть предыдущим снимком')
    elif event_name == 'workflow_dispatch':
        if not isinstance(ref, str) or not ref.startswith('refs/heads/'):
            raise ValueError('Ручной запуск требует ветку')
        if anchor(ref) != current:
            raise ValueError('Устаревший ручной запуск')
        accepted = anchor(ACCEPTED_REF)
        if current == accepted:
            parents = git.parents(current)
            if not parents:
                raise ValueError('Нет предыдущего принятого коммита main')
            previous = parents[0]
        else:
            previous = accepted
    else:
        raise ValueError('Не поддерживается событие: ' + str(event_name))

    git.ensure(previous, fetch=prepare)
    if previous == current:
        raise ValueError('Current не может быть предыдущим снимком')

    # Для push и ручной ветки доказываем включение принятой базы. Работает и
    # без истории: родители читаются из raw commit и загружаются точно по SHA.
    if event_name in {'push', 'workflow_dispatch'}:
        cursor = current
        for _ in range(256):
            if event_name == 'push' and cursor not in pushed:
                raise ValueError('Подменён before: принятый коммит включён в диапазон push')
            parents = git.parents(cursor)
            if not parents:
                raise ValueError('Предыдущий снимок не в принятой цепочке')
            cursor = parents[0]
            if cursor == previous:
                break
            git.ensure(cursor, fetch=prepare)
        else:
            raise ValueError('Слишком длинная цепочка: требуется отдельная проверка')

    # Не принимаем данные, если ветка сдвинулась во время точечного fetch.
    for name, value in anchors.items():
        if git.tip(name) != value:
            raise ValueError('Удалённая ветка изменилась во время проверки')
    return {'event': event_name, 'current': current, 'previous': previous, 'anchors': anchors}


def load_context(prepare=False, git=None):
    event_path = os.environ.get('GITHUB_EVENT_PATH')
    if not event_path:
        raise ValueError('Не задан доверенный контекст события GitHub')
    event = json.loads(Path(event_path).read_text())
    return context(os.environ.get('GITHUB_EVENT_NAME'), event, os.environ, git or Git(), prepare)


def load_previous():
    git = Git()
    proof = load_context(git=git)
    return git.snapshot(proof['previous'])


if __name__ == '__main__':
    proof = load_context(prepare='--prepare' in sys.argv)
    print(json.dumps(proof, ensure_ascii=False, sort_keys=True))
