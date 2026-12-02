from .contracts import SearchTerms
from .rewrite import expand, extract_focus, signed_terms
from ..primitives import Problem, key


class QueryTurn:
    def __init__(self, incoming, published):
        self.frame = incoming
        self.edition = published
        self.question = incoming.question
        self.referenced = False

    def resume(self, conversation):
        if self.frame.follows == self.frame.request:
            raise Problem('SELF_REFERENCE','follows',409)
        if not conversation:
            raise Problem('UNKNOWN_PREVIOUS_REQUEST','follows',404)
        if conversation['edition'] > self.edition.number:
            raise Problem('FOLLOW_UP_EDITION_MISMATCH','follows',409)
        if self.question.casefold() in ('','呢','那这个呢','还有呢','同前','同一项','what about it'):
            self.referenced = True
            self.question = conversation['question']

    def resolve(self):
        if not self.question:
            raise Problem('EMPTY_SEARCH','query')
        raw, hints = extract_focus(self.question,self.frame.facts)
        where = key(hints.get('locale','any'),'locale')
        searchable,evidence = expand(raw,self.edition.aliases,where,self.frame.at)
        positive,blocked = signed_terms(searchable)
        return SearchTerms(self.edition.number,self.edition.stamp,self.question,searchable,positive,blocked,evidence,self.referenced,hints)


def prepare(frame, edition, previous=None):
    turn = QueryTurn(frame,edition)
    if frame.follows:
        turn.resume(previous)
    return turn.resolve()
