from collections import defaultdict, deque
from dataclasses import dataclass
from fractions import Fraction

from ..model import integer, mapping
from .contracts import canonical_order, render


@dataclass(frozen=True)
class Quota:
    routes: dict
    fill: bool
    maximum: int


def configure(rule):
    settings = rule.settings
    sizes = {key: integer(value, 'weight', 1, 50) for key,value in mapping(settings.get('weights', {}), 'weights').items()}
    fill = settings.get('redistribute', True)
    if type(fill) is not bool:
        raise ValueError('BAD_REDISTRIBUTION_FLAG')
    return Quota(sizes, fill, integer(settings.get('max_per_group', 10), 'max_per_group', 1, 30))


def apportion(weights, units):
    denominator = sum(weights.values())
    if not denominator:
        return {}
    exact = {key: Fraction(units * weight, denominator) for key, weight in weights.items()}
    whole = {key: int(quota) for key,quota in exact.items()}
    remainder = units - sum(whole.values())
    for key in sorted(exact, key=lambda key: (whole[key]-exact[key], key))[:remainder]:
        whole[key] += 1
    return whole


def budget_details(desired, picked, source):
    summary = []
    for group in sorted(desired):
        used = picked[group]
        capacity = len(source[group])+used
        drift = used-desired[group]
        decision = 'extra' if drift>0 else 'short' if drift<0 else 'met'
        row = {'group':group, 'assigned':desired[group], 'shown':used, 'in_supply':capacity,
               'deviation':drift, 'decision':decision}
        summary.append(row)
    return summary


def trace_fill(groups, budgets, used):
    available = sum(len(entries) for entries in groups.values())
    shortage = 0
    above = 0
    for route, allocated in budgets.items():
        difference = used[route]-allocated
        if difference>=0:
            above += difference
        else:
            shortage -= difference
    return {'budgeted':sum(budgets.values()),'used':sum(used.values()),'shortfall':shortage,
            'redistributed_entries':above,'remaining_candidates':available}


def slot_sources(output, planned, total_slots):
    records = []
    usage = defaultdict(int)
    for offset, hit in enumerate(output,1):
        domain = hit.row['group']
        usage[domain] += 1
        actual = usage[domain]
        row = render(hit)
        row.update({'group_position':actual,'redistributed':actual>planned[domain],
                    'decision_position':offset,'slots_at_request':total_slots})
        records.append(row)
    return records


def decide(snapshot, request, cohort, pool, limit, rule):
    bins = defaultdict(deque)
    for hit in canonical_order(pool):
        bins[hit.row['group']].append(hit)
    budgets = apportion({key: rule.routes.get(key, 1) for key in bins}, limit)
    taken = dict.fromkeys(bins, 0)
    queue = {key: budget for key,budget in budgets.items() if budget}
    output = []
    while queue and len(output) < limit:
        for key in sorted(queue, key=lambda current: (-queue[current], current)):
            if bins[key] and taken[key] < rule.maximum and len(output) < limit:
                output.append(bins[key].popleft())
                taken[key] += 1
            queue[key] -= 1
        queue = {key: slots for key,slots in queue.items() if slots and bins[key] and taken[key] < rule.maximum}
    if rule.fill and len(output) < limit:
        for hit in canonical_order([hit for bucket in bins.values() for hit in bucket]):
            key = hit.row['group']
            if taken[key] < rule.maximum and len(output) < limit:
                output.append(hit)
                taken[key] += 1
    details = slot_sources(output,budgets,limit)
    return {'items': details, 'allocation': taken, 'slot_trace':budget_details(budgets,taken,bins),
            'planned_allocation': budgets, 'unused_slots': limit-len(output),'totals':trace_fill(bins,budgets,taken)}
