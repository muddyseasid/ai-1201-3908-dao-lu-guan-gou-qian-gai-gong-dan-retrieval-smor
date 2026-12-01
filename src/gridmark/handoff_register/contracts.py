from dataclasses import asdict, dataclass

from ..model import ContractError, fingerprint, identifier, integer, mapping


@dataclass(frozen=True)
class RunKey:
    request_id: str
    request_hash: str
    epoch: int
    version: int
    at: int

    @classmethod
    def build(cls, request, snapshot):
        payload = asdict(request)
        request_hash = fingerprint(payload)
        return cls(request.request_id or request_hash, request_hash, snapshot.epoch, snapshot.version, request.at)


@dataclass(frozen=True)
class Exposure:
    event: str
    run: str
    epoch: int
    at: int
    failed: bool

    @classmethod
    def parse(cls, body):
        row = mapping(body, 'outcome')
        if type(row.get('failed')) is not bool:
            raise ContractError('failed: BOOLEAN_REQUIRED')
        return cls(identifier(row.get('event'), 'event'), identifier(row.get('run'), 'run'),
                   integer(row.get('epoch'), 'epoch'), integer(row.get('at'), 'at'), row['failed'])


def rolling_funnel(journal, epoch, at):
    bounds = [300,1800,3600]
    report = []
    previous_seen = 0
    previous_failed = 0
    for duration in bounds:
        start = max(0, at-duration)
        snapshots = journal.observations(epoch,start,at)
        seen = sum(value['total'] for value in snapshots.values())
        incidents = sum(value['failed'] for value in snapshots.values())
        report.append({'window_seconds':duration,'start':start,'end':at,'observed':seen,'failed':incidents,
                       'error_rate':round(incidents/seen,6) if seen else None,'routes':len(snapshots),
                       'additional_observations': max(0,seen-previous_seen),
                       'additional_failures': max(0,incidents-previous_failed)})
        previous_seen, previous_failed = seen, incidents
    return report
