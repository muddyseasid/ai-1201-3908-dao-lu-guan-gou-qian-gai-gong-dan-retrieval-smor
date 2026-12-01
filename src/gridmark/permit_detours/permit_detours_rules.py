from dataclasses import dataclass
from collections import deque

from ..model import ContractError, identifier, integer, mapping, sequence, strings
from .contracts import ItemAssessment


@dataclass(frozen=True)
class District:
    connections: dict
    crossings: frozenset
    crew_depth: int
    validity: int


def settings(config):
    paths = mapping(config.get('district_graph',{}),'district boundary graph')
    directed = {identifier(node,'node'):strings(following,'adjacent locations') for node,following in paths.items()}
    stops = frozenset(strings(config.get('closed_locations',[]),'fixed closures'))
    return District(directed,stops,integer(config.get('detour_hops',6),'walk distance',0,22),
                    integer(config.get('inspection_validity',3600),'inspection validity',30,86400))


def travel(graph, origin, excluded, deadline):
    frontier = deque([(origin,0)])
    reachable = {}
    while frontier:
        site, length = frontier.popleft()
        if site in reachable or site in excluded:
            continue
        reachable[site] = length
        if length==deadline:
            continue
        frontier.extend((place,length+1) for place in graph.get(site,()) if place not in reachable)
    return reachable


def usable_inspection(attrs, at, max_age):
    ledger = sequence(attrs.get('inspection_cards', []),'inspection cards',40)
    choices = {}
    for item in ledger:
        row = mapping(item,'inspection card')
        stamp = integer(row.get('issued'),'inspection time')
        if stamp>at or at-stamp>max_age:
            continue
        name = identifier(row.get('name'),'authority')
        code = integer(row.get('authority',1),'priority',1,25)
        issue = (code,stamp,row.get('accepted') is True)
        former = choices.get(name)
        if former is None or issue[:2]>former[:2] or (issue[:2]==former[:2] and not issue[2]):
            choices[name] = issue
    return {name for name,winner in choices.items() if winner[2]}


def derive_closed_intersections(notices, when):
    hidden = {}
    for raw in sequence(notices,'road restrictions',45):
        memo = mapping(raw,'closure announcement')
        point = identifier(memo.get('location'),'junction')
        at = integer(memo.get('confirmed_at'),'announcement time')
        start = integer(memo.get('closes'),'road closure')
        end = integer(memo.get('clears'),'road reopening')
        if end<=start:
            raise ContractError('INVERTED_TRAFFIC_NOTICE')
        if at>when or when>=end or when<start:
            continue
        entry = (at,memo.get('closed') is not False)
        hidden[point] = max(hidden.get(point,(-1,False)),entry)
    return frozenset(place for place,info in hidden.items() if info[1])


def undertake(permit, request):
    work_zone = permit.get('work_zone',request.region)
    approval = request.facets.get('contractor_class')
    classes = strings(permit.get('contractor_classes',[]),'approved contractor groups')
    if classes and approval not in classes:
        return False
    local = request.facets.get('work_zone')
    return not local or work_zone in (local,'all')


def handoff_evidence(distance, closures, directions, row):
    return {'detour_hops':distance,'verified_issuers':len(directions),
            'closure_count':len(closures),'work_order_revision':row['revision']}


def shift_code(row, request):
    rules = mapping(row.get('shift_checkpoints',{}),'shift checkpoints')
    active = request.facets.get('shift')
    if not active:
        return None, True
    note = rules.get(active)
    if note is None:
        return None,not rules
    seal = mapping(note,'shift confirmation')
    earliest = integer(seal.get('from'),'checkpoint staffed from')
    cutoff = integer(seal.get('through'),'checkpoint staffed through')
    can_enter = earliest<=request.at<cutoff
    return seal.get('desk'),can_enter


def check(row, request, limits, route):
    permit = row['attributes']
    if not undertake(permit,request):
        return ItemAssessment.refuse('CONTRACTOR_CLEARANCE_REQUIRED')
    checkpoint,open_for_crew=shift_code(permit,request)
    if not open_for_crew:
        return ItemAssessment.refuse('SHIFT_NOT_AUTHORIZED')
    wanted = request.facets.get('dispatch_from')
    permitted = strings(permit.get('issuer_checks', []),'issuer checks')
    if permitted and not set(permitted).issubset(usable_inspection(permit,request.at,limits.validity)):
        return ItemAssessment.refuse('INSPECTION_PENDING')
    if not wanted:
        return ItemAssessment(details={'permit':'desk_review','clearance_sources':len(permitted)})
    target = permit.get('work_node')
    if not target:
        return ItemAssessment.refuse('WORK_NODE_UNMAPPED')
    blocked = limits.crossings | set(strings(permit.get('closed_nodes',[]),'street restrictions'))
    visited_closures = derive_closed_intersections(permit.get('closures',[]),request.at)
    avoid = blocked | visited_closures
    paths = travel(limits.connections,wanted,avoid,limits.crew_depth)
    if target not in paths:
        return ItemAssessment.refuse('NO_APPROVED_DETOUR')
    length = paths[target]
    return ItemAssessment(1.12-.38*length/max(1,limits.crew_depth),handoff_evidence(length,avoid,permitted,row))
