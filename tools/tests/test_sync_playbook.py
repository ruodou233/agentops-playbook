import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('sync', Path(__file__).resolve().parents[1] / 'sync_playbook.py')
sync = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync)


class Deployment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pub = self.root / 'public'
        self.pub.mkdir()
        self.git('init', '-q')
        self.lock = self.root / 'playbook.lock.json'
        patcher = patch.multiple(sync, PUBLIC=self.pub, ROOT=self.root, LOCK=self.lock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.old = self.commit('first')
        for name in ['common', 'custom']:
            (self.root/name).write_bytes((self.pub/name).read_bytes())
        self.lock.write_text(json.dumps(dict(revision=self.old, files=['common'],
            private_overlays=['custom'], standalone=[], modules=[], rename={})))
        self.new = self.commit('second')

    def git(self, *args):
        return subprocess.check_output(['git','-c','user.name=Test','-c','user.email=test@example.invalid',
            '-c','commit.gpgsign=false', '-c','core.hooksPath=/dev/null',*args], cwd=self.pub).decode().strip()

    def commit(self, version):
        (self.pub/'common').write_text(version)
        (self.pub/'custom').write_text(version + '\n1\n2\n3\n4\nuser\n')
        self.git('add', '.')
        self.git('commit','-qm', version)
        return self.git('rev-parse','HEAD')

    def install(self, rev):
        with patch.object(sys, 'argv', ['sync','--write','--revision',rev]):
            return sync.main()

    def test_upgrade_and_rollback_preserve_private_tail(self):
        local = self.root/'custom'
        local.write_text(local.read_text().replace('user','private'))
        for rev, first in [(self.new,'second'),(self.old,'first')]:
            self.assertEqual(self.install(rev),0)
            self.assertEqual(local.read_text(),first+'\n1\n2\n3\n4\nprivate\n')
            self.assertEqual(json.loads(self.lock.read_text())['revision'],rev)
            self.assertNotIn('private',(self.pub/'custom').read_text())

    def test_drift_and_conflict_leave_files_untouched(self):
        for name in ('common','custom'):
            with self.subTest(name=name):
                path = self.root/name
                before = path.read_bytes()
                path.write_text('local')
                with self.assertRaises(SystemExit):
                    self.install(self.new)
                self.assertEqual(path.read_text(),'local')
                self.assertEqual(json.loads(self.lock.read_text())['revision'],self.old)
                path.write_bytes(before)

    def test_new_file_needs_classification(self):
        (self.pub/'unknown').write_text('new')
        with self.assertRaisesRegex(SystemExit,'分类'):
            self.install(self.commit('third'))

    def test_failed_write_rolls_back(self):
        replace = sync.replace
        def fail(path, data, mode):
            if path == self.lock:
                raise OSError('lock')
            replace(path,data,mode)
        with patch.object(sync,'replace',side_effect=fail), self.assertRaises(OSError):
            self.install(self.new)
        self.assertEqual((self.root/'common').read_text(),'first')
        self.assertTrue((self.root/'custom').read_text().startswith('first'))

    def test_module_drift_including_untracked(self):
        self.assertFalse(sync.module_error(self.pub, self.new))
        self.assertTrue(sync.module_error(self.pub, self.old))
        (self.pub/'extra').write_text('new')
        self.assertIn('未跟踪', sync.module_error(self.pub, self.new))
        (self.pub/'extra').unlink()
        (self.pub/'common').write_text('edit')
        self.assertIn('未提交', sync.module_error(self.pub, self.new))
