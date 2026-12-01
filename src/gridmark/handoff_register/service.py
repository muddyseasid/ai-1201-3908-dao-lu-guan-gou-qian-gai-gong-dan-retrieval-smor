from collections import Counter
import json

from ..model import Conflict, ContractError, Missing, encoded
from .contracts import Exposure, RunKey
from .events import Journal, decision


class Receipts:
    def __init__(self, path):
        self.journal = Journal(path)

    @staticmethod
    def _match(row, key):
        if row and row['signature'] != key.request_hash:
            raise Conflict('REUSED_REQUEST_ID')
        return json.loads(row['response']) if row else None

    def replay(self, key):
        with self.journal.open() as conn:
            return self._match(decision(conn, key.epoch, key.request_id), key)

    def save(self, key, route, response):
        envelope = {'run': key.request_id, 'epoch': key.epoch, 'version': key.version, **response}
        with self.journal.open(writer=True) as conn:
            existing = self._match(decision(conn, key.epoch, key.request_id), key)
            if existing is not None:
                return existing
            conn.execute('INSERT INTO decisions VALUES (?, ?, ?, ?, ?, ?)',
                         (key.epoch, key.request_id, key.request_hash, key.at, route, encoded(envelope)))
        return envelope

    def record_outcome(self, body):
        exp = Exposure.parse(body)
        with self.journal.open(writer=True) as conn:
            origin = decision(conn, exp.epoch, exp.run)
            if origin is None:
                raise Missing('EXPOSURE_NOT_FOUND')
            if origin['at'] > exp.at:
                raise ContractError('OUTCOME_PRECEDES_REQUEST')
            known = conn.execute('SELECT * FROM outcomes WHERE event=? OR (epoch=? AND run=?)', (exp.event, exp.epoch, exp.run)).fetchall()
            expected = (exp.event, exp.epoch, exp.run, exp.at, int(exp.failed), origin['route'])
            if known and (len(known) != 1 or tuple(known[0]) != expected):
                raise Conflict('OUTCOME_ALREADY_RECORDED')
            if not known:
                conn.execute('INSERT INTO outcomes VALUES (?, ?, ?, ?, ?, ?)', expected)
        return {'event': exp.event, 'route': origin['route'], 'duplicate': bool(known)}

    def observations(self, epoch, first, last):
        with self.journal.open() as conn:
            stats = conn.execute('''SELECT route, count(*) AS total, sum(failed) AS failed
                                    FROM outcomes WHERE epoch=? AND at>=? AND at<? GROUP BY route''',
                                 (epoch, first, last))
            return {row['route']: {'total': row['total'], 'failed': row['failed']} for row in stats}

    def summary(self, epoch):
        with self.journal.open() as conn:
            rows = conn.execute('SELECT route, response FROM decisions WHERE epoch=?', (epoch,)).fetchall()
        reasons = Counter()
        routes = Counter()
        for row in rows:
            data = json.loads(row['response'])
            routes[row['route']] += 1
            reasons.update(data.get('filtered', {}))
        return {'requests': len(rows), 'routes': dict(routes), 'filtered': dict(reasons)}

    def recall_decision(self, epoch, run):
        with self.journal.open() as conn:
            row = decision(conn, epoch, run)
            if row is None:
                raise Missing('RUN_NOT_FOUND')
            return {'run': run, 'epoch': epoch, 'at': row['at'], 'route': row['route'],
                    'response': json.loads(row['response'])}

    def timeline(self, epoch, after, limit):
        with self.journal.open() as conn:
            rows = conn.execute('''SELECT run, at, route FROM decisions WHERE epoch=? AND at>=?
                                   ORDER BY at, run LIMIT ?''', (epoch, after, limit)).fetchall()
        return [dict(row) for row in rows]
