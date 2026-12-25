"""Select scoped readers by simulating only the requested, earlier pure definitions."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cache
from hashlib import sha256
from itertools import chain

from amoeba_core import analyze, global_references, simulate, type_references
from amoeba_frontend.scoped import Layout, language
from amoeba_sdk import (
    Analysis,
    Assign,
    Call,
    Diagnostic,
    Effect,
    Environment,
    Function,
    Hole,
    Import,
    Name,
    Program,
    Span,
    TypeAlias,
    Variable,
)
from amoeba_sdk.reading import Enter, Language, Reading, Selection, Syntax, read_scoped
from amoeba_sdk.rules import Rule, resolve_rules
from amoeba_sdk.translation import Document

LoadRule = Callable[[Import, str], tuple[Program, tuple[Diagnostic, ...], dict[str, str]]]


def _operation(value, analysis: Analysis, span: Span, label: str) -> Function | Diagnostic:
    if type(value) is not dict or value.keys() != {'operation'} or type(value['operation']) is not str:
        return Diagnostic(span, 'invalid_syntax_rule', f'{label}需要函数')
    # Observation loses identity, including the distinction between a closure and a global.
    name = value['operation']
    matches = [fn for fn in analysis.program.functions if fn.name == name]
    if (len(matches) != 1 or any(fn.name == name for fn, _ in analysis.closure_bindings)
            or not any(fn is matches[0] for _, fn in analysis.function_uses)):
        return Diagnostic(span, 'invalid_syntax_rule', f'{label}无法确定唯一顶层函数：{name}')
    return matches[0]


@dataclass(frozen=True)
class _Preferred:
    original: str


def _configuration(result, span: Span, analysis: Analysis, blocks):
    if (type(result) is not dict or not result or result.keys() - {'缩进', '别名', '条件', '块'}
            or type(result.get('缩进', False)) is not bool or type(result.get('别名', [])) is not list
            or type(result.get('块', {})) is not dict):
        return Diagnostic(span, 'invalid_syntax_rule', '读法须返回缩进布尔值、条件表、别名序列或块映射组成的记录')
    rules = []
    for head, operation in result.get('块', {}).items():
        fn = _operation(operation, analysis, span, f'{head} 块变换')
        if isinstance(fn, Diagnostic):
            return fn
        if not fn.params:
            return Diagnostic(fn.span, 'invalid_syntax_rule', f'{fn.name} 需要一个块形参')
        rules.append(Rule('块.' + head, fn.span, span))
        blocks[head] = analysis, fn
    if '缩进' in result:
        rules.append(Rule('缩进', result['缩进'], span))
    if '条件' in result:
        table = result['条件']
        if type(table) is not list or len(table) != 2 or not all(type(v) is bool for v in table):
            return Diagnostic(span, 'invalid_syntax_rule', '条件表须为两个布尔值组成的序列')
        rules.append(Rule('if', tuple(table), span))
    for item in result.get('别名', ()):
        if (type(item) is not dict or item.keys() - {'符号', '原写法', '开放', '覆盖', '运算', '首选'}
                or not all(type(item.get(k)) is int and 0 <= item[k] <= 0x10ffff for k in ('符号', '原写法'))):
            return Diagnostic(span, 'invalid_syntax_rule', '别名须给出符号和原写法两个码点')
        opened, override = item.get('开放', False), item.get('覆盖', False)
        if type(opened) is not bool or type(override) is not bool:
            return Diagnostic(span, 'invalid_syntax_rule', '开放和覆盖须为布尔值')
        symbol, target = chr(item['符号']), chr(item['原写法'])
        if target not in '+->≥∧∨¬':
            return Diagnostic(span, 'invalid_syntax_rule', f'不支持的原写法：{target!r}')
        preferred = item.get('首选', False)
        if type(preferred) is not bool or (preferred and '运算' in item):
            return Diagnostic(span, 'invalid_syntax_rule', '首选须为布尔值，且只能为已有运算指定首选拼写')
        if preferred:
            target = _Preferred(target)
        elif '运算' in item:
            if target != '+':
                return Diagnostic(span, 'invalid_syntax_rule', '二元运算的原写法须为 +')
            target = _operation(item['运算'], analysis, span, f'{symbol} 运算')
            if isinstance(target, Diagnostic):
                return target
            if len(target.params) != 2:
                return Diagnostic(target.span, 'invalid_syntax_rule', f'{target.name} 需要两个形参')
        rules.append(Rule(symbol, target, span, opened, override))
    return rules


def _arguments(call: Enter, span: Span, fn: Function, inputs):
    params = {p.name for p in fn.params}
    arguments = dict(call.arguments)
    for key in arguments:
        if key not in params:
            return Diagnostic(span, 'unknown_argument', key)
    for param in fn.params:
        if param.name not in arguments:
            return Diagnostic(span, 'missing_argument', param.name)
    values = {}
    for key, value in arguments.items():
        use = span
        if isinstance(value, Name):
            use = value.span
            if value.name not in inputs:
                return Diagnostic(use, 'missing_syntax_input', f'缺少显式读法输入：{value.name}')
            value = inputs[value.name]
        if not (type(value) is bool or type(value) is int and value >= 0 or type(value) is str and len(value) == 1):
            return Diagnostic(use, 'invalid_syntax_input', f'{key} 需要自然数、布尔或单字符')
        values[key] = value
    return [values[param.name] for param in fn.params]


def _ambiguous(name, use, candidates):
    sites = '、'.join(f'{d.span.source}:{d.span.start}' + (f' ({d.path})' if isinstance(d, Import) else '')
                     for d in candidates)
    return Diagnostic(use, 'ambiguous_syntax', f'{name} 有多个定义：{sites}')


def _function(name, use, fn):
    if isinstance(fn, Diagnostic):
        return fn
    if fn is None or isinstance(fn, TypeAlias) or isinstance(fn, Function) and fn.name != name:
        return Diagnostic(use, 'unknown_syntax', f'此前没有定义读法函数：{name}')
    if not isinstance(fn, Function):
        return Diagnostic(use, 'missing_syntax_input', f'{name} 不是可用的纯函数，不能读取运行值')
    return fn


def _transform(blocks: dict[str, tuple[Analysis, Function]], call: Call) -> tuple[Span, tuple[str, ...]] | Diagnostic:
    if call.name not in blocks:
        return Diagnostic(call.span, 'unknown_syntax', f'未定义块写法：{call.name}')
    analysis, fn = blocks[call.name]

    def error(message, site=call.span, code='invalid_syntax_rule'):
        return Diagnostic(site, code, f'{message}（块变换 {fn.span.source}:{fn.span.start}）')

    params = [p.name for p in fn.params[:-1]]
    if len(call.keys) != len(call.args):
        return error('块调用需要具名实参')
    refs = {}
    for index, key in enumerate(call.keys, 1):
        if key.name not in params:
            return error(key.name, key.span, 'unknown_argument')
        if key.name in refs:
            return error(key.name, key.span, 'duplicate_argument')
        refs[key.name] = index
    for param in params:
        if param not in refs:
            return error(param, code='missing_argument')
    args = [refs[param] for param in params] + [len(refs) + 1]
    if analysis.program.root != fn.span.source:
        analysis = replace(analysis, program=replace(analysis.program, root=fn.span.source))
    run = simulate(analysis, fn.name, args, (), max_steps=10_000, collect_references=True)
    if run.error:
        return error(run.error.message, code=run.error.code)
    if run.pending:
        return error('块变换缺少编译阶段输入', code='missing_syntax_input')
    result = run.result
    if (type(result) is not dict or len(run.result_inputs) != len(args)
            or any(slot is None or args[slot] != index for index, slot in enumerate(run.result_inputs, 1))):
        return error('块变换须按书写顺序各保留一次实参引用，最后保留块引用')
    return fn.span, tuple(result)


def _file_owner(declarations, site):
    if site in declarations:
        return site
    # Nested operations have the same compile-time boundary as their enclosing declaration.
    return next((s for s in declarations if s.source == site.source
                 and s.start <= site.start and site.end <= s.end), None)


def _reader_analysis(program: Program, rule: Function, missing):
    for fn in program.functions:
        # Lowered classes start with a synthetic assignment spanning the constructor.
        if fn.body and isinstance(fn.body[0], Assign) and fn.body[0].span.end == fn.span.end:
            return Diagnostic(fn.span, 'invalid_syntax_rule', f'{fn.name} 是类而非普通函数')
    analysis = analyze(program, Environment('syntax', frozenset()))
    if not (missing or program.effects or program.variables or analysis.holes):
        return analysis

    declarations = {d.span for d in (*program.functions, *program.variables)}

    def owner(site):
        return _file_owner(declarations, site)

    # Resolve later names only in the final program; all other binding errors
    # (in particular visibility and types) still apply to the known slice.
    for error in analysis.diagnostics:
        if error.code not in ('unresolved_name', 'unresolved_call') or owner(error.span) not in missing:
            return error

    # Keep callers intact. Only the evaluator knows which call a branch takes.
    for site in analysis.calls:
        if site.effect is not None:
            missing[owner(site.owner.span)] = Diagnostic(site.call.span, 'missing_syntax_input', site.call.name)
    for use in analysis.variable_uses:
        missing[owner(use.owner.span)] = Diagnostic(use.reference.span, 'missing_syntax_input', use.target.name)
    # Real holes stay at their original control-flow sites. A skipped branch
    # must not make a usable operation disappear from the language.
    if not analysis.function_uses and analysis.holes:
        hole = analysis.holes[0]
        return Diagnostic(hole.span, 'missing_syntax_input', f'读法函数 {hole.owner.name} 有未补全的操作')
    if rule.span in missing:
        return missing[rule.span]
    if not analysis.function_uses:
        if missing:
            return next(iter(missing.values()))
        item = (program.effects or program.variables)[0]
        return Diagnostic(item.span, 'missing_syntax_input', f'读法不能依赖运行值：{item.name}')
    functions = tuple(replace(fn, body=(Hole(fn.span),)) if fn.span in missing else fn
                      for fn in program.functions)
    runtime = {(d.span.source, d.name) for d in (*program.effects, *program.variables)}
    imports = tuple(i for i in program.imports if i.qualified or (i.target, i.name.name) not in runtime)
    return analyze(replace(program, functions=functions, effects=(), variables=(), imports=imports), analysis.environment)


def _evaluate(program: Program, rule: Function, values, blocks, missing):
    analysis = _reader_analysis(program, rule, missing)
    if isinstance(analysis, Diagnostic):
        return analysis
    if analysis.diagnostics:
        return analysis.diagnostics[0]
    args = [ord(v) if type(v) is str else v for v in values]
    run = simulate(analysis, rule.name, args, (), max_steps=10_000)
    if run.error:
        return run.error
    if run.pending:
        return Diagnostic(run.pending.span, 'missing_syntax_input', f'读法函数 {rule.name} 缺少运行值')
    config = _configuration(run.result, rule.span, analysis, blocks)
    if not missing or isinstance(config, Diagnostic):
        return config
    deferred = {fn.span: fn for fn in program.functions if fn.span in missing}
    # A registered transform can also be unused. A missing body must stop at its
    # actual invocation, not invalidate every declaration in the enclosing scope.
    return [replace(r, value=deferred[r.value.span]) if isinstance(r.value, Function) and r.value.span in deferred
            else r for r in config]


def _root_declarations(program, name):
    declarations = chain(program.functions, program.effects, program.variables, program.type_aliases)
    return [d for d in declarations if d.span.source == program.root
            and (d.name.name if isinstance(d.name, Name) else d.name) == name]


def rule_references(fn, names, can_shadow, *, file_names, modules, declarations=()):
    references = global_references(fn, file_names=file_names, modules=modules)
    # Only a write to an actual file variable is a shared write.
    shadowable = set()
    for name in references:
        candidates = names.get(name, ())
        if name not in file_names or name in declarations or len(candidates) != 1:
            continue
        item = candidates[0]
        if isinstance(item, Import) and not item.qualified and can_shadow(item):
            shadowable.add(name)
    if shadowable:
        return global_references(fn, file_names=file_names - shadowable, modules=modules)
    return references


def read_module(text: str, source: str, *, inputs: dict[str, int | bool | str] | None = None,
                load_rule: LoadRule | None = None, can_shadow: Callable[[Import], bool] | None = None,
                layout: Layout | None = None) -> Reading:
    if inputs is None:
        inputs = {}
    if type(inputs) is not dict:
        raise TypeError('inputs 须为显式字典')

    def select(opening: Syntax, active: Language, prior: tuple[Program, ...]) -> Selection | Diagnostic:
        names = defaultdict(list)
        file_names = set()
        modules = set()
        for part in prior:
            for item in (*part.functions, *part.effects, *part.variables, *part.imports, *part.type_aliases):
                names[item.name.name if isinstance(item.name, Name) else item.name].append(item)
            file_names.update(v.name for v in part.variables)
            for imp in part.imports:
                (modules if imp.qualified else file_names).add(imp.name.name)

        def lookup(name, use):
            candidates = names[name.partition('.')[0]]
            if len(candidates) > 1:
                return _ambiguous(name, use, candidates)
            return candidates[0] if candidates else None

        def load(imp, name, texts):
            head, dot, member = name.partition('.')
            if imp.qualified != bool(dot):
                return Diagnostic(opening.span, 'unknown_syntax', f'未导入读法定义：{name}')
            if load_rule is None:
                return Diagnostic(opening.span, 'missing_syntax_input', f'缺少显式读法输入：{name}')
            try:
                program, errors, sources = load_rule(imp, member if dot else head)
            except (OSError, ValueError, RuntimeError) as exc:
                return Diagnostic(opening.span, 'import_error', f'{imp.path}：{exc}')
            if errors:
                return errors[0]
            texts.update(sources)
            return program

        def local_program(rule, dependency, missing):
            def shadowable(imp):
                if load_rule is None:
                    return False
                if can_shadow is not None:
                    return can_shadow(imp)
                name = imp.name.name
                part = dependency(imp, name)
                if isinstance(part, Diagnostic):
                    return False
                matches = _root_declarations(part, name)
                return len(matches) == 1 and not isinstance(matches[0], Variable) and not matches[0].private

            declarations = [rule]
            effects = []
            dependencies = {}
            seen = {rule.name}
            for declaration in declarations:
                references = rule_references(declaration, names, shadowable, file_names=file_names, modules=modules)
                for name in references:
                    if name in seen:
                        continue
                    helper = lookup(name, declaration.span)
                    if helper is None:
                        missing[declaration.span] = _function(name, declaration.span, helper)
                        continue
                    seen.add(name)
                    if isinstance(helper, Variable):
                        declarations.append(helper)
                        continue
                    if isinstance(helper, Effect):
                        effects.append(helper)
                        continue
                    if isinstance(helper, Import):
                        dependencies[name] = helper
                        continue
                    helper = _function(name, declaration.span, helper)
                    if isinstance(helper, Diagnostic):
                        return helper
                    declarations.append(helper)

            variables = [v for v in declarations if isinstance(v, Variable)]
            functions = [f for f in declarations if isinstance(f, Function)]
            types = []
            for declaration in chain(functions, types):
                for ref in type_references(declaration):
                    if ref.name in seen:
                        continue
                    alias = lookup(ref.name, ref.span)
                    if isinstance(alias, Diagnostic):
                        return alias
                    if isinstance(alias, Import):
                        dependencies[ref.name] = alias
                    elif isinstance(alias, TypeAlias) and '.' not in ref.name:
                        types.append(alias)
                    seen.add(ref.name)

            # Imported slices already contain their own closure, in their own file scopes.
            imports = []
            for name, imp in dependencies.items():
                part = dependency(imp, name)
                if isinstance(part, Diagnostic):
                    return part
                imports.append(replace(imp, target=part.root))
                imports.extend(part.imports)
                functions.extend(part.functions)
                types.extend(part.type_aliases)
                effects.extend(part.effects)
                variables.extend(part.variables)

            def unique(items):
                return tuple({item.span: item for item in items}.values())

            return Program(unique(functions), unique(imports), root=source, type_aliases=unique(types),
                           effects=unique(effects), variables=unique(variables))

        blocks = {}

        def component(call: Enter):
            rule = lookup(call.name, opening.span)
            texts = {source: text}
            program = None
            if isinstance(rule, Import) and load_rule is not None:
                program = load(rule, call.name, texts)
                if isinstance(program, Diagnostic):
                    return program
                member = call.name.rpartition('.')[2]
                matches = _root_declarations(program, member)
                if len(matches) > 1:
                    return _ambiguous(call.name, opening.span, matches)
                if not matches:
                    return Diagnostic(opening.span, 'unknown_syntax', f'{rule.path} 没有定义读法函数：{member}')
                rule = matches[0]
                if rule.private:
                    return Diagnostic(rule.span, 'private_name', call.name)
                rule = _function(member, rule.span, rule)
            else:
                rule = _function(call.name, opening.span, rule)
            if isinstance(rule, Diagnostic):
                return rule
            values = _arguments(call, opening.span, rule, inputs)
            if isinstance(values, Diagnostic):
                return values
            @cache
            def dependency(imp, name):
                return load(imp, name, texts)

            missing = {}
            if program is None:
                program = local_program(rule, dependency, missing)
                if isinstance(program, Diagnostic):
                    return program
            config = _evaluate(program, rule, values, blocks, missing)
            if isinstance(config, Diagnostic):
                return config
            signature = []
            for setting in config:
                fn = setting.value
                if isinstance(fn, Function):
                    visible = lookup(fn.name, opening.span)
                    if isinstance(visible, Diagnostic):
                        return visible
                    if isinstance(visible, Import) and not visible.qualified:
                        exported = dependency(visible, fn.name)
                        if isinstance(exported, Diagnostic):
                            return exported
                        matches = _root_declarations(exported, fn.name)
                        visible = matches[0] if len(matches) == 1 and not matches[0].private else None
                    if not isinstance(visible, Function) or visible.span != fn.span:
                        return Diagnostic(rule.span, 'invalid_syntax_rule', f'运算函数在使用处不可见：{fn.name}')
                    setting = replace(setting, value=('+', fn.span))
                signature.append(setting)
            spans = [item.span for item in chain(program.functions, program.type_aliases,
                                                 program.variables, program.effects)]
            definitions = [(s, texts[s.source][s.start:s.end]) for s in spans]
            basis = (call.name, rule.span, definitions, program.imports,
                     [hex(v) if type(v) is int else v for v in values], signature)
            return config, spans, basis

        calls = (opening.value, *opening.value.components)
        name = '、'.join(call.name for call in calls)
        rules = []
        definitions = []
        components = []
        for call in calls:
            result = component(call)
            if isinstance(result, Diagnostic):
                site = result.span
                if site.source != source or site.end > opening.span.end:
                    return Diagnostic(opening.span, result.code, f'{site.source}:{site.start}：{result.message}')
                return result
            config, spans, basis = result
            rules.extend(config)
            definitions.extend(spans)
            components.append(basis)
        resolved = resolve_rules(opening.span, tuple(rules), sealed=frozenset({'if'}),
                                 environment=name if opening.value.environment else None)
        if isinstance(resolved, Diagnostic):
            return resolved
        # First resolve each symbol, then decide which spelling owns an operation.
        # A replaced rule must not leave its old printing preference behind.
        preferred = resolve_rules(opening.span, tuple(
            Rule('首选.' + r.value.original, r.key, r.span) for r in resolved if isinstance(r.value, _Preferred)))
        if isinstance(preferred, Diagnostic):
            return preferred
        settings = {r.key: r.value.original if isinstance(r.value, _Preferred) else r.value
                    for r in resolved if not r.key.startswith('块.')}
        indent = settings.pop('缩进', False)
        condition = settings.pop('if', (False, True))
        basis = (active.version, opening.span, text[opening.span.start:opening.span.end], components)
        version = sha256(repr(basis).encode()).hexdigest()
        options = {'blocks': lambda call: _transform(blocks, call)} if blocks else {}
        infix = tuple((symbol, '+', fn) for symbol, fn in settings.items() if isinstance(fn, Function))
        if infix:
            options['infix'] = infix
        aliases = tuple((symbol, target) for symbol, target in settings.items() if isinstance(target, str))
        try:
            selected = language(name=name, version=version, aliases=aliases, indent=indent,
                                condition=condition, layout=layout, preferred=tuple(r.value for r in preferred), **options)
        except ValueError as error:
            sites = '、'.join(f'{r.span.source}:{r.span.start}' for r in resolved if r.key in settings)
            return Diagnostic(opening.span, 'invalid_syntax_rule', f'{sites}：{error}')
        if not opening.value.environment:
            # A reader change cannot reset an enclosing language's sealed semantics.
            selected = replace(selected, expand=active.expand)
        return Selection(selected, tuple(dict.fromkeys(definitions)))

    return read_scoped(text, source, language(layout=layout), select)


def read_document(text: str, source: str) -> Document | Diagnostic:
    """Read local rules from this buffer only. No imports or ambient rule inputs."""
    layout = Layout()
    reading = read_module(text, source, layout=layout)
    if reading.diagnostics:
        return reading.diagnostics[0]
    # The text already pins every definition and activation boundary. Keep the
    # reader revision independent of the offsets changed by formatting.
    return Document(source, text, 'scoped', '1', reading.program, layout=layout.tokens(text, source),
                    spellings=tuple(layout.spellings.items()))
