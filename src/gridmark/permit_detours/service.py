from collections import Counter
from dataclasses import replace
import math

from ..model import ContractError, mapping
from .permit_detours_rules import check, district_closures, settings


def validate(body):
    return settings(mapping(body.get('operation', {}), 'operation'))


def assess(snapshot, request, entries, route):
    limits = validate(snapshot.policy)
    # Visible, in-region work orders only: hidden/stopped orders never reach this set.
    broadcast = district_closures(snapshot.rows, request, limits)
    accepted, reasons = [], Counter()
    for prior in entries:
        try:
            verdict = check(prior.row, request, limits, route, broadcast)
        except ContractError:
            reasons['INVALID_OPERATION_FIELDS'] += 1
            continue
        if verdict.denial:
            reasons[verdict.denial] += 1
        else:
            if not math.isfinite(verdict.multiplier) or not 0 <= verdict.multiplier <= 3:
                raise ContractError('INVALID_DOMAIN_WEIGHT')
            details = ({'type':'operator_check',**verdict.details},) if verdict.details else ()
            accepted.append(replace(prior, signal=prior.signal*verdict.multiplier,
                                    evidence=(*prior.evidence,*details)))
    return accepted, dict(reasons)
