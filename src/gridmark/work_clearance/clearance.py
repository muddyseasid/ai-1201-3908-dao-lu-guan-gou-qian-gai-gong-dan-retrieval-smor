from dataclasses import dataclass

from ..model import ContractError, identifier, integer, mapping, sequence, strings
from .contracts import Window


@dataclass(frozen=True)
class Clearance:
    current: int
    cutoff: int
    roles: tuple
    regions: tuple
    lead: int


def compile_rules(settings):
    schedule = mapping(settings.get('clearances', {}), 'clearances')
    timings = {}
    default = integer(settings.get('lead', 0), 'lead', 0, 86400)
    for name, raw in schedule.items():
        rule = mapping(raw, 'clearance')
        timings[identifier(name, 'clearance policy')] = Clearance(
            integer(rule.get('revision'), 'clearance revision', 1),
            integer(rule.get('release_at', 0), 'release at'),
            strings(rule.get('roles', []), 'clearance roles'),
            strings(rule.get('regions', []), 'clearance regions'),
            integer(rule.get('lead', default), 'lead', 0, 86400),
        )
    return timings, default


def permit_override(claim, requirement, request):
    reasons = sequence(claim,'release exceptions',25)
    for rule in reasons:
        entry = mapping(rule,'release exception')
        window = Window.parse(entry.get('window'))
        if not window.includes(request.at):
            continue
        if entry.get('region','all') not in ('all',request.region):
            continue
        revision = integer(entry.get('revision'),'exception revision',1)
        if revision != requirement.current:
            continue
        if entry.get('decision') == 'withhold':
            return True
    return False


def evaluate(row, request, rules):
    controls, baseline_lead = rules
    content = row['attributes']
    label = content.get('clearance')
    if label is None:
        return None if request.at + baseline_lead < row['ends'] else 'MISSED_RELEASE_CUTOFF'
    code = identifier(label, 'clearance key')
    requirement = controls.get(code)
    if requirement is None:
        return 'UNVERIFIED_DISCLOSURE'
    if requirement.roles and not set(requirement.roles).issubset(request.roles):
        return 'AUDIENCE_DENIED'
    if requirement.regions and request.region not in requirement.regions:
        return 'AUDIENCE_DENIED'
    if row['revision'] != requirement.current or request.at < requirement.cutoff:
        return 'UNVERIFIED_DISCLOSURE'
    if permit_override(content.get('release_exceptions',[]),requirement,request):
        return 'UNVERIFIED_DISCLOSURE'
    if request.at + requirement.lead >= row['ends']:
        return 'MISSED_RELEASE_CUTOFF'
    if restriction := content.get('release_window'):
        if not Window.parse(restriction).includes(request.at):
            return 'UNVERIFIED_DISCLOSURE'
    return None
