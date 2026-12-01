from dataclasses import dataclass
from typing import Mapping

from ..model import ContractError, identifier, integer, mapping, record, sequence


@dataclass(frozen=True)
class Snapshot:
    epoch: int
    version: int
    parent: int
    digest: str
    index: Mapping
    policy: Mapping
    holds: Mapping
    rows: Mapping


@dataclass(frozen=True)
class ChangeSet:
    records: Mapping
    removed: Mapping
    rejected: tuple


def parse_changes(body):
    clean, retired, rejected = {}, {}, []
    for index, value in enumerate(sequence(body.get('records', []), 'records', 300)):
        try:
            row = record(value)
        except (ContractError, ValueError) as error:
            rejected.append({'row': index, 'reason': str(error)})
            continue
        old = clean.get(row['key'])
        if old is not None:
            if old != row:
                raise ContractError(f"{row['key']}: AMBIGUOUS_UPSERT")
            continue
        clean[row['key']] = row
    for value in sequence(body.get('remove', []), 'remove', 300):
        data = mapping(value, 'tombstone')
        key = identifier(data.get('key'), 'key')
        revision = integer(data.get('revision'), 'revision', 1)
        if key in clean or (key in retired and revision != retired[key]):
            raise ContractError(f'{key}: AMBIGUOUS_REMOVAL')
        retired[key] = revision
    if rejected and not clean and not retired and 'policy' not in body:
        raise ContractError('NO_VALID_CHANGES')
    return ChangeSet(clean, retired, tuple(rejected))
