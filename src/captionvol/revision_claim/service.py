from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    found = connection.execute('SELECT edition,signal_head,question,input_stamp,response FROM served_requests '
                               'WHERE owner=? AND request_id=?',(owner,request)).fetchone()
    if found is None:
        return None
    number,observed,question,signature,report = found
    return dict(edition=number,signal_head=observed,question=question,input_stamp=signature,result=decode(report))


def guard(connection, owner, request, message):
    signature = fingerprint(message)
    record = stored(connection,owner,request)
    if record and record['input_stamp'] != signature:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return record,signature


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    values = render(frame,terms,retrieval,policy).summary()
    row = (owner,frame.request,stamp,values['edition'],values['signal_head'],terms.original,stable(values))
    info = connection.execute('''INSERT INTO served_requests VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(owner,request_id) DO UPDATE SET
        edition=excluded.edition,signal_head=excluded.signal_head,question=excluded.question,response=excluded.response
        WHERE served_requests.input_stamp=excluded.input_stamp AND served_requests.response<>excluded.response''',row)
    if not info.rowcount and original is None:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return values


def previous(connection, actor, follows):
    row = connection.execute('SELECT question,edition FROM served_requests WHERE owner=? AND request_id=?',(actor,follows)).fetchone()
    return {'question':row['question'],'edition':row['edition']} if row is not None else None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'cue_revisions':inspect_caption_queue(receipts)}


def inspect_caption_queue(tickets):
    from decimal import Decimal

    translations = {}
    for revision in tickets:
        for claim in revision['rows']:
            sheet = claim['details']
            path = tuple(sheet['languages'])
            key = claim['key'], claim['revision']
            translations.setdefault(path,{})[key] = (Decimal(str(sheet['cue_seconds'])),sheet['credits'])
    reviews = []
    for chain, cues in sorted(translations.items()):
        reviews.append({'language_chain': list(chain), 'edition_work_orders': len(cues),
                        'remaining_cue_seconds': str(sum(span for span, _ in cues.values())),
                        'credits_in_sample': sum(count for _, count in cues.values())})
    return {'translation_review_load': reviews, 'translation_admission': rejected_language_jobs(tickets), 'cue_integrity_refusals': sum(ticket['filters'].get('CUES_INCOMPLETE',0) for ticket in tickets)}


def rejected_language_jobs(tickets):
    review_gaps = {}
    for intake in tickets:
        key = intake['edition']
        issues = review_gaps.setdefault(key,{'wrong_path':0,'needs_skill':0,'reserved_tracks':0,'no_credits':0})
        issues['wrong_path'] += intake['filters'].get('LANGUAGE_CHAIN_NOT_REQUESTED',0)
        issues['needs_skill'] += intake['filters'].get('REVIEW_SKILL_GAP',0)
        issues['reserved_tracks'] += intake['filters'].get('CUE_REVIEW_ALREADY_CLAIMED',0)
        issues['no_credits'] += intake['filters'].get('ATTRIBUTION_MISSING',0)
    return [{'version':index,**stages} for index,stages in sorted(review_gaps.items())]
