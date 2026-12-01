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
    propagation_authority: int


@dataclass(frozen=True, order=True)
class Notice:
    # Ranking tuple drives "highest authority, then latest confirmation" resolution.
    order: tuple
    location: str
    closed: bool


def settings(config):
    paths = mapping(config.get('district_graph',{}),'district boundary graph')
    directed = {identifier(node,'node'):strings(following,'adjacent locations') for node,following in paths.items()}
    stops = frozenset(strings(config.get('closed_locations',[]),'fixed closures'))
    return District(directed,stops,integer(config.get('detour_hops',6),'walk distance',0,22),
                    integer(config.get('inspection_validity',3600),'inspection validity',30,86400),
                    integer(config.get('propagation_authority',2),'propagation authority',1,25))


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


def _notice(raw, when):
    """Validate and time-filter one announcement. Returns None when not active at `when`.

    Malformed rows raise ContractError so a permit's own bad data is still rejected
    loudly by the per-candidate assessment; district aggregation swallows that error
    instead of letting one poisoned work order drop every dispatch.
    """
    memo = mapping(raw,'closure announcement')
    point = identifier(memo.get('location'),'junction')
    at = integer(memo.get('confirmed_at'),'announcement time')
    start = integer(memo.get('closes'),'road closure')
    end = integer(memo.get('clears'),'road reopening')
    authority = integer(memo.get('authority',1),'closure authority',1,25)
    if end<=start:
        raise ContractError('INVERTED_TRAFFIC_NOTICE')
    if at>when or when>=end or when<start:
        return None
    return Notice((authority,at),point,memo.get('closed') is not False)


def _winners(notices):
    """Keep only the strongest observation per junction (authority, then confirmation)."""
    chosen = {}
    for notice in notices:
        if notice is None:
            continue
        incumbent = chosen.get(notice.location)
        if incumbent is None or notice.order > incumbent.order:
            chosen[notice.location] = notice
    return chosen


def derive_closed_intersections(notices, when):
    """Closures a work order enforces on its own crew.

    Every active announcement still binds the issuing permit, so a crew can never
    route through its own low-authority temporary closure.
    """
    winners = _winners([_notice(raw,when) for raw in sequence(notices,'road restrictions',45)])
    return frozenset(point for point,notice in winners.items() if notice.closed)


def district_closures(rows, request, limits):
    """Broadcast authoritative, active closures across every crew in the district.

    Only announcements reaching the authority threshold propagate, which keeps a
    weak provisional closure from flagging the whole district as impassable. A later
    high-authority reopening wins at its junction and restores traffic. Rows have
    already passed region/role visibility filtering, so stopped or hidden work orders
    never leak their announcements to external crews.
    """
    shared = []
    for row in rows.values():
        if row.get('region') not in ('all', request.region):
            continue
        permit = mapping(row.get('attributes', {}), 'attributes')
        for raw in sequence(permit.get('closures', []), 'road restrictions', 45):
            try:
                notice = _notice(raw, request.at)
            except ContractError:
                continue
            if notice is not None and notice.order[0] >= limits.propagation_authority:
                shared.append(notice)
    winners = _winners(shared)
    return frozenset(point for point,notice in winners.items() if notice.closed)


def undertake(permit, request):
    work_zone = permit.get('work_zone',request.region)
    approval = request.facets.get('contractor_class')
    classes = strings(permit.get('contractor_classes',[]),'approved contractor groups')
    if classes and approval not in classes:
        return False
    local = request.facets.get('work_zone')
    return not local or work_zone in (local,'all')


def handoff_evidence(distance, closures, directions, row, propagated=frozenset(), local=frozenset()):
    return {'detour_hops':distance,'verified_issuers':len(directions),
            'closure_count':len(closures),'propagated_closures':len(propagated),
            'local_closures':len(local),'work_order_revision':row['revision']}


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


def check(row, request, limits, route, district=frozenset()):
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
    fixed = limits.crossings | set(strings(permit.get('closed_nodes',[]),'street restrictions'))
    local = derive_closed_intersections(permit.get('closures',[]),request.at)
    # Own announcements always bind this crew; authoritative peers arrive via district.
    avoid = fixed | local | district
    paths = travel(limits.connections,wanted,avoid,limits.crew_depth)
    if target not in paths:
        return ItemAssessment.refuse('NO_APPROVED_DETOUR')
    length = paths[target]
    evidence = handoff_evidence(length,avoid,permitted,row,
                                propagated=district-(fixed|local),local=local)
    return ItemAssessment(1.12-.38*length/max(1,limits.crew_depth),evidence)
