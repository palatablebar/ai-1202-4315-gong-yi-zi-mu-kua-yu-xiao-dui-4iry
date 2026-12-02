from collections import defaultdict

from .contracts import LiveView, Signal
from ..primitives import decode


def retain(signal, kind, item, event_at, as_of):
    if kind == 'reservation':
        request = item['request']
        signal.reservations[:] = [claim for claim in signal.reservations if claim['request'] != request]
        if item['closes'] + 0 > as_of:
            signal.reservations.append(dict(item,at=event_at))
        return
    if kind == 'reservation':
        if as_of < item['closes']:
            signal.reservations.append(dict(item,at=event_at))
        return
    if event_at < as_of - 28*86400:
        return
    receiver = signal.exposure if kind == 'exposure' else signal.outcome
    if kind == 'exposure':
        if all(saved['receipt'] != item['receipt'] for saved in receiver):
            receiver.append(dict(item,at=event_at))
    else:
        receiver.append(dict(item,at=event_at))


def fold(connection, catalog, at, enforce_at):
    signal_rows = connection.execute('''SELECT target,revision,event_type,observed_at,sequence,report FROM service_events
        WHERE observed_at<=? OR (observed_at<=? AND event_type IN ('block','resume','access'))
        ORDER BY observed_at,sequence''',(at,enforce_at)).fetchall()
    authorized, available, readouts, history = {}, {}, {}, defaultdict(list)
    known = {ref:record['revision'] for ref,record in catalog.rows.items()}
    publisher_limit = max((note['sequence'] for note in signal_rows),default=0)
    for note in signal_rows:
        target = note['target']
        if target not in known:
            continue
        category = note['event_type']
        if category == 'access':
            authorized[target] = tuple(decode(note['report'])['roles'])
        elif category in ('block','resume'):
            available[target] = category != 'block'
        elif known[target] == note['revision']:
            if category == 'reading':
                readouts[target] = {**decode(note['report']),'observed_at':note['observed_at']}
            else:
                history[target].append((category,note['observed_at'],note['report']))
    active_targets = authorized.keys() | available.keys() | readouts.keys() | history.keys()
    report = {}
    for target in active_targets:
        review = Signal(blocked=not available.get(target,True),audience=authorized.get(target),reading=readouts.get(target,{}))
        for code, recorded_at, payload in history.get(target,()):
            retain(review,code,decode(payload),recorded_at,at)
        report[target] = review
    return LiveView(catalog.number,publisher_limit,report)
