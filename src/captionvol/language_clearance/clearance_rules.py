from ..primitives import Problem
from itertools import pairwise

from .contracts import allow, refuse


PRIOR_COMPLETIONS = 2.0
PRIOR_SHORTFALLS = 2.0
NEUTRAL_COMPLETION = PRIOR_COMPLETIONS / (PRIOR_COMPLETIONS + PRIOR_SHORTFALLS)


def completion_outlook(signal):
    """Smoothed completion rate from exposure/outcome feedback, or None.

    Distinct exposure receipts are the opportunities; a successful outcome
    counts only when its receipt was exposed. Additive smoothing keeps hot
    listings from winning on raw completion counts and keeps small samples
    from looking perfect. None means the listing has no usable feedback.
    """
    if signal is None:
        return None
    shown = {item['receipt'] for item in signal.exposure}
    if not shown:
        return None
    finished = {item['receipt'] for item in signal.outcome if item.get('success') is True}
    completed = len(shown & finished)
    score = (completed + PRIOR_COMPLETIONS) / (len(shown) + PRIOR_COMPLETIONS + PRIOR_SHORTFALLS)
    return {'exposures': len(shown), 'completions': completed, 'score': round(score, 6)}


def rank_offerings(offerings):
    """Re-rank by completion feedback; without any usable feedback keep the base order."""
    if not any(result.details['completion'] for result in offerings):
        return sorted(offerings, key=lambda result: (-result.value, result.hit.row['key']))

    def ordering(result):
        outlook = result.details['completion']
        score = NEUTRAL_COMPLETION if outlook is None else outlook['score']
        return (-score, -result.value, result.hit.row['key'])

    return sorted(offerings, key=ordering)


def durations(timecodes):
    if not timecodes or len(timecodes) % 2:
        return None
    pairs = list(zip(timecodes[::2], timecodes[1::2], strict=True))
    if any(early < 0 or late <= early for early, late in pairs):
        return None
    if any(first[1] > second[0] for first, second in pairwise(pairs)):
        return None
    return tuple(late-early for early,late in pairs)


def evaluate(hits, bidder, frame, states, intent):
    offerings, unavailable = [], []
    for hit in hits:
        assignment = hit.row['fields']
        path = (assignment['source_lang'], assignment['previous_lang'], assignment['target_lang'])
        if path[0] != bidder.source_lang or path[-1] != bidder.target_lang:
            unavailable.append(refuse(hit, 'LANGUAGE_CHAIN_NOT_REQUESTED'))
            continue
        if path[0] == path[2] or path[1] == path[2]:
            unavailable.append(refuse(hit, 'LANGUAGE_HANDOFF_CYCLE'))
            continue
        missing = set(assignment['reviewers']) - set(bidder.available)
        if missing:
            unavailable.append(refuse(hit, 'REVIEW_SKILL_GAP', required=sorted(missing)))
            continue
        length = durations(assignment['cue_bounds'])
        if length is None or sum(length) < bidder.min_seconds:
            unavailable.append(refuse(hit, 'CUES_INCOMPLETE'))
            continue
        if bidder.require_credit and not assignment['credits']:
            unavailable.append(refuse(hit, 'ATTRIBUTION_MISSING'))
            continue
        lock = states.get(hit.row['key'])
        if lock and any(claim['opens'] <= frame.at < claim['closes'] for claim in lock.reservations):
            unavailable.append(refuse(hit, 'CUE_REVIEW_ALREADY_CLAIMED'))
            continue
        dense = sum(length)/len(length)
        offerings.append(allow(hit, 'CHAIN_READY', sum(length)+hit.score, languages=path, cue_seconds=sum(length),
                               average_cue_length=dense, credits=assignment['credits'],
                               completion=completion_outlook(lock)))
    return rank_offerings(offerings) + unavailable



def caption_timing(hit, requirements, frame):
    """Review proof counts cue pairs against the source timing map."""
    listing = hit.row
    row = listing['fields']
    value = len(row['cue_bounds'])//2
    return {
        'cue_segment_count': round(value, 6),
        'published_cue_bounds': row['cue_bounds'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.source_lang == self.target_lang:
        raise Problem('SOURCE_AND_TARGET_LANGUAGE_IDENTICAL')



def subtitle_disposition(requirements, confirmed, excluded):
    review = {
        'source_language': requirements.source_lang,
        'requested_language': requirements.target_lang,
        'requested_review_seconds': requirements.min_seconds,
    }
    effects = {reason:0 for reason in ('REVIEW_SKILL_GAP', 'CUES_INCOMPLETE')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('cue_seconds')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_cue_seconds'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'language_check':review}
