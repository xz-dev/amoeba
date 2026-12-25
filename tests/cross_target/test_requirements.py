"""A model of orders does not verify its wire layout."""

from dataclasses import replace
from pathlib import Path
import unittest

import amoeba_lean
import amoeba_mermaid
import amoeba_python
from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_sdk import Artifact, Environment, Requirement, Span, Unsupported


SOURCE = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'
ENV = Environment('demo', externals=frozenset({'客户端.查询'}), fields=frozenset({'超时'}))
GENERATORS = (amoeba_python.generate, amoeba_lean.generate, amoeba_mermaid.generate)
QUERIES = (*GENERATORS, amoeba_mermaid.graph)
LAYOUT = (
    Requirement(Span('wire', 0, 4), 'alignment', '8', 'protocol'),
    Requirement(Span('design', 0, 8), 'field_order', '月份,超时'),
    Requirement(Span('wire', 5, 11), 'byte_order', 'little', 'protocol'),
    Requirement(Span('wire', 12, 14), 'width', '32', 'protocol'),
    Requirement(Span('wire', 15, 21), 'abi', 'x86_64-sysv', 'protocol'),
)


class OrdersRequirements(unittest.TestCase):
    def setUp(self):
        self.program, errors = parse(SOURCE.read_text(encoding='utf-8'), SOURCE.name)
        self.assertFalse(errors)

    def test_orders_without_requirements(self):
        analysis = analyze(self.program, ENV)
        for generate in GENERATORS:
            with self.subTest(target=generate.__module__):
                artifact = generate(analysis, '本月订单')
                self.assertIsInstance(artifact, Artifact)
                self.assertTrue(artifact.text)
                self.assertEqual(artifact.unchecked, ())
        graph = amoeba_mermaid.graph(analysis, '本月订单')
        self.assertTrue(graph.nodes)
        self.assertEqual(graph.unchecked, ())

    def test_private_names_are_not_published_as_ordinary_target_names(self):
        for source in ('private 内部(){return 1} 入口(){return 内部()}',
                       'class 表(){private 数=3 读(){return this.数}} 入口(){return 表()}'):
            program, errors = parse(source, '权限.al')
            self.assertFalse(errors)
            info = analyze(program, ENV)
            self.assertFalse(info.diagnostics)
            for query in QUERIES:
                with self.subTest(target=query, source=source):
                    with self.assertRaisesRegex(Unsupported, 'private'):
                        query(info, '入口')

    def test_generators_cannot_silently_drop_an_initializer(self):
        program, errors = parse('次数 = 0\n入口(){return 1}', '状态.al')
        self.assertFalse(errors)
        info = analyze(program, ENV)
        for query in QUERIES:
            with self.subTest(target=query):
                with self.assertRaises(Unsupported) as caught:
                    query(info, '入口')
                self.assertEqual(caught.exception.span, program.variables[0].span)

    def test_each_layout_requirement_blocks_strict_queries_at_its_source(self):
        self.assertEqual(LAYOUT[1].origin, 'author')
        self.assertEqual(LAYOUT[0].origin, 'protocol')
        for requirement in LAYOUT:
            analysis = analyze(replace(self.program, requirements=(requirement,)), ENV)
            for query in QUERIES:
                with self.subTest(query=query, requirement=requirement):
                    with self.assertRaises(Unsupported) as error:
                        query(analysis, '本月订单')
                    self.assertEqual(error.exception.span, requirement.span)

    def test_model_only_discloses_all_requirements_without_relaxing_next_query(self):
        analysis = analyze(replace(self.program, requirements=LAYOUT), ENV)
        for query in QUERIES:
            with self.subTest(query=query):
                model = query(analysis, '本月订单', model_only=True)
                if query in GENERATORS:
                    self.assertIsInstance(model, Artifact)
                self.assertEqual(model.unchecked, LAYOUT)
                with self.assertRaises(Unsupported) as error:
                    query(analysis, '本月订单')
                self.assertEqual(error.exception.span, LAYOUT[0].span)
