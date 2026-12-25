"""Compile the generated model, independent proofs and proposition audit offline."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_lean import generate
from amoeba_sdk import Environment


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = ROOT / 'examples/retry/cases/orders.al'
ENV = Environment('1', frozenset({'客户端.查询'}), frozenset({'超时'}))
PIN = (ROOT / 'tests/toolchain/lean/lean-toolchain').read_text().strip()
INSTALL = PIN.replace('/', '--').replace(':', '---')
ELAN = Path(os.environ.get('ELAN_HOME', Path.home() / '.elan')).resolve()
LEAN = ELAN / 'toolchains' / INSTALL / 'bin/lean'
PROOFS = (HERE / 'Retry.lean').read_text(encoding='utf-8')

# Each declaration compiles. Even wrongEntry reduces to the right answer.
BAD_PROOFS = '''import Generated
open Amoeba
theorem bogus : False := sorryAx False false
axiom unsafeAssumption : False
def wrongEntry := entry

theorem zeroBudget (f : Nat → Response) : run 0 f = (f 0, 1) := bogus.elim
theorem countBounds (r : Nat) (f : Nat → Response) :
    1 ≤ (run r f).2 ∧ (run r f).2 ≤ r + 1 := unsafeAssumption.elim
theorem refusalR2 : wrongEntry (fun i => if i = 0 then .D else .S) = (.D, 1) := by rfl
theorem successR3 : entry (fun i => if i < 3 then .T else .S) = (.S, 4) := sorryAx _ false
'''


class RetryProofTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.source = SOURCE.read_text(encoding='utf-8')

    def lean(self, *args, fails=False, allow_warnings=False):
        flags = [] if allow_warnings else ['-DwarningAsError=true']
        result = subprocess.run(
            [LEAN, *flags, *args], cwd=self.work,
            env={'TMPDIR': self.work, 'LEAN_PATH': self.work},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8',
        )
        self.assertEqual(result.returncode, 1 if fails else 0, result.stdout)
        return result.stdout

    def compile_model(self, source):
        program, errors = parse(source, str(SOURCE))
        self.assertFalse(errors, errors)
        artifact = generate(analyze(program, ENV), '本月订单')
        (self.work / 'Generated.lean').write_text(artifact.text, encoding='utf-8')
        self.lean('-o', 'Generated.olean', 'Generated.lean')

    def audit(self, proofs, *, fails=False, allow_warnings=False):
        self.compile_model(self.source)
        self.lean('-R', HERE, '-o', 'Expected.olean', HERE / 'Expected.lean')
        (self.work / 'Retry.lean').write_text(proofs, encoding='utf-8')
        self.lean('-o', 'Retry.olean', 'Retry.lean', allow_warnings=allow_warnings)
        return self.lean('-R', HERE, HERE / 'Audit.lean', fails=fails)

    def test_generated_retry_proofs_and_audit(self):
        self.audit(PROOFS)

    def test_audit_rejects_entry_notation(self):
        shadow = 'def otherEntry := Amoeba.run 4\nnotation "entry" => otherEntry\n'
        proofs = PROOFS.replace('theorem refusalR2', shadow + 'theorem refusalR2')
        output = self.audit(proofs, fails=True)
        self.assertIn('refusalR2: expected (entry ', output)
        self.assertIn('successR3: expected (entry ', output)
        self.assertEqual(output.count('got (otherEntry '), 2, output)

    def test_audit_rejects_compiled_proof_substitutes(self):
        output = self.audit(BAD_PROOFS, fails=True, allow_warnings=True)
        self.assertIn('zeroBudget: unaccepted axioms [sorryAx]', output)
        self.assertIn('countBounds: unaccepted axioms [unsafeAssumption]', output)
        self.assertIn('refusalR2: expected (entry ', output)
        self.assertIn('got (wrongEntry ', output)
        self.assertIn('successR3: unaccepted axioms [sorryAx]', output)

    def test_threshold_mutant_preserves_bounds_but_fails_r3(self):
        self.compile_model(self.source.replace('> 0', '> 1'))
        probe = '''
#print axioms countBounds
example : entry (fun i => if i < 3 then .T else .S) = (.T, 3) := by rfl
'''
        (self.work / 'Retry.lean').write_text(PROOFS + probe, encoding='utf-8')
        output = self.lean('Retry.lean', fails=True)
        self.assertIn("'countBounds' does not depend on any axioms", output)
        self.assertEqual(output.count('error:'), 1, output)
        self.assertIn('Tactic `rfl` failed', output)
        self.assertIn('(Response.S, 4)', output)
