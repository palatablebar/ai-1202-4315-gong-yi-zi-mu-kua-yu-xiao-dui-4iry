from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class CaptionDropsAttributes:
    source_lang: str
    target_lang: str
    previous_lang: str
    reviewers: tuple[str, ...]
    cue_bounds: list[float]
    credits: int

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'source_lang', 'target_lang', 'previous_lang', 'reviewers', 'cue_bounds', 'credits'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'source_lang' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'source_lang')
        source_lang = text(attributes['source_lang'], 'source_lang', 96)
        if 'target_lang' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'target_lang')
        target_lang = text(attributes['target_lang'], 'target_lang', 96)
        if 'previous_lang' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'previous_lang')
        previous_lang = text(attributes['previous_lang'], 'previous_lang', 96)
        if 'reviewers' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'reviewers')
        reviewers = words(attributes['reviewers'], 'reviewers')
        if 'cue_bounds' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'cue_bounds')
        cue_bounds = [real(edge, 'cue_bounds', 0, 24000) for edge in vector(attributes['cue_bounds'], 'cue_bounds', 45)]
        if 'credits' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'credits')
        credits = integer(attributes['credits'], 'credits', 0, 500)
        return cls(
            source_lang=source_lang,
            target_lang=target_lang,
            previous_lang=previous_lang,
            reviewers=reviewers,
            cue_bounds=cue_bounds,
            credits=credits,
        )

    def export(self):
        return {
            'source_lang': self.source_lang,
            'target_lang': self.target_lang,
            'previous_lang': self.previous_lang,
            'reviewers': self.reviewers,
            'cue_bounds': self.cue_bounds,
            'credits': self.credits,
        }


def subtitle_language_path(fields):
    if any(not part.isascii() or not part.isalpha() or not 2 <= len(part) <= 3 for part in [fields['source_lang'],fields['target_lang'],fields['previous_lang']]):
        raise Problem('INVALID_CAPTION_LANGUAGE')


def validate_fields(fields, schema):
    verified = CaptionDropsAttributes.read(fields).export()
    subtitle_language_path(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, candidate_rows in versions.items():
        winner_line, winner = max(candidate_rows, key=lambda pair: (pair[1]['revision'], -pair[0]))
        same = [(line, value) for line, value in candidate_rows if value['revision'] == winner['revision']]
        conflict = any(value != winner for _,value in same)
        if not conflict:
            ordered.append(winner)
        for row_number, contender in candidate_rows:
            if contender['revision'] < winner['revision']:
                cause = 'OUTDATED_SHIPMENT_RECORD'
            elif conflict:
                cause = 'TOP_REVISION_DISAGREEMENT'
            elif row_number == winner_line:
                continue
            else:
                cause = 'REPEATED_SHIPMENT_LINE'
            rejected.append({'line': row_number, 'error': cause, 'key': identity})
    ordered.sort(key=lambda row: (row['revision'], row['key']))
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
