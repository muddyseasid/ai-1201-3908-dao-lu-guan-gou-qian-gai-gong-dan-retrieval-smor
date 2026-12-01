from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class ItemAssessment:
    multiplier: float = 1.0
    details: Mapping | None = None
    denial: str = ''

    @classmethod
    def refuse(cls, reason):
        return cls(0, None, reason)
