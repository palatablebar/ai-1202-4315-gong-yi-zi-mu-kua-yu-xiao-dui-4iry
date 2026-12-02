from collections import defaultdict
from decimal import Decimal
from ..primitives import Problem


def apply_changes(previous, incoming):
    additions = {row['key']:row for row in incoming if not row['withdraw']}
    cancellations = {row['key']:row for row in incoming if row['withdraw']}
    serialized = previous.rows
    unchanged = set()
    for identifier in additions.keys() | cancellations.keys():
        proposed = additions.get(identifier,cancellations.get(identifier))
        deleted_at = previous.tombstones.get(identifier,0)
        previous_row = serialized.get(identifier)
        current_rev = max(deleted_at,previous_row['revision'] if previous_row else 0)
        input_rev = proposed['revision']
        if current_rev != input_rev:
            if input_rev < current_rev:
                raise Problem('STALE_SOURCE_REVISION',identifier,409)
            continue
        matches_delete = identifier in cancellations and deleted_at == input_rev
        if proposed != previous_row and not matches_delete:
            raise Problem('EDITION_RECORD_CONFLICT',identifier,409)
        unchanged.add(identifier)
    added = additions.keys()-unchanged
    cancelled = cancellations.keys()-unchanged
    survivors = {ref:serialized[ref] for ref in sorted(serialized.keys()-cancelled)}
    output = survivors | {ref:additions[ref] for ref in added}
    erased = previous.tombstones | {ref:cancellations[ref]['revision'] for ref in cancelled}
    scope = {ref:entry for ref,entry in previous.scoped.items() if ref not in cancelled}
    scope |= {ref:additions[ref]['audience'] for ref in added}
    return output,erased,scope,sorted(added | cancelled),sorted(unchanged)


def recover_rows(active, archive):
    cancellations = {key for key, old in archive.rows.items() if active.tombstones.get(key,0) >= old['revision']}
    effective = archive.rows.keys()-cancellations
    restored = {}
    for ref in sorted(effective):
        source = archive.rows[ref]
        active_roles = active.scoped.get(ref, source['audience'])
        original_roles = source['audience']
        shared = [role for role in original_roles if ('all' in active_roles or role in active_roles)]
        if 'all' in original_roles:
            shared = active_roles
        restored[ref] = {**source,'audience':sorted(shared)}
    return restored, active.tombstones.copy(), active.scoped.copy()


def review_seconds(segment_map):
    if len(segment_map) % 2:
        return None
    last, total = Decimal(0), Decimal(0)
    for start, end in zip(segment_map[::2], segment_map[1::2]):
        low, high = Decimal(str(start)), Decimal(str(end))
        if low < last or low >= high:
            return None
        total += high-low
        last = high
    return total


def summarize_change(before, after):
    translations = defaultdict(list)
    reassignments, damaged = [], []
    for cue_id, order in sorted(after.items()):
        cue = order['fields']
        chain = (cue['previous_lang'], cue['source_lang'], cue['target_lang'])
        span = review_seconds(cue['cue_bounds'])
        if span is None:
            damaged.append(cue_id)
        else:
            translations[chain].append({'track': cue_id, 'cue_time_seconds': str(span), 'credit_count': cue['credits'],
                                        'skills_required': sorted(cue['reviewers'])})
        if cue_id in before:
            earlier = before[cue_id]['fields']
            if tuple(earlier[key] for key in ('previous_lang','source_lang','target_lang')) != chain:
                reassignments.append(cue_id)
    backlog = [{'previous_language': prev, 'source_language': origin, 'target_language': target, 'track_queue': jobs}
               for (prev,origin,target), jobs in sorted(translations.items())]
    return {'language_chain_backlog': backlog, 'changed_translation_path': reassignments, 'corrupt_cue_sheets': damaged}
