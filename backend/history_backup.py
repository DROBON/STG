#!/usr/bin/env python3
"""Offline, non-overwriting snapshots of STG private history databases.

A snapshot is a SQLite backup, not authentication of the contents. Run while
STG is stopped for a coordinated backup across separate databases. Restore only
into a new filename; never overwrite or merge an existing database.
"""
import argparse
from contextlib import closing
import os
import shutil
from pathlib import Path
import sqlite3
import stat
import tempfile
import time

if __package__:
    from .detection_history import DetectionHistory, WaitDecisionHistory, ResearchOutcomeHistory, EarlyResearchHistory
    from .multi_timeframe_history import MultiTimeframeHistory
    from .pattern_history import PatternHistory
    from .zone_history import ZoneHistory
else:
    from detection_history import DetectionHistory, WaitDecisionHistory, ResearchOutcomeHistory, EarlyResearchHistory
    from multi_timeframe_history import MultiTimeframeHistory
    from pattern_history import PatternHistory
    from zone_history import ZoneHistory

KINDS = {'detections': (DetectionHistory, 1), 'wait': (WaitDecisionHistory, 1),
         'research': (ResearchOutcomeHistory, 2), 'early': (EarlyResearchHistory, 2),
         'mtf': (MultiTimeframeHistory, 1), 'patterns': (PatternHistory, 1), 'zones': (ZoneHistory, 1)}
MAX_BYTES = 64 * 1024 * 1024


def _private_directory(path):
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('directory must be private and owned by current user')


def _source(path):
    _private_directory(path.parent)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > MAX_BYTES):
        raise ValueError('source must be a bounded private regular file owned by current user')


def snapshot(kind, source, destination):
    """Backup or restore a snapshot to a new file. Never replace an existing path."""
    if kind not in KINDS:
        raise ValueError('unknown history kind')
    source, destination = Path(source).absolute(), Path(destination).absolute()
    _source(source)
    _private_directory(destination.parent)
    if os.path.lexists(destination):
        raise ValueError('destination already exists; choose a new filename')
    fd, temp_name = tempfile.mkstemp(prefix='.stg-history-', suffix='.tmp', dir=destination.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        # The SQLite backup API captures a consistent database, including WAL
        # pages, without copying an inconsistent database/WAL pair.
        with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True, timeout=2)) as src:
            src.execute('PRAGMA trusted_schema=OFF')
            pages = src.execute('PRAGMA page_count').fetchone()[0]
            page_size = src.execute('PRAGMA page_size').fetchone()[0]
            if pages * page_size > MAX_BYTES:
                raise ValueError('database exceeds size limit')
            deadline = time.monotonic() + 10
            def check_progress(status, remaining, total):
                if time.monotonic() > deadline:
                    raise TimeoutError('snapshot timed out; stop other writers and retry')
            with closing(sqlite3.connect(temp, timeout=2)) as dst:
                src.backup(dst, pages=128, progress=check_progress, sleep=0.05)
        if temp.stat().st_size > MAX_BYTES:
            raise ValueError('database exceeds size limit')
        with closing(sqlite3.connect(temp, timeout=2)) as db:
            db.execute('PRAGMA trusted_schema=OFF')
            if db.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise ValueError('SQLite integrity check failed')
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version != KINDS[kind][1] and not (kind == 'early' and version == 1):
                raise ValueError('unsupported schema version for this history kind')
        # Validation of a legacy early-history schema migrates a disposable copy,
        # never the backup being published or the original source.
        if kind == 'early' and version == 1:
            check_fd, check_name = tempfile.mkstemp(prefix='.stg-history-check-', suffix='.tmp', dir=destination.parent)
            os.close(check_fd)
            check = Path(check_name)
            try:
                shutil.copyfile(temp, check)
                EarlyResearchHistory(check)
            finally:
                check.unlink(missing_ok=True)
        else:
            KINDS[kind][0](temp)
        with temp.open('rb') as handle:
            os.fsync(handle.fileno())
        # Link atomically creates only a previously absent name. Unlike replace,
        # concurrent restores cannot overwrite one another or existing data.
        os.link(temp, destination, follow_symlinks=False)
        dir_fd = os.open(destination.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('backup', 'restore'))
    parser.add_argument('--kind', required=True, choices=KINDS)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args()
    try:
        snapshot(args.kind, args.source, args.destination)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f'{args.operation} failed: {exc}\n')
    print(f'{args.operation} complete: {args.destination}; existing files were not replaced')


if __name__ == '__main__':
    main()
