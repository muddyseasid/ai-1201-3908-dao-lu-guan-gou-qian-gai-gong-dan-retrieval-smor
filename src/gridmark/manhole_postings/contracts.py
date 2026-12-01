from dataclasses import dataclass
import unicodedata

from ..model import ContractError, integer, mapping, text


@dataclass(frozen=True)
class SearchPolicy:
    aliases: dict
    alias_weights: dict
    term_cap: int

    @classmethod
    def load(cls, policy):
        aliases = mapping(policy.get('aliases', {}), 'aliases')
        if len(aliases) > 100:
            raise ContractError('ALIAS_LIMIT')
        clean = {}
        for source, target in aliases.items():
            left = normalized(text(source, 'alias source', 72))
            right = normalized(text(target, 'alias target', 72))
            if not left or not right or left == right:
                raise ContractError('INVALID_ALIAS')
            if left in clean and clean[left] != right:
                raise ContractError('AMBIGUOUS_ALIAS')
            clean[left] = right
        terminal = {}
        for source in clean:
            visited = {source}
            target = clean[source]
            while target in clean:
                if target in visited:
                    raise ContractError('ALIAS_CYCLE')
                visited.add(target)
                target = clean[target]
            terminal[source] = target
        counts = {key: len(value) for key, value in terminal.items()}
        return cls(terminal, counts, integer(policy.get('term_cap', 24), 'term_cap', 3, 80))


def normalized(value):
    return unicodedata.normalize('NFKC', value).casefold().strip()


def restrict_keywords(value, limit):
    if len(value) <= limit:
        return tuple(value)
    return tuple(value[:limit])


def term_evidence(pool):
    counters = {}
    for item in pool:
        counters[item.source] = counters.get(item.source, 0) + 1
    return counters
