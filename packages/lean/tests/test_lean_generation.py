"""Compile definitions offline first, then check a separate Lean module against them."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_lean import generate
from amoeba_sdk import Environment, Unsupported


ROOT = Path(__file__).resolve().parents[3]
SOURCE = (ROOT / 'examples/retry/cases/orders.al').read_text(encoding='utf-8')
ENV = Environment('1', frozenset({'客户端.查询'}), frozenset({'超时'}))
PIN = (ROOT / 'tests/toolchain/lean/lean-toolchain').read_text().strip()
INSTALL = PIN.replace('/', '--').replace(':', '---')
ELAN = Path(os.environ.get('ELAN_HOME', Path.home() / '.elan')).resolve()
LEAN = ELAN / 'toolchains' / INSTALL / 'bin/lean'

PRELUDE = '''import Generated
open Amoeba
def ts : Nat → Response
  | 0 => .T
  | _ => .S
def ttts (i : Nat) : Response := if i < 3 then .T else .S
'''


def translate(text, entry='本月订单', env=ENV):
    program, errors = parse(text, 'example.al')
    if errors:
        raise AssertionError(errors)
    return generate(analyze(program, env), entry)


class LeanGenerationTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))

    def lean(self, *args):
        return subprocess.run(
            [LEAN, '-DwarningAsError=true', *args], cwd=self.work,
            env={'TMPDIR': self.work, 'LEAN_PATH': self.work},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8',
        )

    def compile(self, artifact):
        (self.work / 'Generated.lean').write_text(artifact.text, encoding='utf-8')
        result = self.lean('-o', 'Generated.olean', 'Generated.lean')
        self.assertEqual(result.returncode, 0, result.stdout)

    def check(self, proposition, *, fails=False):
        proof = PRELUDE + f'theorem observed : {proposition} := by rfl\n#print axioms observed\n'
        (self.work / 'Check.lean').write_text(proof, encoding='utf-8')
        result = self.lean('Check.lean')
        if fails:
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertIn('Tactic `rfl` failed', result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("'observed' does not depend on any axioms", result.stdout)

    def test_entry_tracks_actual_budget(self):
        original = translate(SOURCE)
        self.compile(original)
        success = 'entry ts = (.S, 2)'
        self.check(success)
        self.compile(translate(SOURCE.replace('超时最多重试=3)', '超时最多重试=0)')))
        self.check('entry ts = (.T, 1)')
        self.check(success, fails=True)
        self.check('run 3 ts = (.S, 2)')
        self.assertEqual(translate(SOURCE), original)

    def test_threshold_changes_behavior_not_expectation(self):
        success = 'entry ttts = (.S, 4)'
        self.compile(translate(SOURCE))
        self.check(success)
        self.compile(translate(SOURCE.replace('> 0', '> 1')))
        self.check(success, fails=True)
        self.check('entry ttts = (.T, 3)')

    def test_renamed_program_and_origins(self):
        text = '''fetch(item, n) {
            reply = api.get(item=item)
            while reply.late && n > 0 {
                n = n - 1
                reply = api.get(item=item)
            }
            return reply
        }
        start(key) { return fetch(n=2, item=key) }'''
        env = Environment('1', frozenset({'api.get'}), frozenset({'late'}))
        artifact = translate(text, 'start', env)
        self.compile(artifact)
        self.check('entry ttts = (.T, 3)')
        lines = artifact.text.splitlines()
        origins = {lines[i - 1]: span for i, span in artifact.origins}
        for fragment, source, pos in [
            ('responses 0', 'api.get(item=item)', text.index('api.get')),
            ('responses count', 'api.get(item=item)', text.rindex('api.get')),
            ('r + 1 > 0', 'reply.late && n > 0', text.index('reply.late')),
            ('run 2', '2', text.index('2')),
        ]:
            (span,) = [span for line, span in origins.items() if fragment in line]
            self.assertEqual(span.start, pos)
            self.assertEqual(text[span.start:span.end], source)

    def test_unsupported_sources_are_not_replaced_with_a_retry_loop(self):
        for old, new, location in [
            ('超时最多重试=3)', '超时最多重试=-1)', '-1'),
            ('超时最多重试=3)', '超时最多重试=true)', 'true'),
            ('> 0', '> false', 'false'),
            ('- 1', '- 2', '剩余次数 = 剩余次数 - 2'),
            ('return 结果', 'return 月份', '月份'),
            ('客户端.查询(月份=月份)', '客户端.查询(月份=0)', '客户端.查询(月份=0)'),
        ]:
            with self.subTest(new=new):
                text = SOURCE.replace(old, new)
                with self.assertRaises(Unsupported) as error:
                    translate(text)
                span = error.exception.span
                self.assertEqual(text[span.start:span.end], location)

    def test_changed_retry_operation_is_not_the_same_response_source(self):
        env = Environment('1', ENV.externals | {'客户端.更新'}, ENV.fields)
        text = SOURCE.replace('客户端.查询', '客户端.更新', 1)
        with self.assertRaises(Unsupported) as error:
            translate(text, env=env)
        span = error.exception.span
        self.assertEqual(text[span.start:span.end], '结果 = 客户端.查询(月份=月份)')

    def test_ambiguous_response_field_is_not_a_timeout_test(self):
        env = Environment('1', ENV.externals, frozenset({'超时', '拒绝'}))
        with self.assertRaises(Unsupported) as error:
            translate(SOURCE, env=env)
        span = error.exception.span
        self.assertEqual(SOURCE[span.start:span.end], '结果.超时 ∧ 剩余次数 > 0')
