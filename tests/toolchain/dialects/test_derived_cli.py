"""Selection boundaries and source positions in the derived installation."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from amoeba_tools.document import select

FACTORY = 'amoeba-frontend:factory'
DERIVED = 'amoeba-example-c:same'
BASE = 'amoeba-frontend:parse'


class DerivedDocuments(unittest.TestCase):
    def test_only_load_an_explicit_compatible_base(self):
        from importlib.metadata import EntryPoint

        with patch.object(EntryPoint, 'load', side_effect=AssertionError):
            for selection in ((DERIVED, None), (FACTORY, BASE), (DERIVED, 'amoeba-frontend:missing')):
                with self.assertRaises(ValueError):
                    select(*selection)
        self.assertFalse(select(DERIVED, BASE).inspect('Result f(Result x){x?; return x;}', 's').diagnostics)

    def test_factory_checks_do_not_run_initializers_or_change_comments(self):
        service = select(FACTORY)
        text = ('effect 取值()\n配置=取值()\n选(数){\n  // >= &&\n  if 数>=1 && true {return 数}\n  return 0\n}\n')
        with patch('amoeba_core.simulate', side_effect=AssertionError):
            view = service.inspect(text, 's')
            self.assertFalse(view.diagnostics)
            self.assertEqual(service.format(view), text.replace('\n  ', '\n\t').replace('数>=1 &&', '数≥1 ∧'))
        self.assertNotIn('personal_python', sys.modules)

    def test_definition_does_not_jump_from_a_literal_to_the_callee(self):
        source = '取(数){return 数}\n入口(){return 取(数=321)}'
        view = select(FACTORY).inspect(source, 's')
        self.assertEqual(view.definition_at(source.rindex('取')).start, 0)
        self.assertEqual(view.definition_at(source.rindex('数')).start, 2)
        self.assertIsNone(view.definition_at(source.index('321')))

    def test_dynamic_call_binds_only_the_written_receiver(self):
        for separator in ('.', ' . ', ' // 注释\n . '):
            with self.subTest(separator=separator):
                source = f'选(对象, 数){{return 对象{separator}取(值=数, 量=321)}}'
                view = select(FACTORY).inspect(source, 's')
                self.assertFalse(view.diagnostics)
                start = source.rindex('对象')
                for offset in range(start, start + len('对象')):
                    self.assertEqual(view.definition_at(offset).start, source.index('对象'))
                for offset in range(start + len('对象'), source.rindex('数')):
                    self.assertIsNone(view.definition_at(offset), offset)
                self.assertEqual(view.definition_at(source.rindex('数')).start, source.index('数'))
                self.assertIsNone(view.definition_at(source.index('321')))

    def test_factory_cli_position_for_a_misspelled_name(self):
        text = '选(查询结果, 备用){\n  if 结果.failed {return 查询结果}\n  return 备用\n}'
        cli = Path(sys.executable).with_name('amoeba')
        run = subprocess.run([cli, 'document', 's.al', '--stdin', '--trusted-dialect', FACTORY, '--json'],
                             input=text.encode(), capture_output=True, timeout=10, check=False)
        self.assertEqual(run.returncode, 1)
        error, = json.loads(run.stdout)['diagnostics']
        self.assertEqual((error['code'], error['line'], error['column']), ('unresolved_name', 2, 6))
        self.assertEqual(text[error['start']:error['end']], '结果')
