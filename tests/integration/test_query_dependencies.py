"""Cold queries use pinned definitions and record misses as well as hits."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from amoeba_session import capture


class QueryDependencies(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.main = self.root / 'main.al'
        self.client = self.root / 'client.al'

    def test_full_lookup_path_includes_missing_members_and_global_names(self):
        self.main.write_text('import ./client.al as api\nrun(){return api.send() + api.missing()}')
        self.client.write_text('from ./lib.al import fee\nsend(){return fee() + extra()}')
        lib = self.root / 'lib.al'
        lib.write_text('fee(){return 1}')
        snapshot = capture(self.main)
        lookups = []
        info = snapshot.analysis('run', lookups=lookups)
        self.assertEqual(info, snapshot.analysis('run'))
        self.assertEqual({d.message for d in info.diagnostics}, {'api.missing', 'extra'})
        self.assertCountEqual([(Path(q['source']), q['name'], q['scope'], bool(q['candidates']))
                               for q in json.loads(json.dumps(lookups))], [
            (self.main, 'run', 'entry', True), (self.main, 'api.send', 'alias', True),
            (self.main, 'api.missing', 'alias', True), (self.client, 'send', 'member', True),
            (self.client, 'missing', 'member', False), (self.client, 'fee', 'global', True),
            (self.client, 'extra', 'global', False), (lib, 'fee', 'import', True)])
        missing = []
        snapshot.analysis('missing', source=self.client, lookups=missing)
        self.assertEqual(missing, [dict(source=str(self.client), name='missing', scope='entry', candidates=[])])

    def test_only_the_entry_body_is_needed_even_after_a_client_change(self):
        self.main.write_text('import ./client.al as api\nrun(){return api.send(n=1)}')
        self.client.write_text('send(// ) {\nn){return retry()} retry(){return 1}')
        first = capture(self.main).direct_calls('run')
        self.client.write_text('send(// ) {\nn){§}')
        snapshot = capture(self.main)
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('workspace read')):
            now = snapshot.direct_calls('run')
            self.assertEqual(now, snapshot.direct_calls('run'))
            self.assertIn('syntax_error', [d.code for d in snapshot.analysis('run').diagnostics])
        self.assertEqual(now, json.loads(json.dumps(now)))
        self.assertNotEqual(first['version'], now['version'])
        self.assertEqual(first['calls'], now['calls'])
        self.assertFalse(now['diagnostics'])
        call, = now['calls']
        self.assertEqual((call['name'], call['status']), ('api.send', 'bound'))
        self.assertEqual(call['target']['source'], str(self.client))
        self.assertEqual([q['name'] for q in first['lookups']], ['run', 'api.send', 'send'])

    def test_only_direct_calls_not_references_or_shadowed_or_nested_targets(self):
        self.main.write_text('from ./client.al import send\nrun(send){nested(){return other()} '
                             'return [fee, send(), dup(), gone()]} fee(){§} dup(){§} dup(){§}')
        self.client.write_text('send(){§}')
        report = capture(self.main).direct_calls('run')
        self.assertEqual([(c['name'], c['status'], c['target']) for c in report['calls']], [
            ('send', 'dynamic', None), ('dup', 'ambiguous', None), ('gone', 'unresolved', None)])
        self.assertEqual([q['name'] for q in report['lookups']], ['run', 'dup', 'gone'])
        self.assertEqual(len(report['lookups'][1]['candidates']), 2)
        self.assertTrue(capture(self.main).direct_calls('absent')['diagnostics'])

    def test_conflicts_are_scoped_to_the_actual_declaration(self):
        self.main.write_text('import ./client.al as api\nrun(){nested(send){send(){return 1}} '
                             'return [send(), api.send(), api.other()]} send(){§}')
        self.client.write_text('send(){§} send(){§} effect other()')
        report = capture(self.main).direct_calls('run')
        self.assertEqual([c['status'] for c in report['calls']], ['bound', 'ambiguous', 'external'])
        self.assertEqual([d['span']['source'] for d in report['diagnostics']], [str(self.client)])
        self.assertEqual(report['implementations'], 'not_expanded')
        self.main.write_text('run(){return send(1)}')
        invalid = capture(self.main).direct_calls('run')
        self.assertEqual([d['code'] for d in invalid['diagnostics']], ['named_argument_required'])

    def test_missing_name_then_environment_then_local_declaration(self):
        self.main.write_text('run(){return send()}')
        missing = capture(self.main).direct_calls('run')
        external = capture(self.main, externals=['send'], timeout_field='timeout').direct_calls('run')
        self.main.write_text('run(){return send()} send(){return 1}')
        local = capture(self.main).direct_calls('run')
        self.assertEqual(len({r['version'] for r in (missing, external, local)}), 3)
        self.assertEqual([r['calls'][0]['status'] for r in (missing, external, local)],
                         ['unresolved', 'external', 'bound'])
        self.assertEqual(external['environment'], dict(externals=['send'], fields=['timeout']))
        self.assertFalse(missing['lookups'][-1]['candidates'])
        self.assertTrue(local['lookups'][-1]['candidates'])
