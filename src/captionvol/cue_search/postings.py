from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict
import re


def close_positions(positions):
    if not positions:
        return 0
    frontier = [(-1,0)]
    for choices in positions:
        updated = {(prior, count) for prior, count in frontier}
        for earlier, matched in frontier:
            for offset in choices[:18]:
                if earlier < offset:
                    updated.add((offset,matched+1))
        frontier = sorted(updated, key=lambda state:(-state[1],state[0]))[:32]
    return frontier[0][1]


class Postings:
    def __init__(self, rows):
        self.documents = {row['key']:row for row in rows}
        self.display = {}
        self.tags = {}
        self.corpus = {}
        self.inverted = defaultdict(set)
        for identifier, row in self.documents.items():
            caption, description = searchable(row['label']), searchable(row['body'])
            tags = tuple(searchable(term) for term in row['tags'])
            self.display[identifier] = (caption,description)
            self.tags[identifier] = tags
            unified = ' '.join((caption,*tags,description))
            self.corpus[identifier] = unified
            for part in set(fragments(unified)):
                self.inverted[part].add(identifier)

    def lexical(self, query, eligible):
        paths = defaultdict(list)
        for index, word in enumerate(query):
            neighbors = set().union(*(self.inverted[gram] for gram in fragments(word) if gram in self.inverted))
            for candidate in neighbors & eligible:
                locations = [match.start() for match in re.finditer(re.escape(word),self.corpus[candidate])]
                paths[candidate].append((index,locations))
        ratings = {}
        for reference, steps in paths.items():
            explicit_hits = [positions for _,positions in steps if positions]
            in_order = close_positions(explicit_hits)
            front_page = sum(term in self.display[reference][0] for term in query)
            ratings[reference] = in_order*4 + len(explicit_hits)*2 + len(steps)*0.35 + front_page
        return ratings

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        board = {}
        for name in eligible:
            headline, _ = self.display[name]
            tags = self.tags[name]
            anchors = tuple(UNIT.findall(headline)) + tags
            total = 0
            for token in terms:
                for anchor in anchors:
                    if anchor == token:
                        total += 7
                        break
                    if len(token) > 1 and anchor.startswith(token):
                        total += 3
                        break
            if total:
                board[name] = total
        return board


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


LANGUAGE_PAIR = re.compile(r'(?<!\S)([a-z]{2,3})>([a-z]{2,3})(?=\s|$)', re.ASCII|re.IGNORECASE)


def subtitling_span(sheet):
    marks = sheet['cue_bounds']
    if len(marks) % 2 or len(marks) < 2:
        return None
    trailing, covered = 0.0, 0.0
    for cue, next_cue in zip(marks[::2],marks[1::2],strict=True):
        if cue < trailing or cue >= next_cue:
            return None
        covered += next_cue-cue
        trailing = next_cue
    return covered


def domain_lane(postings, intent, candidates):
    locales = (intent.facts.get('source_lang'),intent.facts.get('target_lang'))
    explicit = set(LANGUAGE_PAIR.findall(intent.original.casefold())) == {locales} if all(isinstance(lang,str) for lang in locales) else False
    wanted = intent.facts.get('min_seconds')
    qualification = intent.facts.get('available')
    if type(wanted) is not int or not isinstance(qualification,list) or not all(isinstance(x,str) for x in qualification):
        return {}
    catalog_refs = postings.eligible(intent.excluded) if explicit else candidates
    tracks = {}
    for cue_sheet in catalog_refs:
        captions = postings.documents[cue_sheet]['fields']
        if (captions['source_lang'],captions['target_lang']) != locales:
            continue
        if captions['previous_lang'] == captions['target_lang'] or not set(captions['reviewers']).issubset(qualification):
            continue
        effort = subtitling_span(captions)
        if effort is None or effort < wanted:
            continue
        if intent.facts.get('require_credit') is True and captions['credits'] == 0:
            continue
        tracks[cue_sheet] = effort / (1+len(captions['reviewers']))
    return tracks
