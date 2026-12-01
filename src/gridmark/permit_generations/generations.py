from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA = '''
CREATE TABLE IF NOT EXISTS head (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    epoch INTEGER NOT NULL,
    version INTEGER NOT NULL
);
INSERT OR IGNORE INTO head VALUES (1, 0, 0);
CREATE TABLE IF NOT EXISTS releases (
    version INTEGER PRIMARY KEY,
    parent INTEGER NOT NULL,
    digest TEXT NOT NULL,
    generation TEXT NOT NULL,
    operator TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activation (
    epoch INTEGER PRIMARY KEY,
    version INTEGER NOT NULL,
    operation TEXT NOT NULL,
    operator TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS live_holds (
    item_key TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    value TEXT NOT NULL
);
'''


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self, *, write=False):
        conn = sqlite3.connect(self.path, timeout=6, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            if write:
                conn.execute('BEGIN IMMEDIATE')
            yield conn
            if conn.in_transaction:
                conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()


def active(conn):
    row = conn.execute('SELECT epoch, version FROM head WHERE singleton=1').fetchone()
    return row['epoch'], row['version']


def activate(conn, epoch, version, operation, operator):
    conn.execute('UPDATE head SET epoch=?, version=? WHERE singleton=1', (epoch, version))
    conn.execute('INSERT INTO activation VALUES (?, ?, ?, ?)', (epoch, version, operation, operator))
