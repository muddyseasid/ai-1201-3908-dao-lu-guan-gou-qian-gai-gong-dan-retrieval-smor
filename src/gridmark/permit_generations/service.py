import json

from ..model import Conflict, ContractError, Missing, encoded, fingerprint, identifier, integer, mapping, text
from .contracts import Snapshot, parse_changes
from .generations import Database, active, activate


class Catalog:
    def __init__(self, path, compile_generation):
        self.database = Database(path)
        self.compile_generation = compile_generation

    @staticmethod
    def _read_release(conn, version):
        if version == 0:
            return {'rows': {}, 'policy': {}, 'index': {}, 'revisions': {}}, 0, ''
        data = conn.execute('SELECT * FROM releases WHERE version=?', (version,)).fetchone()
        if data is None:
            raise Missing('UNKNOWN_GENERATION')
        return json.loads(data['generation']), data['parent'], data['digest']

    @staticmethod
    def _assert_epoch(actual, payload):
        if actual != integer(payload.get('expected_epoch'), 'expected_epoch'):
            raise Conflict('STALE_EPOCH')

    def read(self):
        with self.database.connect() as conn:
            conn.execute('BEGIN')
            epoch, version = active(conn)
            state, parent, digest = self._read_release(conn, version)
            holds = {row['item_key']: json.loads(row['value']) for row in conn.execute('SELECT * FROM live_holds')}
        return Snapshot(epoch, version, parent, digest, state['index'], state['policy'], holds, state['rows'])

    def promote(self, payload):
        body = mapping(payload, 'release')
        changes = parse_changes(body)
        operator = identifier(body.get('operator', 'desk'), 'operator')
        expected = integer(body.get('expected_epoch'), 'expected_epoch')
        with self.database.connect() as conn:
            previous = self.read()
            old, _, _ = self._read_release(conn, previous.version)
        self._assert_epoch(previous.epoch, body)
        rows = old['rows'].copy()
        revisions = old['revisions'].copy()
        for key, record in changes.records.items():
            revision = record['revision']
            if revision <= revisions.get(key, 0) and rows.get(key) != record:
                raise Conflict(f'{key}: STALE_RECORD')
            rows[key] = record
            revisions[key] = revision
        for key, revision in changes.removed.items():
            if revision <= revisions.get(key, 0):
                raise Conflict(f'{key}: STALE_TOMBSTONE')
            revisions[key] = revision
            rows.pop(key, None)
        policy = mapping(body.get('policy', old['policy']), 'policy')
        if len(rows) > 3000:
            raise ContractError('CATALOG_CAPACITY')
        index = self.compile_generation(rows, policy, old['index'], set(changes.records) | set(changes.removed))
        state = {'rows': rows, 'policy': policy, 'index': index, 'revisions': revisions}
        digest = fingerprint(state)
        with self.database.connect(write=True) as conn:
            epoch, version = active(conn)
            if epoch != expected:
                raise Conflict('STALE_EPOCH')
            if digest == previous.digest:
                return {'epoch': epoch, 'version': version, 'digest': digest, 'rejected': changes.rejected, 'unchanged': True}
            next_version = conn.execute('SELECT coalesce(max(version), 0)+1 FROM releases').fetchone()[0]
            conn.execute('INSERT INTO releases VALUES (?, ?, ?, ?, ?)', (next_version, version, digest, encoded(state), operator))
            activate(conn, epoch + 1, next_version, 'publish', operator)
        return {'epoch': epoch + 1, 'version': next_version, 'digest': digest, 'rejected': changes.rejected, 'accepted': len(changes.records), 'removed': len(changes.removed)}

    def restore(self, payload):
        body = mapping(payload, 'rollback')
        target = integer(body.get('version'), 'version', 1)
        operator = identifier(body.get('operator', 'desk'), 'operator')
        with self.database.connect(write=True) as conn:
            epoch, version = active(conn)
            self._assert_epoch(epoch, body)
            self._read_release(conn, target)
            if version != target:
                epoch += 1
                activate(conn, epoch, target, 'rollback', operator)
        return {'epoch': epoch, 'version': target, 'previous': version}

    def hold(self, payload):
        body = mapping(payload, 'hold')
        key = identifier(body.get('key'), 'key')
        revision = integer(body.get('revision'), 'revision', 1)
        mode = body.get('blocked')
        if type(mode) is not bool:
            raise ContractError('blocked: BOOLEAN_REQUIRED')
        reason = text(body.get('reason'), 'reason', 120)
        operator = identifier(body.get('operator', 'desk'), 'operator')
        value = {'blocked': mode, 'revision': revision, 'reason': reason}
        with self.database.connect(write=True) as conn:
            epoch, version = active(conn)
            self._assert_epoch(epoch, body)
            old = conn.execute('SELECT revision FROM live_holds WHERE item_key=?', (key,)).fetchone()
            if old and revision <= old['revision']:
                raise Conflict('STALE_HOLD')
            conn.execute('INSERT OR REPLACE INTO live_holds VALUES (?, ?, ?)', (key, revision, encoded(value)))
            activate(conn, epoch + 1, version, 'hold', operator)
        return {'epoch': epoch + 1, 'version': version, 'key': key, **value}

    def history(self, after=0):
        with self.database.connect() as conn:
            changes = conn.execute('SELECT * FROM activation WHERE epoch>? ORDER BY epoch LIMIT 100', (after,))
            return [dict(row) for row in changes]

    def release_info(self, version):
        with self.database.connect() as conn:
            state, parent, digest = self._read_release(conn, version)
            return {'version': version, 'parent': parent, 'digest': digest,
                    'records': len(state['rows']), 'tombstones': len(state['revisions'])-len(state['rows'])}
