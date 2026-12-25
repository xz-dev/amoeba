"""Trace a design change from Git alone, without running the project."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class Evolution(unittest.TestCase):
    @classmethod
    def git(cls, *args):
        return subprocess.check_output(['git', *args], cwd=cls.root, env=cls.env,
                                       text=True, timeout=15).strip()

    @classmethod
    def setUpClass(cls):
        work = Path(cls.enterClassContext(TemporaryDirectory(dir='/var/tmp')))
        cls.root = work / 'project'
        cls.root.mkdir()
        cls.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        cls.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        cls.git('init', '-q')
        cls.git('config', '--local', 'user.name', 'Evolution Test')
        cls.git('config', '--local', 'user.email', 'evolution@example.invalid')
        cls.git('config', '--local', 'commit.gpgSign', 'false')
        cls.git('config', '--local', 'core.hooksPath', os.devnull)
        cls.source = cls.root / 'file.py'
        cls.source.write_text('def fee(total):\n    if total >= 100:  # 老客户免收\n'
                              '        return 0\n    return 8\n', encoding='utf-8')
        (cls.root / 'design.md').write_text('# why\n' + '文档原文\n' * 10000, encoding='utf-8')
        cls.git('add', 'file.py', 'design.md')
        cls.git('commit', '-qm', '初版')
        cls.parent = cls.git('rev-parse', 'HEAD')
        cls.source.write_text('def fee(total):\n    return 8\n', encoding='utf-8')
        cls.git('commit', '-qm', '删除分支', '-m', '提交正文未说明理由', '--', 'file.py')
        cls.revision = cls.git('rev-parse', 'HEAD')

    def inspect(self, *args, status=0):
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', 'inspect',
                                 *args, '--root', self.root, '--json'], env=self.env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        report = json.loads(result.stdout)
        if status == 2:
            self.assertEqual(report['status'], 'error')
            return report
        self.assertEqual(report['status'], 'history')
        self.assertEqual(report['real_observation'], 'not_observed')
        return report

    def test_deleted_reason_without_notes_or_run(self):
        report = self.inspect('--evolution', 'file.py', '--patch')
        self.assertEqual(report['revision'], self.revision)
        self.assertEqual(report['subject'], '删除分支')
        parent, = report['parents']
        self.assertEqual(parent['revision'], self.parent)
        self.assertIn('老客户免收', parent['patch'])
        self.assertFalse(report.get('inference'))
        self.assertFalse(report.get('decision'))

    def test_reopen_lightweight_links_after_head_and_worktree_change(self):
        saved = self.root.parent / 'saved.json'
        first = self.inspect('--evolution', 'file.py', '--rev', 'HEAD', '--patch',
                             '--document', 'design.md#why', '--inference', '可能原因',
                             '--decision', '另记选择', '--out', saved)
        content = json.dumps(json.loads(saved.read_bytes()), ensure_ascii=False)
        for link in (self.revision, 'file.py', 'design.md#why', '可能原因', '另记选择'):
            self.assertIn(link, content)
        for original in ('def fee', '老客户免收', '提交正文未说明理由', '文档原文'):
            self.assertNotIn(original, content)

        self.git('update-ref', 'HEAD', self.parent)
        self.addCleanup(self.git, 'update-ref', 'HEAD', self.revision)
        self.addCleanup(self.source.write_bytes, self.source.read_bytes())
        self.source.write_text('# 工作树另改\n', encoding='utf-8')
        attributes = self.root / '.gitattributes'
        self.addCleanup(attributes.unlink, missing_ok=True)
        attributes.write_text('*.py -diff\n')
        reopened = self.inspect(saved, '--patch')
        self.inspect(saved, '--rev', 'HEAD', status=2)
        self.assertEqual(reopened['documents'][0]['blob'], self.git('rev-parse', self.revision + ':design.md'))
        for report in (first, reopened):
            self.assertEqual(report['revision'], self.revision)
            self.assertEqual(report['subject'], '删除分支')
            self.assertEqual(report['inference'], '可能原因')
            self.assertEqual(report['decision'], '另记选择')
            self.assertIn('老客户免收', report['parents'][0]['patch'])

    def test_merge_compares_each_parent(self):
        other = self.git('commit-tree', self.parent + '^{tree}', '-p', self.parent, '-m', '保留原分支')
        merge = self.git('commit-tree', self.revision + '^{tree}', '-p', self.revision, '-p', other, '-m', '汇合')
        report = self.inspect('--evolution', 'file.py', '--rev', merge, '--patch')
        same, changed = report['parents']
        self.assertEqual((same['revision'], same['change']), (self.revision, 'unchanged'))
        self.assertEqual(changed['revision'], other)
        self.assertIn('老客户免收', changed['patch'])

    def hide_object(self, oid):
        obj = self.root / '.git' / 'objects' / oid[:2] / oid[2:]
        hidden = obj.rename(self.root.parent / oid)
        self.addCleanup(hidden.rename, obj)

    def test_missing_parent_is_not_a_root_commit(self):
        self.hide_object(self.parent)
        report = self.inspect('--evolution', 'file.py', '--rev', self.revision, '--patch', status=1)
        self.assertIn(self.parent, report['gaps'])
        self.assertEqual(report['parents'][0]['change'], 'missing_parent')

    def test_document_tree_entry_does_not_prove_content_is_available(self):
        self.hide_object(self.git('rev-parse', 'HEAD:design.md'))
        saved = self.root.parent / 'incomplete.json'
        report = self.inspect('--evolution', 'file.py', '--document', 'design.md#why',
                              '--document', 'https://example.invalid/issue/3', '--out', saved, status=1)
        self.assertIn('design.md#why', report['gaps'])
        self.assertEqual(report['documents'][1]['status'], 'not_fetched')
        self.assertFalse(saved.exists())

    def test_reject_path_escape_and_revision_option(self):
        self.inspect('--evolution', '../outside.py', status=2)
        self.inspect('--evolution', 'file.py', '--rev=--all', status=2)
        self.inspect('--evolution', './', '--rev', self.revision, status=2)
        self.inspect('--evolution', 'file.py', '--record', 'record.json', status=2)
        self.inspect('--evolution', 'file.py', '--out', self.root / 'note', status=2)
        self.inspect('--evolution', 'file.py', '--document', 'https://user:key@example.invalid/', status=2)
        floating = self.root.parent / 'floating.json'
        floating.write_text('{"evolution":"file.py","revision":"HEAD"}')
        self.inspect(floating, status=2)
