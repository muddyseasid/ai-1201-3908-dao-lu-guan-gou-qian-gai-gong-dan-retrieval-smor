from collections import Counter
from dataclasses import replace
import math

from ..model import ContractError
from .contracts import SignalPolicy
from .load_estimator import configure, pick_route, weight


def validate(policy):
    return configure(SignalPolicy.parse(policy))


def calibrate(snapshot, request, candidates, observations):
    policy = SignalPolicy.parse(snapshot.policy)
    limits = configure(policy)
    cohort = pick_route(request, observations, limits)
    report = Counter()
    adjusted = []
    for candidate in candidates:
        value, origin = weight(candidate.row, request, cohort, policy, limits)
        if not math.isfinite(value) or value < 0:
            raise ContractError('NON_FINITE_WEIGHT')
        report[origin] += 1
        adjusted.append(replace(candidate, signal=value,
                                evidence=(*candidate.evidence, {'type': 'signal', 'origin': origin})))
    return cohort, adjusted, dict(report)


def distribution(snapshot, request, hits, outcomes):
    from .contracts import WeightSummary
    cohort, scoring, origin = calibrate(snapshot, request, hits, outcomes)
    return cohort, scoring, WeightSummary.result(origin, scoring)


def time_window(policy, at):
    limits = SignalPolicy.parse(policy)
    first = max(0, at-limits.history)
    return {'first_observation': first, 'before':at, 'maximum_age':limits.history,
            'seconds_covered': max(0,at-first)}


def epoch_horizon(snapshot, at):
    options = time_window(snapshot.policy, at)
    options['policy_generation'] = snapshot.version
    return options
