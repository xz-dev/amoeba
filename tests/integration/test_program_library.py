import unittest
from dataclasses import replace
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from amoeba_core import simulate
from amoeba_core.quotation import quote
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ROOT / 'packages/core/amoeba_core'

DRIVER = '''import ./program.al as 程序

拼接(图, 来源, 名号) {
	原件 = 程序.读入(图=图)
	定义 = 程序.查名(图=来源, 名号=名号)
	段 = 程序.引用(节点=定义)
	两段 = 程序.组合(左=程序.引用(节点=原件), 右=段)
	return 程序.替换(原件=原件, 位置=原件, 新片段=程序.组合(左=两段, 右=段))
}

查引用(图, 来源, 名号) {
	定义 = 程序.查名(图=来源, 名号=名号)
	return 程序.使用处(图=图, 定义=定义)
}
'''


class ProgramLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('program.al', 'graph.al'):
                copyfile(LIBRARY / name, root / name)
            driver = root / 'driver.al'
            driver.write_text(DRIVER, encoding='utf-8')
            cls.driver = capture(driver, root=root).analysis()
            source = root / 'subject.al'
            text = '甲() { return 乙() }\n乙() { return 1 }\n'
            source.write_text(text, encoding='utf-8')
            snapshot = capture(source, root=root)
            original = quote(snapshot.analysis(), length=len(text))
            cls.name = original.names.index('乙')
            cls.graph = original.graph
            changed = snapshot.with_source(text.replace('1', '2').encode())
            cls.changed = quote(changed.analysis(), length=len(text)).graph

    def check_run(self, entry, graph, source, *, pending=False):
        run = simulate(self.driver, entry, (graph, source, self.name), ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        self.assertEqual(run.pending is not None, pending)
        return run.result

    def test_replace_whole_with_ordered_repeated_fragments(self):
        def fragment(vertex):
            attrs = dict(vertex.attributes)
            return {'编号': vertex.id, **{key: attrs[key] for key in ('版本', '起', '止')}}

        root = fragment(self.graph.vertices[0])
        definition, = (fragment(v) for v in self.graph.vertices
                       if dict(v.attributes)['顶层'] and dict(v.attributes)['名号'] == self.name)
        self.assertEqual(self.check_run('拼接', self.graph, self.graph), [root, definition, definition])

    def test_stale_definition_and_mixed_fragments(self):
        self.assertEqual(len(self.check_run('查引用', self.changed, self.changed)), 1)
        for entry in ('查引用', '拼接'):
            with self.subTest(entry=entry):
                self.check_run(entry, self.changed, self.graph, pending=True)

    def test_use_query_rejects_other_root_or_selection_in_same_snapshot(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'a.al'
            lib = path.with_name('b.al')
            g = 'g(){return g()}\n'
            lib.write_text(g, encoding='utf-8')
            for imported in (True, False):
                with self.subTest(imported=imported):
                    text = 'f(){return f()}\n' + ('import ./b.al as B\n' if imported else g)
                    path.write_text(text, encoding='utf-8')
                    snapshot = capture(path)
                    full = quote(snapshot.analysis(), length=len(text))
                    info = snapshot.analysis(source=lib) if imported else snapshot.analysis('g')
                    other = quote(info, length=len(g if imported else text))
                    self.assertEqual(full.version, other.version)
                    self.name = other.names.index('g')
                    self.assertEqual(self.check_run('查引用', other.graph, other.graph), [3])
                    self.check_run('查引用', full.graph, other.graph, pending=True)
                    self.assertNotEqual(dict(full.graph.vertices[0].attributes)['版本'],
                                        dict(other.graph.vertices[0].attributes)['版本'])

    def test_shorthand_binds_parameter_function_and_variable_values(self):
        text = 'f(){return f()}\ng=1\nh(x){return {x,f,g}}\n'
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'a.al'
            path.write_text(text, encoding='utf-8')
            value = quote(capture(path).analysis(), length=len(text))
        graph = value.graph
        self.assertFalse(dict(graph.vertices[0].attributes)['绑定缺口'])
        for name, expected in (('f', [3, 11]), ('g', [13])):
            self.name = value.names.index(name)
            self.assertEqual(self.check_run('查引用', graph, graph), expected)

    def test_synthetic_receiver_gap_does_not_hide_unrelated_uses(self):
        text = 'f(){return f()}\nclass H(){x=1 读(){return this.x}}\n'
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'a.al'
            path.write_text(text, encoding='utf-8')
            info = capture(path).analysis()
        value = quote(info, length=len(text))
        self.name = value.names.index('f')
        self.assertTrue(dict(value.graph.vertices[0].attributes)['绑定缺口'])
        self.assertEqual(self.check_run('查引用', value.graph, value.graph), [3])
        fn, cls = info.program.functions
        for target in (fn.span, value.graph.sources[0]):
            extra = (cls.body[0].target.span, target)
            graph = quote(replace(info, bindings=(*info.bindings, extra)), length=len(text)).graph
            self.check_run('查引用', graph, graph, pending=True)

    def test_binding_gap_only_blocks_use_query(self):
        root, *others = self.graph.vertices
        attrs = dict(root.attributes, 绑定缺口=True)
        graph = replace(self.graph, vertices=(replace(root, attributes=tuple(attrs.items())), *others))
        self.assertEqual(self.check_run('拼接', graph, graph), self.check_run('拼接', self.graph, self.graph))
        self.check_run('查引用', graph, graph, pending=True)
