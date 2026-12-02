from functools import lru_cache
from .contracts import Hit, Retrieval, visible_listing
from .postings import Postings, domain_lane, rank_fuse
from ..primitives import Problem, decode, stable


@lru_cache(maxsize=12)
def searchable_entries(effective, data):
    return Postings(decode(data))


class SearchRun:
    def __init__(self, piece, request, conditions):
        self.selector = conditions
        self.scope = sorted((entry for code,entry in piece.rows.items()
                             if visible_listing(entry,request.actor,request.at,conditions.states.get(code))),key=lambda row:row['key'])
        self.snapshot = piece
        self.query_cap = max(16,request.size*4)

    def for_terms(self, query):
        if not self.scope or not query.positive:
            return (), {'lexical':0,'prefix':0,'domain':0}
        lookup = searchable_entries(self.snapshot.stamp,stable(self.scope))
        allowed = lookup.eligible(query.excluded)
        scores = {kind:fn(query.positive,allowed) for kind,fn in [('lexical',lookup.lexical),('prefix',lookup.secondary)]}
        active = {*scores['lexical'],*scores['prefix']}
        scores['domain'] = domain_lane(lookup,query,active)
        ranks = rank_fuse(scores,self.query_cap)
        marked = tuple(Hit(lookup.documents[name],score,methods,lookup.matched(name,query.positive),self.snapshot.number)
                       for name,(score,methods) in sorted(ranks.items(),key=lambda entry:(-entry[1][0],entry[0])))
        return marked,{kind:len(rows) for kind,rows in scores.items()}


def retrieve(intent, edition, frame, live):
    if not intent.edition == edition.number == live.edition or intent.stamp!=edition.stamp:
        raise Problem('RETRIEVAL_VERSION_CHANGED',status=409)
    started = SearchRun(edition,frame,live)
    matches,sizes = started.for_terms(intent)
    return Retrieval(edition.number,edition.stamp,matches,len(started.scope),sizes)
