"""Static effect witnesses are neither execution traces nor proof of termination."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import amoeba_cli
from amoeba_core import analyze, effect_paths
from amoeba_frontend import parse
from amoeba_sdk import Environment


class Propagation(unittest.TestCase):
    def test_dynamic_target_is_unknown_not_a_same_named_global(self):
        program, errors = parse('effect H() 同名(){return H()} 入口(同名){return 同名()}', 'a')
        self.assertFalse(errors)
        info = analyze(program, Environment('v'))
        self.assertFalse(info.diagnostics)
        path, = effect_paths(info, '入口')
        self.assertEqual((path.reason, path.effect), ('dynamic_call', None))
        self.assertEqual(path.calls[0].caller, '入口')
        self.assertEqual(effect_paths(info, '同名')[0].effect.name, 'H')

    def test_cycle_and_diamond_keep_one_finite_witness_per_origin(self):
        program, errors = parse('effect 写() 入口(){a=左() return 右()} 左(){return 中()} '
                                '右(){return 中()} 中(){if false {return 入口()} return 写()}', 'a')
        self.assertFalse(errors)
        info = analyze(program, Environment('v'))
        path, = effect_paths(info, '入口')
        self.assertEqual([s.call.name for s in path.calls], ['左', '中', '写'])
        self.assertEqual(path.span, info.calls[-1].call.span)
        self.assertEqual(path.reason, 'external_call')
        self.assertEqual(effect_paths(info, '入口'), (path,))

    def test_imported_paths_keep_call_locations_and_exclude_unrelated_effects(self):
        root = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        main = root / 'main.al'
        child = root / 'child.al'
        main.write_text('import ./child.al as 模块\n入口(){return 模块.读()}\neffect 写()\n旁支(){return 写()}')
        child.write_text('effect 查()\n读(){a=查() return 取值()}\n取值(){omit}')
        args = ['amoeba', 'check', str(main), '--entry', '入口', '--scope', 'all']
        with patch('sys.argv', [*args, '--json']), redirect_stdout(StringIO()) as out:
            self.assertEqual(amoeba_cli.main(), 0, out.getvalue())
        result = json.loads(out.getvalue())
        self.assertNotIn('events', result)
        paths = {p['reason']: p for p in result['effect_paths']}
        self.assertEqual(len(result['effect_paths']), 2)
        external = paths['external_call']
        self.assertEqual(external['operation'], '查')
        self.assertEqual([(Path(s['source']), s['line']) for s in external['calls']],
                         [(main, 2), (child, 2)])
        hole = paths['explicit_hole']
        self.assertEqual([s['name'] for s in hole['calls']], ['模块.读', '取值'])
        self.assertEqual((Path(hole['source']), hole['line']), (child, 3))
        with patch('sys.argv', args), redirect_stdout(StringIO()) as out:
            self.assertEqual(amoeba_cli.main(), 0, out.getvalue())
        self.assertIn('入口 → 模块.读 → 取值', out.getvalue())
        self.assertIn('效应未知', out.getvalue())

    def test_deep_chain_without_evaluation_or_python_recursion(self):
        chain = [f'f{i}(){{return f{i+1}()}}' for i in range(1100)]
        program, errors = parse(' '.join(chain) + ' f1100(){omit}', 'chain')
        self.assertFalse(errors)
        info = analyze(program, Environment('v'))
        path, = effect_paths(info, 'f0')
        self.assertEqual((path.reason, len(path.calls)), ('explicit_hole', 1100))
