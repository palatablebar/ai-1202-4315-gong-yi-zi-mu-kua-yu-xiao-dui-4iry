from dataclasses import dataclass, field

from ..primitives import Problem, integer, key, text, vector


@dataclass(frozen=True)
class Edition:
    number: int = 0
    stamp: str = 'empty'
    written_at: int = 0
    rows: dict = field(default_factory=dict)
    aliases: tuple = ()
    tombstones: dict = field(default_factory=dict)
    scoped: dict = field(default_factory=dict)

    def payload(self):
        return {'rows': self.rows, 'aliases': list(self.aliases),
                'tombstones': self.tombstones, 'scoped': self.scoped}


from collections import defaultdict
import unicodedata


def alias_entries(data):
    windows = defaultdict(list)
    result = []
    for entry in vector(data,'aliases',80):
        if not isinstance(entry,dict):
            raise Problem('ALIAS_OBJECT_REQUIRED','aliases')
        label = text(entry.get('term'),'term',70)
        replacement = text(entry.get('target'),'target',70)
        territory = key(entry.get('locale','any'),'locale')
        priority = integer(entry.get('priority',0),'priority',0,100)
        left = integer(entry.get('from',0),'from')
        right = integer(entry.get('until',4_102_444_800),'until')
        if left >= right:
            raise Problem('EMPTY_ALIAS_WINDOW','aliases')
        anchor = unicodedata.normalize('NFKC',label).casefold()
        windows[anchor,territory,priority].append((left,right))
        result.append(dict(term=label,target=replacement,locale=territory,priority=priority,**{'from':left,'until':right}))
    for scoped in windows.values():
        end = -1
        for current,close in sorted(scoped):
            if current < end:
                raise Problem('OVERLAPPING_ALIASES','aliases')
            end = close
    return tuple(result)
