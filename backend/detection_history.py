"""Opt-in, bounded, private SQLite history of parsed *unverified* detections.

Never stores screen text, credentials, prices, signals, trades or account data.
"""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import stat
import threading
import time

MAX_RECORDS = 1000
MAX_AGE = 30 * 24 * 3600


class DetectionHistory:
    def __init__(self, path):
        self.path = Path(path)
        directory = self.path.parent
        info = directory.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('history directory must be owned by this user and private')
        flags = os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0)
        fd = os.open(self.path, flags, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('history file must be a private regular file owned by this user')
        finally:
            os.close(fd)
        self.lock = threading.Lock()
        with closing(self._connect()) as db, db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 1:
                raise ValueError('unsupported database version')
            if version == 0:
                existing = db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                if existing:
                    raise ValueError('unrecognized existing database; refusing migration')
                db.execute('CREATE TABLE observations (id INTEGER PRIMARY KEY, observed_at REAL NOT NULL, asset TEXT NOT NULL, market_type TEXT NOT NULL)')
                db.execute('PRAGMA user_version = 1')
            objects = db.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            columns = db.execute('PRAGMA table_info(observations)').fetchall()
            expected = [('id', 'INTEGER', 0, 1), ('observed_at', 'REAL', 1, 0),
                        ('asset', 'TEXT', 1, 0), ('market_type', 'TEXT', 1, 0)]
            if objects != [('table', 'observations')] or [(r[1], r[2], r[3], r[5]) for r in columns] != expected:
                raise ValueError('unexpected database schema')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=2)

    def record(self, timestamp, asset, market_type, now):
        with self.lock, closing(self._connect()) as db, db:
            db.execute('INSERT INTO observations(observed_at, asset, market_type) VALUES (?, ?, ?)',
                       (timestamp, asset, market_type))
            db.execute('DELETE FROM observations WHERE observed_at < ?', (now - MAX_AGE,))
            db.execute('DELETE FROM observations WHERE id NOT IN (SELECT id FROM observations ORDER BY id DESC LIMIT ?)', (MAX_RECORDS,))

    def recent(self, limit=30):
        if not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError('invalid history limit')
        with self.lock, closing(self._connect()) as db:
            rows = db.execute('SELECT observed_at, asset, market_type FROM observations WHERE observed_at >= ? ORDER BY id DESC LIMIT ?', (time.time() - MAX_AGE, limit)).fetchall()
        return [{'observed_at': stamp, 'asset': asset, 'market_type': kind, 'status': 'UNVERIFIED'}
                for stamp, asset, kind in rows]
