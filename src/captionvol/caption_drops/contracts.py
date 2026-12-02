from dataclasses import dataclass, asdict
from typing import Any

from ..primitives import Problem, integer, key, record, text, vector, words


@dataclass(frozen=True)
class Listing:
    key: str
    revision: int
    label: str
    body: str
    market: str
    group: str
    opens: int
    closes: int
    audience: tuple[str, ...]
    tags: tuple[str, ...]
    fields: dict[str, Any]
    withdraw: bool = False

    def envelope(self):
        return dict(asdict(self),audience=list(self.audience),tags=list(self.tags))

    @classmethod
    def read(cls, raw, market):
        document = record(raw,'row')
        label = key(document.get('key'),'key')
        version = integer(document.get('revision'),'revision',1)
        cancelled = document.get('withdraw',False)
        if type(cancelled) is not bool:
            raise Problem('BOOLEAN_REQUIRED','withdraw')
        if cancelled:
            excess = document.keys() - {'key','revision','withdraw'}
            if excess:
                raise Problem('WITHDRAW_MUST_BE_BARE')
            return cls(label,version,'','',market,'',0,0,(),(),{},True)
        scalars = read_content(document,market)
        attributes = record(document.get('fields'),'fields')
        if len(attributes)>30:
            raise Problem('TOO_MANY_FIELDS','fields')
        return cls(key=label,revision=version,fields=attributes,**scalars)


def read_content(document, market):
    result = {'label':text(document.get('label'),'label',100),'body':text(document.get('body'),'body',1600)}
    result['opens'],result['closes'] = (integer(document.get(name),name,initial) for name,initial in [('opens',0),('closes',1)])
    if result['opens']>=result['closes']:
        raise Problem('EMPTY_INTERVAL','closes')
    result['market'] = key(document.get('market'),'market')
    if result['market']!=market:
        raise Problem('FOREIGN_MARKET','market')
    result['group'] = key(document.get('group'),'group')
    allowed = tuple(words(document.get('audience',['reader','reviewer']),'audience',4))
    if not allowed or set(allowed).difference(('reader','reviewer','operator','all')):
        raise Problem('UNKNOWN_AUDIENCE','audience')
    result.update(audience=allowed,tags=words(document.get('tags',[]),'tags',18))
    return result


@dataclass(frozen=True)
class ImportRequest:
    batch: str
    rows: tuple

    @classmethod
    def read(cls, raw):
        return cls(key(raw.get('batch'), 'batch'), tuple(vector(raw.get('rows'), 'rows', 400)))
