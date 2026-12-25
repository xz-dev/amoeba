"""Exercise only the fixed examples, not arbitrary translated source."""

import subprocess
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path

import personal_c as c
import personal_python as py
from amoeba_frontend import parse
from amoeba_sdk import Unsupported
from amoeba_sdk.translation import restore, translate

READ_C = partial(c.read, factory=parse)


def example(name, reader):
    return reader(Path(__file__).with_name(name).read_bytes().decode(), name)


# The caller must still run after the early return. Check the error kind as well
# as the payload: a failed conversion could otherwise look like an unchanged 7.
PYTHON = '''
from collections import namedtuple
Result = namedtuple('Result', 'failed kind code')
calls = 0
def convert(r):
    global calls
    calls += 1
    return Result(True, 'mapped', r.code)

def caller():
    for failed in (False, True):
        original = Result(failed, 'raw' if failed else 'ok', 7)
        value = choose(original, Result(False, 'ok', 29))
        if value.kind == 'raw':
            assert value is original
        print('caller', int(value.failed), value.kind, value.code, calls)
caller()
'''
C_TYPES = '''
#include <stdio.h>
typedef enum { ok, raw, mapped } Kind;
typedef struct { _Bool failed; Kind kind; int code; } Result;
static int calls;
Result convert(Result r) { ++calls; return (Result){1, mapped, r.code}; }
'''
C_CALLER = '''
int main(void) {
    const char *names[] = {"ok", "raw", "mapped"};
    for (int failed = 0; failed <= 1; ++failed) {
        Result r = choose((Result){failed, failed ? raw : ok, 7}, (Result){0, ok, 29});
        printf("caller %d %s %d %d\\n", r.failed, names[r.kind], r.code, calls);
    }
}
'''


def observe(doc):
    if doc.language == 'python':
        return subprocess.check_output([sys.executable, '-IBS', '-'], input=(doc.text + PYTHON).encode(), timeout=10)
    with tempfile.TemporaryDirectory(dir='/var/tmp') as temp:
        exe = Path(temp) / 'choose'
        subprocess.run(['cc', '-std=c17', '-pedantic-errors', '-x', 'c', '-', '-o', exe],
                       input=(C_TYPES + doc.text + C_CALLER).encode(), check=True, timeout=20)
        return subprocess.check_output([exe], timeout=10)


class RoundTrip(unittest.TestCase):
    def test_two_languages_two_meanings(self):
        for name, read, emit, other_read, other_emit in (
            ('choose.c', READ_C, c.emit, py.read, py.emit),
            ('choose.py', py.read, py.emit, READ_C, c.emit),
        ):
            doc = example(name, read)
            expected = b'caller 0 ok 29 0\ncaller 1 raw 7 0\n'
            self.assertEqual(observe(doc), expected)
            trip = translate(doc, 'personal', emit=partial(other_emit, mode='same'),
                             read=partial(other_read, mode='same'))
            short = trip.rendered
            self.assertEqual(restore(short, trip), doc.text)
            guard = doc.program.functions[0].body[0]
            site = short.program.functions[0].body[0].span
            self.assertEqual(short.text[site.start:site.end], 'result?' + (';' if name == 'choose.py' else ''))
            self.assertIn(site, trip.targets(guard.span))
            for op in (guard.span, guard.body[0].span, guard.condition.span):
                self.assertIn(op, trip.sources(site))
            self.assertEqual(short.comments[1].body, ' 保留 ? 前的原值')
            self.assertEqual(short.comments[1].before, site)
            self.assertEqual(trip.sources(short.comments[1].span), (doc.comments[1].span,))
            converted = other_read(short.text, short.source, mode='convert')
            self.assertNotEqual(short.version, converted.version)
            with self.assertRaises(Unsupported):
                restore(converted, trip)
            for variant, answer, wrong in ((short, expected, 'convert'),
                                            (converted, b'caller 0 ok 29 0\ncaller 1 mapped 7 1\n', 'same')):
                with self.subTest(source=name, mode=variant.revision):
                    for reader, writer in ((read, emit), (other_read, other_emit)):
                        expanded = translate(variant, 'standard', emit=writer, read=reader)
                        self.assertEqual(observe(expanded.rendered), answer)
                        self.assertEqual(restore(expanded.rendered, expanded), short.text)
                    with self.assertRaises(Unsupported) as mismatch:
                        emit(variant, mode=wrong)
                    self.assertEqual(mismatch.exception.span, site)
            # Even if a writer fails to check, reading a different meaning must stop the translation.
            with self.assertRaises(Unsupported):
                translate(doc, 'wrong', emit=lambda _, text=short.text: text, read=partial(other_read, mode='convert'))

    def test_two_guards_keep_distinct_comment_and_return_sites(self):
        text = ('def choose(a, b, fallback):\r\n    # 先 ? 𐐀\r\n    a?\r\n'
                '    # 后 ?\r\n    b?\r\n    return fallback\r\n')
        for mode in ('same', 'convert'):
            original = py.read(text, 'short.py', mode=mode)
            expanded = translate(original, 'explicit.c', emit=c.emit, read=READ_C)
            back = translate(expanded.rendered, 'back.py', emit=partial(py.emit, mode=mode),
                             read=partial(py.read, mode=mode))
            for i, name in enumerate(('a', 'b')):
                site = original.program.functions[0].body[i].span
                guard = expanded.rendered.program.functions[0].body[i]
                self.assertEqual(expanded.rendered.comments[i].before, guard.span)
                self.assertEqual(expanded.sources(guard.body[0].span), (site,))
                short = back.rendered.program.functions[0].body[i].span
                self.assertEqual(back.rendered.comments[i].before, short)
                self.assertEqual(back.rendered.text[short.start:short.end], name + '?')
                self.assertIn(guard.body[0].span, back.sources(short))
                self.assertNotIn(expanded.rendered.program.functions[0].body[1 - i].span, back.sources(short))
            self.assertEqual(restore(expanded.rendered, expanded), text)

    def test_restoring_a_spelling_requires_choosing_its_origin(self):
        doc = example('choose.py', py.read)
        alt = py.read(doc.text.replace('result.failed', '(result.failed)'), doc.source)
        first, second = (translate(d, 'personal', emit=partial(c.emit, mode='same'),
                                   read=partial(READ_C, mode='same')) for d in (doc, alt))
        self.assertEqual(first.rendered, second.rendered)
        self.assertNotEqual(restore(first.rendered, first), restore(first.rendered, second))
        with self.assertRaises(Unsupported):
            restore(first.rendered, None)
        changed = READ_C(first.rendered.text.replace('原值', '改稿'), 'personal', mode='same')
        with self.assertRaises(Unsupported):
            restore(changed, first)

    def test_c_host_names_must_not_capture_declarations(self):
        for name in ('printf', 'remove', 'FILE', 'stdin', 'main', 'Kind', 'ok', 'calls'):
            doc = py.read(f'def {name}(x): return x', 'from')
            with self.subTest(name=name):
                with self.assertRaises(Unsupported) as err:
                    translate(doc, 'to', emit=c.emit, read=READ_C)
                self.assertEqual(err.exception.span, doc.program.functions[0].span)
        with self.assertRaises(Unsupported):
            c.emit(py.read('def f(NULL): return NULL', 'from'))
        # Local parameters can shadow ordinary external declarations but not macros.
        local = py.read('def f(printf): return printf', 'from')
        translate(local, 'to', emit=c.emit, read=READ_C)

    def test_comments_cannot_change_the_other_language(self):
        for src, read, emit in (('// coding: latin-1\nResult 选(Result x){return x;}', READ_C, py.emit),
                                ('# end\\\ndef choose(x): return x', py.read, c.emit)):
            with self.assertRaises(Unsupported):
                emit(read(src, 'source'))
