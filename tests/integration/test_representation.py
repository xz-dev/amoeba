"""A model result is not a certificate of pointer ownership or target layout."""

from dataclasses import replace
import unittest

from amoeba_core import analyze, check_positive, inquire, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment, Requirement, Span, Unsupported


def bind(body, *requirements):
    program, errors = parse('入口(){原={值=3} ' + body + ' 新.值=8 return 原.值}', 'buffer.al')
    assert not errors, errors
    return analyze(replace(program, requirements=requirements), Environment('A'))


class Representation(unittest.TestCase):
    def test_requested_binding_must_match_the_written_operation(self):
        for code, mode, wrong, result in [('新=原', 'shared', 'deep_copy', 8),
                                          ('clone 新=原', 'deep_copy', 'shared', 3)]:
            with self.subTest(mode=mode):
                fn = bind(code).definition('入口')
                binding = Requirement(fn.body[1].span, 'binding', mode)
                algorithm = Requirement(fn.span, 'algorithm', 'as_written')
                info = bind(code, binding, algorithm)
                run = simulate(info, '入口', [], [])
                self.assertEqual((run.result, run.unchecked), (result, ()))
                with self.assertRaises(Unsupported) as exc:
                    simulate(bind(code, replace(binding, value=wrong)), '入口', [], [])
                self.assertEqual(exc.exception.span, binding.span)

    def test_reject_or_disclose_each_unsupported_choice(self):
        fn = bind('新=原').definition('入口')
        ok = Requirement(fn.body[1].span, 'binding', 'shared')
        unknown = (Requirement(fn.span, 'algorithm', 'lock_free'),
                   Requirement(fn.span, 'pointer', '64-bit'),
                   Requirement(fn.span, 'ownership', 'exclusive'),
                   Requirement(Span('wire', 0, 3), 'alignment', '8', 'protocol'))
        info = bind('新=原', ok, *unknown)
        with self.assertRaises(Unsupported):
            simulate(info, '入口', [], [])
        run = simulate(info, '入口', [], [], model_only=True)
        self.assertEqual((run.result, run.unchecked), (8, unknown))
        old = inquire(bind('新=原', ok), '入口', args=())
        self.assertEqual(old.against(info).status, 'stale')
        self.assertEqual(inquire(info, '入口', args=()).gap, 'unsupported_requirement')

    def test_ambiguous_source_cannot_confirm_a_binding(self):
        info = bind('新=原')
        fn = info.definition('入口')
        other = replace(fn, name='另一个入口')
        req = Requirement(fn.body[1].span, 'binding', 'shared')
        program = replace(info.program, functions=(fn, other), requirements=(req,))
        ambiguous = analyze(program, info.environment)
        with self.assertRaises(Unsupported):
            simulate(ambiguous, '入口', [], [])
        self.assertEqual(simulate(ambiguous, '入口', [], [], model_only=True).unchecked, (req,))

    def test_author_support_cannot_discharge_a_protocol_constraint(self):
        fn = bind('新=原').definition('入口')
        req = Requirement(fn.body[1].span, 'binding', 'shared', 'protocol')
        with self.assertRaises(Unsupported):
            simulate(bind('新=原', req), '入口', [], [])
        with self.assertRaises(ValueError):
            replace(req, origin='automatic')

    def test_positive_bound_cannot_discharge_a_wire_requirement(self):
        program, errors = parse('g(x){omit} f(x){return g(x=x)+1}', 'math.al')
        self.assertFalse(errors)
        layout = Requirement(Span('wire', 0, 4), 'alignment', '8', 'protocol')
        info = analyze(replace(program, requirements=(layout,)), Environment('A'))
        g = info.definition('g')
        strict = check_positive(info, 'f', total_nonnegative=g)
        self.assertEqual((strict.status, strict.gap), ('error', 'unsupported_requirement'))
        self.assertEqual(strict.location, layout.span)
        self.assertIsNone(strict.lower_bound)
        model = check_positive(info, 'f', total_nonnegative=g, model_only=True)
        self.assertEqual((model.status, model.lower_bound), ('conditional', 1))
        self.assertEqual(model.unchecked, (layout,))
        self.assertEqual(check_positive(info, 'f', model_only=True).unchecked, (layout,))
        again = check_positive(info, 'f', total_nonnegative=g)
        self.assertEqual(again, strict)
        self.assertEqual(model.against(again).status, 'stale')

    def test_omission_does_not_erase_unchecked_requirements(self):
        program, errors = parse('入口(){omit}', 'f.al')
        self.assertFalse(errors)
        req = Requirement(Span('wire', 0, 3), 'alignment', '8', 'protocol')
        info = analyze(replace(program, requirements=(req,)), Environment('A'))
        run = simulate(info, '入口', [], [], model_only=True)
        self.assertIsNotNone(run.pending)
        self.assertEqual(run.unchecked, (req,))
