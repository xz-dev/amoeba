"""Hand-selected frontend inputs, with a projection separate from the actual SDK reader."""

from amoeba_frontend import index_source, parse, read_document, read_header, steps
from amoeba_sdk import Span

DECLARATIONS = ('effect 查(键)', '数:=自然数', '甲=1', 'private 主(){return 甲}')
STATEMENTS = {1: '// step 1', 2: '//step 2', 3: '甲="// step 3"', 4: '乙=1 // step 4',
              5: '//step 5', 6: 'return 乙', 7: 'if true {', 8: 'return 1', 9: '}', 10: 'return 0'}


def imports(data):
    path = ('/a', './a b.al', '../a.al')[data['路径']]
    raw = f'"{path}"' if ' ' in path else path
    text = f'import {raw} as 库' if data['别名'] else f'from {raw} import 查'
    if data['多余']:
        text += ' y'
    document = read_document(text, '原')
    if hasattr(document, 'code'):
        expected = Span('原', 7, 9) if not data['路径'] else Span('原', len(text) - 1, len(text))
        assert document.code == 'syntax_error' and document.span == expected, document
        return 0
    item, = document.program.imports
    assert item.path == path and item.name.name == ('库' if data['别名'] else '查')
    assert item.name.span == Span('原', len(text) - 1, len(text))
    assert len(document.layout) == 1 and document.layout[0].role == 'protected'
    return 2 if item.qualified else 1


def declarations(data):
    text = '\n'.join(DECLARATIONS[i - 1] for i in data['声明'])
    positions, imported, errors = index_source(text, '原')
    assert not imported and not errors
    assert positions == {'查': [0], '数': [12], '甲': [19], '主': [23]}
    header = read_header(text, '原', 23)
    assert not header.diagnostics and header.function.private and not header.function.body
    program, errors = parse(text, '原')
    assert not errors and program.functions[0].private and program.functions[0].body
    return sum(len(group) for group in (program.effects, program.type_aliases, program.variables, program.functions))


def headings(data):
    text = '主(){\n' + '\n'.join(STATEMENTS[i] for i in data['行']) + '\n}'
    document = read_document(text, '原')
    assert document.text == text
    groups = steps(text, '原')
    if 7 in data['行']:
        expected = [(5, 14, 15, 53), (25, 33, 34, 42)]
    else:
        expected = [(15, 23, 24, 41), (52, 60, 61, 69)]
        protected = [text[t.span.start:t.span.end] for t in document.layout if t.role == 'protected']
        assert '"// step 3"' in protected and '// step 4' in protected
    assert groups == tuple((Span('原', a, b), Span('原', c, d)) for a, b, c, d in expected), groups
    return len(groups)


def diagnostic(data):
    keys = [('甲', '乙', 'this')[n - 1] for n in data['各键']]
    params = ','.join(keys)
    text = {1: '主(){return 查(1)}', 2: f'effect 查({params})', 3: f'class 类({params}){{}}'}[data['类别']]
    error = read_document(text, '原')
    if error.span.source != '原' or not 0 <= error.span.start <= error.span.end <= len(text):
        raise ValueError('诊断位置不属于本次输入')
    code = {'named_argument_required': 1, 'duplicate_parameter': 2, 'reserved_receiver': 3}[error.code]
    return code, [error.span.source, error.span.start, error.span.end]


def observe(data):
    if '路径' in data:
        return imports(data)
    if '声明' in data:
        return declarations(data)
    if '行' in data:
        return headings(data)
    return diagnostic(data)
