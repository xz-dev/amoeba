"""Observe physical line depth and local spelling through the public formatter."""

from amoeba_frontend.scoped import Layout, language
from amoeba_sdk import format_source
from amoeba_sdk.reading import Selection, read_scoped

LINES = {
    1: 'syntax 甲(){', 2: 'language 乙(){', 3: 'f(){return 1+2} // +',
    4: '字(){return "a+b"} // +', 5: 'g():', 6: '  return 3+4', 7: '}',
    8: 'x=1+2', 9: 'syntax 甲(){language 乙(){g():', 10: 'h(){return 5+6}',
}


def render(codes, choices):
    assert len(codes) == len(choices)
    result = []
    for code, (level, style) in zip(codes, choices, strict=True):
        assert type(level) is int and type(style) is int and style in (0, 1, 2)
        line = LINES[code].lstrip().replace('+', ('+', '⊕', '⊞')[style], 1)
        result.append('\t' * level + line)
    return '\n'.join(result)


def formatted(codes):
    text = '\n'.join(LINES[n] for n in codes)
    spellings = {}

    def read(raw, source):
        layout = Layout()

        def select(item, *_):
            name = item.value.name
            symbol = {'甲': '⊕', '乙': '⊞'}[name]
            return Selection(language(name=name, layout=layout, aliases=((symbol, '+'),),
                                      preferred=(symbol,), indent=True), ())

        reading = read_scoped(raw, source, language(layout=layout), select)
        assert not reading.diagnostics and reading.pending is None
        spellings.update(layout.spellings)
        return reading.program, layout.tokens(raw, source), ()

    output = format_source(text, 'doc', read, spellings)
    assert format_source(output, 'doc', read, spellings) == output
    return output
