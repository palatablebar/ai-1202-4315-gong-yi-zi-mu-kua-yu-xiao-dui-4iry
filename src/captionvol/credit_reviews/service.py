from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable, words


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


def write(connection, document, edition):
    supplied = validate(LiveEvent.parse(document))
    existing = connection.execute('''SELECT sequence,target,revision,event_type,observed_at,report FROM service_events
        WHERE event_id = ?''',(supplied.event,)).fetchone()
    content = stable(supplied.values)
    data = (supplied.target,supplied.revision,supplied.kind,supplied.at,content)
    if existing is not None:
        if tuple(existing)[1:] == data:
            return {'event':supplied.event,'sequence':existing['sequence'],'replayed':True}
        raise Problem('EVENT_ID_CONFLICT','event',409)
    served = edition.rows.get(supplied.target)
    if served is None or served['revision'] != supplied.revision:
        message = 'EVENT_TARGET_MISSING' if served is None else 'STALE_EVENT_REVISION'
        field,status = ('target',404) if served is None else ('revision',409)
        raise Problem(message,field,status)
    verify_transition(connection,supplied,served)
    allocated = connection.execute('''INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report)
        SELECT ?,?,?,?,?,?''',(supplied.event,*data))
    return {'event':supplied.event,'sequence':allocated.lastrowid,'replayed':False}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))


def verify_transition(connection, event, assignment):
    if event.kind == 'resume':
        authority = connection.execute('''SELECT count(*) FROM service_events WHERE target=:job AND observed_at>=:instant
                                    AND event_type IN ('block','resume')''',{'job':event.target,'instant':event.at}).fetchone()[0]
        if authority:
            raise Problem('STALE_RESUME','at',409)
    if event.kind != 'reservation':
        return
    handoff = event.values
    ticket = handoff['request']
    if handoff['opens'] < assignment['opens'] or handoff['closes'] > assignment['closes'] or handoff['closes'] <= event.at:
        raise Problem('RESERVATION_OUTSIDE_LISTING','closes',409)
    if handoff.get('units',1) != 1 or type(handoff.get('units',1)) is not int:
        raise Problem('CUE_SHEET_IS_SINGLE_CLAIM','units',409)
    needed = set(assignment['fields']['reviewers'])
    available = set(words(handoff.get('skills'),'skills',12))
    if not needed.issubset(available):
        raise Problem('CLAIM_REVIEW_SKILL_GAP','skills',409)
    expected_path = (assignment['fields']['source_lang'],assignment['fields']['target_lang'])
    actual_path = words(handoff.get('path'),'path',2)
    if expected_path != actual_path:
        raise Problem('CLAIM_LANGUAGE_PATH_CHANGED','path',409)
    cursor = connection.execute('''SELECT report FROM service_events WHERE target=? AND revision=? AND event_type='reservation'
                                    ORDER BY observed_at DESC,sequence DESC''',(event.target,event.revision))
    reviewed = set()
    for row in cursor:
        active = decode(row['report'])
        claim = active['request']
        if claim in reviewed:
            continue
        reviewed.add(claim)
        if claim == ticket:
            raise Problem('CUE_CLAIM_REQUIRES_ORIGINAL_EVENT_ID','request',409)
        if max(active['opens'],handoff['opens']) < min(active['closes'],handoff['closes']):
            raise Problem('RESERVATION_CAPACITY_EXHAUSTED','target',409)
