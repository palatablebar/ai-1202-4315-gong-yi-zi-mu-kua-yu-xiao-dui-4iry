from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class LanguageBridge:
    source_lang: str
    target_lang: str
    available: tuple[str, ...]
    min_seconds: int
    require_credit: bool

    @classmethod
    def read(cls, values):
        supported = {'available', 'locale', 'min_seconds', 'require_credit', 'source_lang', 'target_lang'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        require_credit = values.get('require_credit')
        if type(require_credit) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'require_credit')
        parsed = cls(
            source_lang=text(values.get('source_lang'), 'source_lang'),
            target_lang=text(values.get('target_lang'), 'target_lang'),
            available=words(values.get('available'), 'available'),
            min_seconds=integer(values.get('min_seconds'), 'min_seconds', 1, 6000),
            require_credit=require_credit,
        )
        return parsed
