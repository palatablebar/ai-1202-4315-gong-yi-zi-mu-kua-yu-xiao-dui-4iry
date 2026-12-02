import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


class Dictionary:
    def __init__(self, rules, locale, at):
        self.branches = {}
        for rule in rules:
            term = normalized(rule['term'])
            supported = rule['locale'] in ('any',locale)
            if not term or not supported or not rule['from'] <= at < rule['until']:
                continue
            node = self.branches
            for char in term:
                node = node.setdefault(char,{})
            priority = rule['priority']*2+int(locale!='any' and rule['locale']==locale)
            node.setdefault(None,set()).add((normalized(rule['target']),priority))

    @staticmethod
    def word_char(char):
        return bool(char) and char.isascii() and char.isalnum()

    def matches(self, query, denied):
        size = len(query)
        for left in range(size):
            if left in denied:
                continue
            if left and self.word_char(query[left]) and self.word_char(query[left-1]):
                continue
            node = self.branches
            for pos in range(left,size):
                if pos in denied or query[pos] not in node:
                    break
                node = node[query[pos]]
                right = pos+1
                if right < size and self.word_char(query[pos]) and self.word_char(query[right]):
                    continue
                for replacement,preference in sorted(node.get(None,())):
                    yield left,right,replacement,preference


def select_matches(options):
    from collections import defaultdict
    by_left = defaultdict(list)
    for candidate in options:
        by_left[candidate[0]].append(candidate)
    order, end = [], 0
    for position, alternatives in sorted(by_left.items()):
        if position < end:
            continue
        chosen = min(alternatives,key=lambda span:(-span[3],-span[1],span[2]))
        order.append(chosen)
        end = chosen[1]
    return order


def expand(raw, aliases, locale, at):
    normalized_text, coordinates = normalize_with_offsets(raw)
    deny = set()
    for clause in re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',normalized_text):
        deny.update(range(clause.start(),clause.end()))
    lexicon = Dictionary(aliases,locale,at)
    edits = select_matches(tuple(lexicon.matches(normalized_text,deny)))
    cursor = 0
    seen, expanded = [], []
    for begin,end,value,weight in edits:
        start,finish = coordinates[begin][0],coordinates[end-1][1]
        if cursor > start:
            continue
        expanded.append(raw[cursor:start])
        expanded.append(' '+value+' ')
        seen.append(Span(start,finish,raw[start:finish],value,weight))
        cursor = finish
    expanded.append(raw[cursor:])
    report = ' '.join(''.join(expanded).split())
    if len(report)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return report,tuple(seen)


def signed_terms(query):
    token_blocks = re.findall(r'\S+',re.sub('[；;,，、]',' ',query))
    accepted = dict()
    discarded = dict()
    for token in token_blocks:
        is_mask = token.startswith(('排除:', '-', '!'))
        live = discarded if is_mask else accepted
        folded = token.removeprefix('排除:').lstrip('!-')
        for term in tokens(folded):
            live.setdefault(term,len(live))
    return tuple(accepted.keys()),tuple(discarded.keys())

INLINE_FOCUS = re.compile(r'(?<!\S)目标语=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = key(value, 'target_lang')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_TARGET_LANG', 'target_lang') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_TARGET_LANG', 'target_lang')
        qualifier = parsed
    if qualifier is not None:
        if 'target_lang' in filtered and filtered['target_lang'] != qualifier:
            raise Problem('CONFLICTING_INLINE_TARGET_LANG', 'target_lang')
        filtered['target_lang'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
