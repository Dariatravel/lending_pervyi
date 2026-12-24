"""Подтверждение полного восстановленного снимка для существующего отправителя."""
import copy


def recovery_details(receiver, event, page, snapshot, state):
    """409 сам по себе не подтверждает ничего; recovery требует реальной публикации.

    Вызывается только после проверки подписи, привязки и event_decision(stale),
    внутри транзакции того же отеля. Ничего не публикует и не меняет очередь.
    """
    if (state.get('reconciled') is not True or state.get('price_source') != 'card'
            or type(state.get('revision')) is not int or state['revision'] <= event['revision']
            or snapshot.get('prices') is None or state.get('prices') != snapshot['prices']):
        return None
    request = {'hotel_id': event['hotel_id'], 'slug': event['slug'], 'source': 'card',
               'snapshot_revision': state['revision'], 'prices': snapshot['prices']}
    try:
        evidence = receiver.publisher.checked_snapshot(request)
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        return None
    if evidence['page'] != page or evidence['snapshot'] != snapshot:
        return None
    return {'hotel_id': event['hotel_id'], 'slug': event['slug'], 'price_source': 'card',
            'revision': state['revision'], 'prices': copy.deepcopy(snapshot['prices'])}
