from .contracts import SearchPolicy
from .postings import build, query


def compile_index(rows, rules, previous, changed):
    policy = SearchPolicy.load(rules)
    return build(rows, policy, previous, changed)


def retrieve(snapshot, request):
    if not snapshot.rows:
        return []
    return query(snapshot.index, snapshot.rows, request)


def inspect_query(snapshot, request):
    from .contracts import term_evidence
    results = retrieve(snapshot, request)
    return results, {'methods': term_evidence(results), 'catalog_generation': snapshot.version, **candidate_groups(results)}


def candidate_groups(results):
    counters = {}
    for entry in results:
        category = entry.row['group']
        if category not in counters:
            counters[category] = 0
        counters[category] += 1
    return {'match_groups':len(counters),'largest_match_group':max(counters.values(),default=0),
            'multiple_match_groups':sum(count>1 for count in counters.values())}
