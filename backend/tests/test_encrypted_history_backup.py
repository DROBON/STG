"""Synthetic keys and private local SQLite; never real user credentials."""
from pathlib import Path
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.detection_history import DetectionHistory
from backend.history_backup import encrypted_snapshot


@unittest.skipUnless(shutil.which('openssl'), 'optional OpenSSL unavailable')
class EncryptedBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cert, self.key = self.root / 'cert.pem', self.root / 'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(self.key),
                        '-out',str(self.cert),'-subj','/CN=synthetic-test/','-days','1'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        self.key.chmod(0o600)
        self.source = self.root / 'history.db'
        DetectionHistory(self.source).record(time.time(), 'EUR/USD', 'NORMAL', time.time())

    def test_encrypted_roundtrip_preserves_plain_backup_compatibility(self):
        sealed, restored = self.root / 'sealed.cms', self.root / 'restored.db'
        encrypted_snapshot('seal','detections',self.source,sealed,self.cert)
        self.assertNotIn(b'SQLite format 3', sealed.read_bytes())
        self.assertEqual(sealed.stat().st_mode & 0o777, 0o600)
        encrypted_snapshot('unseal','detections',sealed,restored,self.cert,self.key)
        self.assertEqual(len(DetectionHistory(restored).recent()),1)
        self.assertEqual(restored.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError): encrypted_snapshot('unseal','detections',sealed,restored,self.cert,self.key)
        self.assertEqual(len(DetectionHistory(self.source).recent()),1)
        self.assertEqual(list(self.root.glob('.stg-secure-*')), [])

    def test_tamper_wrong_kind_and_unprotected_key_do_not_publish(self):
        sealed = self.root / 'sealed.cms'
        encrypted_snapshot('seal','detections',self.source,sealed,self.cert)
        wrong_kind = self.root / 'wrong-kind.db'
        with self.assertRaises(ValueError): encrypted_snapshot('unseal','patterns',sealed,wrong_kind,self.cert,self.key)
        self.assertFalse(wrong_kind.exists())
        corrupted = self.root / 'corrupt.cms'; data = bytearray(sealed.read_bytes()); data[-1] ^= 1
        corrupted.write_bytes(data); corrupted.chmod(0o600)
        with self.assertRaises(ValueError): encrypted_snapshot('unseal','detections',corrupted,self.root / 'bad.db',self.cert,self.key)
        self.assertFalse((self.root / 'bad.db').exists())
        self.key.chmod(0o644)
        with self.assertRaises(ValueError): encrypted_snapshot('unseal','detections',sealed,self.root / 'bad.db',self.cert,self.key)
        self.assertEqual(list(self.root.glob('.stg-secure-*')), [])

    def test_account_partition_survives_encryption(self):
        from backend.detection_history import ResearchOutcomeHistory
        from backend.tests.test_dual_market_research import dataset, run
        source, sealed, restored = (self.root / n for n in ('research.db','research.cms','research-restored.db'))
        history = ResearchOutcomeHistory(source)
        report = run(dataset(50, kind='NORMAL'), 'NORMAL')
        for account in ('DEMO', 'REAL'):
            history.record_research({**report, 'account_context': account}, time.time())
        encrypted_snapshot('seal','research',source,sealed,self.cert)
        encrypted_snapshot('unseal','research',sealed,restored,self.cert,self.key)
        h = ResearchOutcomeHistory(restored)
        for account in ('DEMO', 'REAL'):
            self.assertEqual(len(h.recent(account_context=account)), 2)
            self.assertTrue(all(r['account_context'] == account for r in h.recent(account_context=account)))
        self.assertEqual(h.recent(account_context='UNKNOWN'), [])

    def test_legacy_early_version_survives_sealing_and_restore(self):
        from backend.detection_history import EarlyResearchHistory
        from backend.tests.test_early_history import report
        source, sealed, restored = (self.root / n for n in ('early.db','early.cms','early-restored.db'))
        EarlyResearchHistory(source).record_research(report(), time.time())
        with sqlite3.connect(source) as db:
            db.execute('DROP TABLE early_events'); db.execute('PRAGMA user_version=1')
        encrypted_snapshot('seal','early',source,sealed,self.cert)
        encrypted_snapshot('unseal','early',sealed,restored,self.cert,self.key)
        for path in (source, restored):
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 1)
        self.assertEqual(EarlyResearchHistory(restored).recent('DEMO')[0]['lifecycle']['status'], 'UNRESOLVED')

    def test_wrong_key_never_publishes_plaintext(self):
        sealed, wrong_key = self.root / 'sealed.cms', self.root / 'wrong-key.pem'
        encrypted_snapshot('seal','detections',self.source,sealed,self.cert)
        subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048',
                        '-out',str(wrong_key)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        wrong_key.chmod(0o600)
        with self.assertRaises(ValueError):
            encrypted_snapshot('unseal','detections',sealed,self.root / 'bad.db',self.cert,wrong_key)
        self.assertFalse((self.root / 'bad.db').exists())
        self.assertEqual(list(self.root.glob('.stg-secure-*')), [])

    def test_interrupted_publication_preserves_source_and_cleans_temporaries(self):
        sealed, restored = self.root / 'sealed.cms', self.root / 'restored.db'
        real_link = os.link
        def fail_destination(target):
            def link(src, dst, **kwargs):
                if Path(dst) == target:
                    raise OSError('simulated interrupted publication')
                return real_link(src, dst, **kwargs)
            return link
        with patch('backend.history_backup.os.link', side_effect=fail_destination(sealed)):
            with self.assertRaises(OSError): encrypted_snapshot('seal','detections',self.source,sealed,self.cert)
        self.assertFalse(sealed.exists())
        self.assertEqual(len(DetectionHistory(self.source).recent()), 1)
        self.assertEqual(list(self.root.glob('.stg-secure-*')), [])
        encrypted_snapshot('seal','detections',self.source,sealed,self.cert)
        before = sealed.read_bytes()
        with patch('backend.history_backup.os.link', side_effect=fail_destination(restored)):
            with self.assertRaises(OSError): encrypted_snapshot('unseal','detections',sealed,restored,self.cert,self.key)
        self.assertFalse(restored.exists())
        self.assertEqual(sealed.read_bytes(), before)
        self.assertEqual(list(self.root.glob('.stg-secure-*')), [])
        encrypted_snapshot('unseal','detections',sealed,restored,self.cert,self.key)
        self.assertEqual(len(DetectionHistory(restored).recent()), 1)

    def test_rejects_unauthenticated_cms(self):
        raw = self.root / 'unauthenticated.cms'
        subprocess.run(['openssl','cms','-encrypt','-binary','-aes-256-cbc','-in',str(self.source),
                        '-out',str(raw),'-outform','DER',str(self.cert)], check=True)
        raw.chmod(0o600)
        with self.assertRaisesRegex(ValueError,'authenticated CMS'): encrypted_snapshot('unseal','detections',raw,self.root/'bad.db',self.cert,self.key)
        self.assertFalse((self.root/'bad.db').exists())


if __name__ == '__main__': unittest.main()
