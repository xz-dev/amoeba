import unittest
from dataclasses import replace

from amoeba_sdk import (
    Call,
    Function,
    If,
    Import,
    Literal,
    Name,
    Program,
    Return,
    Span,
    Unsupported,
)
from amoeba_sdk.translation import Comment, Document, restore, translate


def example(text, source, value=1):
    site = Span(source, 1, len(text))
    body = (Return(site, Literal(site, value)),)
    fn = Function(Span(source, 0, len(text)), 'entry', (), body)
    return Document(source, text, 'example', '1', Program((fn,)), (Comment(Span(source, 0, 1), text[0], site),))


class TranslationTests(unittest.TestCase):
    def test_recovery_requires_the_matching_document(self):
        old = example('答 1', 'a')
        trip = translate(old, 'b', emit=lambda _: '答一', read=example)
        self.assertEqual(restore(trip.rendered, trip), old.text)
        self.assertEqual(trip.sources(Span('b', 1, 2)), (Span('a', 1, 3),))
        self.assertEqual(trip.targets(Span('a', 0, 1)), (Span('b', 0, 1),))
        for doc in (replace(trip.rendered, revision='2'), replace(trip.rendered, text='另二')):
            with self.assertRaises(Unsupported):
                restore(doc, trip)
        for missing in (None, replace(trip, origins=()), replace(trip, original=replace(old, text='答 2')),
                        replace(trip, original=replace(old, revision='3'))):
            with self.assertRaises(Unsupported):
                restore(trip.rendered, missing)

    def test_equal_numbers_do_not_justify_reusing_a_changed_operation(self):
        trip = translate(example('答1', 'a'), 'b', emit=lambda _: '答一', read=example)
        with self.assertRaises(Unsupported):
            restore(example('答一', 'b', True), trip)

    def test_call_follows_the_declaration_not_an_arbitrary_valid_span(self):
        def read(text, source, index=0):
            offset = text.index('f')
            target = Span(source, offset, offset + 1)
            caller = Span(source, offset + 1, len(text))
            site = Span(source, offset + 2, len(text))
            call = Call(site, 'f', (), definition=(target, caller, site, None)[index])
            program = Program((Function(target, 'f', (), ()), Function(caller, 'g', (), (Return(site, call),))))
            return Document(source, text, 'bound', '1', program)

        doc = read('fgf', 'from')
        trip = translate(doc, 'to', emit=lambda _: ' fgf', read=read)
        self.assertEqual(trip.targets(Span('from', 0, 1)), (Span('to', 1, 2),))
        for i in (1, 2, 3):
            with self.subTest(index=i), self.assertRaises(Unsupported):
                translate(doc, 'to', emit=lambda _: ' fgf', read=lambda s, f, i=i: read(s, f, i))

    def test_qualified_expansion_can_refer_to_the_same_file(self):
        def read(text, source, wrong=False):
            alias = Import(Span(source, 0, 15), './s', Name(Span(source, 14, 15), 'm'), True, source)
            target = Span(source, text.index('f'), text.index('g'))
            caller = Span(source, target.end, len(text))
            site = Span(source, text.index('m.f'), len(text) - 1)
            call = Call(site, 'm.f', (), definition=caller if wrong else target)
            program = Program((Function(target, 'f', (), ()), Function(caller, 'g', (), (Return(site, call),))),
                              (alias,), root=source)
            return Document(source, text, 'bound', '1', program)

        original = read('import ./s as m\nf(){}g(){return m.f()}', 's')
        shifted = original.text.replace('\n', '\n\n')
        for target in ('s', 'b/s'):
            trip = translate(original, target, emit=lambda _: shifted, read=read)
            self.assertEqual(restore(trip.rendered, trip), original.text)
        with self.assertRaises(Unsupported):
            translate(original, 's', emit=lambda _: shifted, read=lambda s, f: read(s, f, True))

        def old_root(text, source):
            doc = read(text, source)
            return replace(doc, program=replace(doc.program, root=original.source))

        with self.assertRaises(Unsupported):
            translate(original, 'b/s', emit=lambda _: shifted, read=old_root)

    def test_comment_introduces_the_whole_guard_not_its_expanded_return(self):
        def guard(text, source):
            doc = example(text, source)
            fn, = doc.program.functions
            site = fn.body[0].span
            ret = replace(fn.body[0], span=Span(source, len(text) - 1, len(text)))
            test = If(site, Literal(site, True), (ret,))
            return replace(doc, program=Program((replace(fn, body=(test,)),)))

        short = guard('答?', 'a')
        trip = translate(short, 'b', emit=lambda _: '答if:r', read=guard)
        expanded = trip.rendered
        note, = expanded.comments
        inner = expanded.program.functions[0].body[0].body[0].span
        self.assertIn(inner, trip.targets(short.comments[0].before))
        misplaced = replace(expanded, comments=(replace(note, before=inner),))
        with self.assertRaises(Unsupported):
            translate(short, 'b', emit=lambda _: expanded.text, read=lambda *_: misplaced)
        with self.assertRaises(Unsupported):
            translate(misplaced, 'a', emit=lambda _: short.text, read=guard)

    def test_wrong_operation_or_comment_does_not_round_trip(self):
        first = example('答 1', 'a')
        other = example('答一', 'b')
        for bad in (example('答一', 'b', True), example('问一', 'b'), replace(other, source='c'),
                    replace(other, comments=()), replace(other, comments=(replace(other.comments[0], body='?'),)),
                    replace(other, comments=(replace(other.comments[0], before=Span('b', 0, 1)),))):
            with self.assertRaises(Unsupported):
                translate(first, 'b', emit=lambda _: '答一', read=lambda *_, bad=bad: bad)
