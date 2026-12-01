from dataclasses import dataclass, field
import hashlib
import json
import math
import re
from typing import Mapping


class ContractError(ValueError):
    pass


class Conflict(ContractError):
    pass


class Missing(ContractError):
    pass


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


def fingerprint(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def mapping(value, label):
    if not isinstance(value, dict):
        raise ContractError(f'{label}: OBJECT_REQUIRED')
    return value


def text(value, label, limit=256, *, blank=False):
    if not isinstance(value, str) or len(value) > limit or (not blank and not value.strip()):
        raise ContractError(f'{label}: TEXT_REQUIRED')
    return value.strip()


def identifier(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[\w.:-]{1,80}', value):
        raise ContractError(f'{label}: INVALID_IDENTIFIER')
    return value


def integer(value, label, minimum=0, maximum=2**53-1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ContractError(f'{label}: INVALID_INTEGER')
    return value


def number(value, label, minimum=0.0, maximum=1.0):
    if type(value) not in (int, float) or not minimum <= value <= maximum or not math.isfinite(value):
        raise ContractError(f'{label}: INVALID_NUMBER')
    return float(value)


def strings(value, label, size=30):
    if not isinstance(value, (list, tuple)) or len(value) > size:
        raise ContractError(f'{label}: INVALID_LIST')
    return tuple(dict.fromkeys(text(v, label) for v in value))


def sequence(value, label, maximum):
    if not isinstance(value, list) or len(value) > maximum:
        raise ContractError(f'{label}: INVALID_LIST')
    return value


@dataclass(frozen=True)
class Request:
    query: str
    at: int
    region: str = 'central'
    actor: str = 'desk'
    roles: tuple = ()
    facets: Mapping = field(default_factory=dict)
    follow_up: str = ''
    limit: int = 5
    request_id: str = ''
    cursor: str = ''

    @classmethod
    def parse(cls, body):
        row = mapping(body, 'request')
        facets = mapping(row.get('facets', {}), 'facets')
        if len(facets) > 16:
            raise ContractError('facets: TOO_MANY_KEYS')
        return cls(
            text(row.get('query', ''), 'query', 512, blank=True),
            integer(row.get('at'), 'at'),
            identifier(row.get('region', 'central'), 'region'),
            identifier(row.get('actor', 'desk'), 'actor'),
            strings(row.get('roles', []), 'roles', 16),
            {identifier(k, 'facet key'): text(v, 'facet value') for k, v in facets.items()},
            text(row.get('follow_up', ''), 'follow_up', 256, blank=True),
            integer(row.get('limit', 5), 'limit', 1, 30),
            identifier(row['request_id'], 'request_id') if 'request_id' in row else '',
            text(row.get('cursor', ''), 'cursor', 600, blank=True),
        )


@dataclass(frozen=True)
class Candidate:
    key: str
    row: Mapping
    relevance: float
    evidence: tuple = ()
    signal: float = 1.0
    source: str = 'catalog'

    @property
    def score(self):
        return self.relevance * self.signal


def record(value):
    raw = mapping(value, 'record')
    start = integer(raw.get('starts', 0), 'starts')
    end = integer(raw.get('ends', 2**53-1), 'ends')
    if start >= end:
        raise ContractError('ends: EMPTY_WINDOW')
    facets = mapping(raw.get('facets', {}), 'record facets')
    flags = mapping(raw.get('attributes', {}), 'attributes')
    if len(facets) > 24 or len(flags) > 40 or len(encoded(flags)) > 24000:
        raise ContractError('record: ATTRIBUTE_LIMIT')
    return {
        'key': identifier(raw.get('key'), 'key'),
        'revision': integer(raw.get('revision', 1), 'revision', 1),
        'title': text(raw.get('title'), 'title'),
        'body': text(raw.get('body', ''), 'body', 8000, blank=True),
        'group': identifier(raw.get('group', 'general'), 'group'),
        'region': identifier(raw.get('region', 'central'), 'region'),
        'roles': list(strings(raw.get('roles', []), 'roles', 24)),
        'tags': list(strings(raw.get('tags', []), 'tags')),
        'facets': {identifier(k, 'facet'): text(v, 'facet value') for k, v in facets.items()},
        'starts': start,
        'ends': end,
        'attributes': flags,
    }
