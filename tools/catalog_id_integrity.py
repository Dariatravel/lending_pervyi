"""Сверка ID с предыдущим принятым Git-снимком; fail closed без базы."""
from catalog_ci_context import Git, load_context

EXCEPTIONS = {
    ('kvartira', 'abhkvartira', 923, 484, 'akirtava-kvartira-3k-suhum-931'),
    ('hotel', 'abhazbooking', 2956, None, 'mira-domiki-i-nomera-u-ozera-2956'),
    ('kvartira', 'abhkvartira', 1499, 1498, 'mimoza-3k-kvartira-1499'),
}
def key(row):
    return (row['source_kind'], row['source_channel'], row['source_message_id'], row.get('source_topic_id'), row['slug'])
def validate(snapshot, hidden, previous):
    # expected никогда не берётся из current; передаётся отдельно из load_previous.
    expected = {key(r) for r in previous['listings'] if r.get('is_active',True)}
    active = [r for r in snapshot['listings'] if r.get('is_active',True)]
    actual = {key(r) for r in active}
    if len(actual) != len(active):
        raise ValueError('Повтор идентификатора каталога')
    counts = (len(active),sum(r['source_kind']=='hotel' for r in active),sum(r['source_kind']=='kvartira' for r in active))
    declared = tuple(snapshot[k] for k in ('listings_total','listings_hotels','listings_kvartira'))
    if counts != declared:
        raise ValueError('Неполный каталог: счётчики')
    inactive = {key(r) for r in snapshot['listings'] if r.get('is_active') is False}
    allowed = {item for item in EXCEPTIONS if item[-1] in hidden and item in inactive}
    missing = expected - actual - allowed
    if missing:
        raise ValueError('Неполный каталог: потеря ID ' + repr(sorted(missing)))
    return True


# Проверенный снимок после №66 и №67. Его нельзя автоматически сдвигать
# на последний push: в нём уже могла пропасть строка.
ANCHOR = '37e5425a1edf2c42671bd865c163f8b0435aed4b'


def validate_history(snapshot, hidden, git, previous):
    cursor = previous
    seen = set()
    while cursor not in seen:
        seen.add(cursor)
        validate(snapshot, hidden, git.snapshot(cursor))
        if cursor == ANCHOR:
            return True
        parents = git.parents(cursor)
        if not parents:
            break
        cursor = parents[0]
        git.ensure_history(cursor)
    raise ValueError('Не найден проверенный снимок в истории main')


def validate_ci(snapshot, hidden):
    git = Git()
    proof = load_context(git=git)
    return validate_history(snapshot, hidden, git, proof['previous'])
