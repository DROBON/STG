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
import subprocess
import tempfile
import time

if __package__:
    from .detection_history import DetectionHistory, WaitDecisionHistory, ResearchOutcomeHistory, EarlyResearchHistory, ScreenDiagnosticHistory
    from .multi_timeframe_history import MultiTimeframeHistory
    from .pattern_history import PatternHistory
    from .zone_history import ZoneHistory
    from .research_datasets import ResearchDatasetHistory
    from .live_evidence_store import VerifiedLiveStore
else:
    from detection_history import DetectionHistory, WaitDecisionHistory, ResearchOutcomeHistory, EarlyResearchHistory, ScreenDiagnosticHistory
    from multi_timeframe_history import MultiTimeframeHistory
    from pattern_history import PatternHistory
    from zone_history import ZoneHistory
    from research_datasets import ResearchDatasetHistory
    from live_evidence_store import VerifiedLiveStore

KINDS = {'detections': (DetectionHistory, 1), 'wait': (WaitDecisionHistory, 1),
         'research': (ResearchOutcomeHistory, 2), 'early': (EarlyResearchHistory, 2),
         'mtf': (MultiTimeframeHistory, 1), 'patterns': (PatternHistory, 1), 'zones': (ZoneHistory, 1),
         'screen-diagnostics': (ScreenDiagnosticHistory, 1), 'candle-datasets': (ResearchDatasetHistory, 1),
         'live-evidence': (VerifiedLiveStore, 1)}
MAX_BYTES = 64 * 1024 * 1024


def _private_directory(path):
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError('directory must be private and owned by current user')


def _source(path, max_bytes=MAX_BYTES):
    _private_directory(path.parent)
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077 or info.st_nlink != 1 or info.st_size > max_bytes):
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


def _certificate(path):
    info = Path(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 1024 * 1024:
        raise ValueError('certificate must be a bounded regular file')


def _require_authenticated_cms(path):
    # Require DER ContentInfo with the AuthEnvelopedData OID. Reject ordinary
    # unauthenticated CMS EnvelopedData even if OpenSSL could decrypt it.
    oid = bytes.fromhex('060b2a864886f70d0109100117')
    with Path(path).open('rb') as handle:
        head = handle.read(2)
        if len(head) != 2 or head[0] != 0x30: raise ValueError('invalid authenticated CMS envelope')
        if head[1] < 128:
            length, header_length = head[1], 2
        else:
            n = head[1] & 127
            if not 1 <= n <= 4: raise ValueError('invalid authenticated CMS envelope')
            raw = handle.read(n)
            if len(raw) != n or raw[0] == 0: raise ValueError('invalid authenticated CMS envelope')
            length, header_length = int.from_bytes(raw, 'big'), 2 + n
            if length < 128: raise ValueError('noncanonical CMS envelope')
        if length != Path(path).stat().st_size - header_length or handle.read(len(oid)) != oid:
            raise ValueError('authenticated CMS envelope required')


def encrypted_snapshot(operation, kind, source, destination, certificate, private_key=None):
    """Optional CMS AES-256-GCM backup; never alter existing SQLite formats.

    The recipient certificate and corresponding private key are managed by the
    user. OpenSSL may prompt interactively for a protected key; no passphrase is
    accepted as a command-line argument. Temporary plaintext is private but a
    crash or filesystem journaling may leave recoverable copies.
    """
    if operation not in ('seal', 'unseal') or kind not in KINDS:
        raise ValueError('invalid encrypted snapshot request')
    source, destination, certificate = (Path(x).absolute() for x in (source, destination, certificate))
    _certificate(certificate)
    _source(source, MAX_BYTES + 1024 * 1024 if operation == 'unseal' else MAX_BYTES)
    _private_directory(destination.parent)
    if os.path.lexists(destination): raise ValueError('destination already exists; choose a new filename')
    if operation == 'unseal':
        if private_key is None: raise ValueError('private key required')
        private_key = Path(private_key).absolute(); _source(private_key, 1024 * 1024)
        _require_authenticated_cms(source)
    elif private_key is not None:
        raise ValueError('private key not needed for seal')
    with tempfile.TemporaryDirectory(prefix='.stg-secure-', dir=destination.parent) as name:
        root = Path(name)
        plain, sealed = root / 'plain.sqlite3', root / 'sealed.cms'
        if operation == 'seal':
            snapshot(kind, source, plain)
            command = ['openssl','cms','-encrypt','-binary','-aes-256-gcm','-outform','DER',
                       '-in',str(plain),'-out',str(sealed),str(certificate)]
        else:
            # Pre-create with restrictive mode even if the caller's umask is weak.
            fd = os.open(plain, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600); os.close(fd)
            command = ['openssl','cms','-decrypt','-binary','-inform','DER','-in',str(source),
                       '-recip',str(certificate),'-inkey',str(private_key),'-out',str(plain)]
        result = subprocess.run(command, stdout=subprocess.DEVNULL, check=False)
        if result.returncode != 0:
            raise ValueError('OpenSSL encryption/decryption failed; no destination published')
        if operation == 'unseal':
            # Never publish plaintext before authentication and schema checks.
            snapshot(kind, plain, destination)
        else:
            os.chmod(sealed, 0o600)
            _source(sealed, MAX_BYTES + 1024 * 1024)
            with sealed.open('rb') as handle: os.fsync(handle.fileno())
            os.link(sealed, destination, follow_symlinks=False)
            dir_fd = os.open(destination.parent, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
            try: os.fsync(dir_fd)
            finally: os.close(dir_fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('backup', 'restore', 'seal', 'unseal'))
    parser.add_argument('--kind', required=True, choices=KINDS)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    parser.add_argument('--certificate', type=Path, help='recipient certificate for optional CMS encrypted backup')
    parser.add_argument('--private-key', type=Path, help='private key for unseal; no password on command line')
    args = parser.parse_args()
    try:
        if args.operation in ('seal', 'unseal'):
            if args.certificate is None: raise ValueError('recipient certificate required')
            encrypted_snapshot(args.operation, args.kind, args.source, args.destination, args.certificate, args.private_key)
        else:
            if args.certificate is not None or args.private_key is not None: raise ValueError('certificate/key apply only to seal/unseal')
            snapshot(args.kind, args.source, args.destination)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f'{args.operation} failed: {exc}\n')
    print(f'{args.operation} complete: {args.destination}; existing files were not replaced')


if __name__ == '__main__':
    main()
