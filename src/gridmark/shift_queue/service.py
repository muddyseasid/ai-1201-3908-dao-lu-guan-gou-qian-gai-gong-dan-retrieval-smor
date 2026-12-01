from ..model import ContractError
from .contracts import DisplayPolicy, demand_limit, surviving
from .quota import configure, decide


def validate(policy):
    return configure(DisplayPolicy.load(policy))


def choose(snapshot, request, cohort, candidates):
    plan = DisplayPolicy.load(snapshot.policy)
    policy = configure(plan)
    eligible = surviving(candidates, plan)
    limit = demand_limit(request, plan)
    if request.cursor and not getattr(policy, 'pageable', False):
        raise ContractError('PAGING_UNSUPPORTED')
    out = decide(snapshot, request, cohort, eligible, limit, policy)
    out['below_floor'] = len(candidates)-len(eligible)
    out.setdefault('status', 'ready' if out['items'] else 'no_match')
    return out


def choose_with_metrics(snapshot, request, cohort, candidates):
    from .contracts import selection_metrics
    decision = choose(snapshot, request, cohort, candidates)
    groups = selection_metrics(surviving(candidates, DisplayPolicy.load(snapshot.policy)), decision['items'])
    return decision | {'selection_metrics': groups}
