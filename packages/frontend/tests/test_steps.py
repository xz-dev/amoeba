import unittest

from amoeba_frontend import steps
from amoeba_sdk import Span


class StepsTests(unittest.TestCase):
    def test_nested_groups_in_source_order(self):
        branch = 'if ok {\r\n  //step 2 内层\r\n  return x\r\n}'
        group = f'x = 1\r\n{branch}\r\ny = 2'
        text = f'订单(ok) {{\r\n  // step 1 查询\r\n{group}\r\n// step 1\r\nreturn y\r\n}}'

        def span(part):
            start = text.rindex(part)
            return Span('订单.al', start, start + len(part))

        self.assertEqual(steps(text, '订单.al'), (
            (span('// step 1 查询'), span(group)),
            (span('//step 2 内层'), span('return x')),
            (span('// step 1'), span('return y')),
        ))

    def test_only_last_heading_before_statements(self):
        text = '''f() {
    // step 1 empty
    //step 2
    x = "a""b
// step 3
c" // step 4
    // path//step 5
    // step 6/file
    return x
    // step 7 empty
}
g() { return 0 }'''
        (heading, group), = steps(text, 'test.al')
        self.assertEqual(text[heading.start:heading.end], '//step 2')
        self.assertEqual(group, Span('test.al', text.index('x ='), text.index('return x') + len('return x')))

    def test_heading_line_endings(self):
        for newline in ('\n', '\r\n', '\r'):
            with self.subTest(newline=newline):
                text = newline.join(('f(){', '//step 1', 'return 0}'))
                (heading, group), = steps(text, 'test.al')
                self.assertEqual(text[heading.start:heading.end], '//step 1')
                self.assertEqual(text[group.start:group.end], 'return 0')
                self.assertEqual(steps(f'f(){{ //step 1{newline}return 0}}', 'test.al'), ())

    def test_invalid_source(self):
        with self.assertRaises(ValueError):
            steps('f() {\n// step 1\nreturn 1 } g() {', 'test.al')
