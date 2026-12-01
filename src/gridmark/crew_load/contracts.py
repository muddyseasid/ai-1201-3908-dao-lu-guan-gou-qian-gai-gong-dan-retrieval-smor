from dataclasses import dataclass, field
from typing import Mapping

from ..model import ContractError, integer, mapping, number


@dataclass(frozen=True)
class SignalPolicy:
    baseline: float
    history: int
    source: Mapping = field(default_factory=dict)

    @classmethod
    def parse(cls, policy):
        settings = mapping(policy.get('signal', {}), 'signal')
        return cls(number(settings.get('baseline', .72), 'baseline', .01, 2),
                   integer(settings.get('history', 43200), 'history', 1, 604800), settings)


@dataclass(frozen=True)
class Cohort:
    lane: str = 'standard'
    experiment: str = ''
    reason: str = 'DEFAULT_ROUTE'
    bucket: int | None = None


def observation_value(entry, *, at, history, key='value', maximum=1.0):
    if not isinstance(entry, dict):
        return None, 'MALFORMED_SIGNAL'
    seen = entry.get('observed_at')
    if type(seen) is not int or seen < 0:
        return None, 'BAD_OBSERVATION_TIME'
    if seen > at:
        return None, 'FUTURE_SIGNAL'
    if at - seen > history:
        return None, 'EXPIRED_SIGNAL'
    try:
        value = number(entry.get(key), key, 0, maximum)
    except ContractError:
        return None, 'INVALID_VALUE'
    return value, 'CURRENT'


@dataclass(frozen=True)
class WeightSummary:
    origins: Mapping
    count: int
    fallback: int
    zero: int
    mass: float

    @classmethod
    def result(cls, origins, adjusted):
        from math import fsum
        real_sources = {'CALIBRATED_PROOF', 'TIME_DECAY', 'LOAD_MEDIAN', 'FEATURE_V1', 'FEATURE_V2', 'ASSIGNED_LANE'}
        flags = frozenset({'LANE_MISMATCH', 'NOT_EXPERIMENT_SPECIFIC'})
        degraded = sum(count for code, count in origins.items() if code not in real_sources and code not in flags)
        return cls(dict(origins), len(adjusted), degraded, sum(hit.signal == 0 for hit in adjusted),
                   round(fsum(hit.signal for hit in adjusted), 7))
