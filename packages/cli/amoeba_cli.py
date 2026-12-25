"""Read, check, simulate or generate. Generation never launches the output."""

from bisect import bisect_right
from dataclasses import asdict, replace
from hashlib import sha256
from importlib import import_module, metadata
import json
from os.path import relpath
import platform
from pathlib import Path
import re

from amoeba_core import analyze, effect_paths, global_references, simulate, type_references
from amoeba_frontend import index_source, parse, read_fragment, read_header
from amoeba_sdk import Diagnostic, Environment, For, If, Program, Return, Unsupported, While


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError(f'重复的字段或情境：{name}')
        result[name] = value
    return result


def _scenario(path):
    return _scenario_data(json.loads(path.read_bytes().decode('utf-8')))


def _scenario_data(data):
    if (not isinstance(data, dict) or data.keys() != {'args', 'responses'}
            or not isinstance(data['args'], list) or not isinstance(data['responses'], list)
            or any(type(x) not in (int, bool) for x in data['args'])
            or any(x not in ('T', 'S', 'D') for x in data['responses'])):
        raise ValueError('expected args and responses only (integers/booleans; T, S or D)')
    return data


def _boundary(source, root):
    root = (root or source.parent).resolve(strict=True)
    entry = source.resolve(strict=True)
    if not root.is_dir() or not entry.is_relative_to(root):
        raise OSError(f'入口文件不在项目根目录 {root} 内')
    return root, entry


def _read_file(path):
    if not path.is_file():
        raise OSError(f'不是普通文件：{path}')
    return path.read_bytes()


def _read_module(options):
    from amoeba_language import read_module
    from amoeba_sdk.reading import Enter, Leave

    source = str(options.source)
    report = {'action': 'read', 'source': source, 'status': 'error', 'version': None,
              'diagnostics': [], 'pending': None, 'steps': []}
    try:
        inputs = {}
        if options.inputs is not None:
            inputs = json.loads(_read_file(options.inputs).decode('utf-8'), object_pairs_hook=_unique)
            if not isinstance(inputs, dict):
                raise ValueError('--inputs 需要 JSON 对象')
            # JSON escapes can introduce lone surrogates even in valid UTF-8 files.
            json.dumps(inputs, ensure_ascii=False, allow_nan=False).encode('utf-8')
        if options.root is None:
            reading = read_module(_read_file(options.source).decode('utf-8'), source, inputs=inputs)
        else:
            report['root'] = str(options.root)
            reading = read_project(options.source, options.root, inputs=inputs)
    except (OSError, ValueError, RecursionError) as exc:
        report.update(error='invalid_input', message=str(exc))
        status = 2
    else:
        report.update(version=reading.version, diagnostics=[asdict(d) for d in reading.diagnostics])
        if reading.pending is not None:
            report.update(status='pending', pending=asdict(reading.pending))
            status = 1
        elif reading.diagnostics:
            status = 2 if reading.diagnostics[0].code == 'invalid_syntax_input' else 1
        else:
            report['status'] = 'read'
            status = 0
        for step in reading.steps:
            item = {'kind': 'declaration', 'span': asdict(step.syntax.span), 'language': step.language,
                    'version': step.version, 'scopes': [asdict(s) for s in step.scopes],
                    'definitions': [asdict(s) for s in step.definitions]}
            if step.syntax.expansions:
                item['expansions'] = [asdict(e) for e in step.syntax.expansions]
            if isinstance(step.syntax.value, Enter):
                head = step.syntax.value
                item.update(kind='enter', rule='、'.join(c.name for c in (head, *head.components)),
                            environment=head.environment)
            elif isinstance(step.syntax.value, Leave):
                item['kind'] = 'leave'
            report['steps'].append(item)
    output = json.dumps(report, ensure_ascii=False) if options.json else _reading_text(report)
    print(output.encode('utf-8', 'backslashreplace').decode('utf-8'))
    return status


def _reading_text(report):
    def position(span):
        return f"{span['source']}:[{span['start']},{span['end']})"

    state = {'read': '已读完', 'pending': '等待读法', 'error': '读入失败'}[report['status']]
    scope = '含显式导入' if 'root' in report else '仅此文件，未加载导入'
    lines = [f"{state}：{report['source']}（{scope}，未检查、未运行程序）"]
    if 'message' in report:
        lines.append(report['message'])
    for step in report['steps']:
        kind = {'declaration': '声明', 'enter': '启用', 'leave': '退出'}[step['kind']]
        if step.get('environment'):
            kind = '切换语义环境：'
        line = f"{position(step['span'])} 读法：{step['language']}，{kind}{step.get('rule', '')}"
        if step['definitions']:
            line += '，引用定义：' + '、'.join(map(position, step['definitions']))
        lines.append(line)
        for use in step.get('expansions', ()):
            lines.append(f"  调用 {position(use['call'])}，块 {position(use['block'])} 展开为 "
                         f"{use['operation']}()，规则 {position(use['rule'])}")
    for d in report['diagnostics']:
        lines.append(f"{position(d['span'])} [{d['code']}] {d['message']}")
    if report['pending']:
        lines.append(f"后文未读：{position(report['pending'])}")
    return '\n'.join(lines)


def _resolve_import(path, item, root):
    if not item.path.startswith(('./', '../')):
        raise ValueError('请用 ./ 或 ../ 开头的相对路径')
    resolved = (path.parent / item.path).resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise ValueError(f'路径超出项目根目录 {root}')
    return resolved


def read_project(source: Path, root: Path, *, inputs=None):
    """Read a scoped entry and its factory imports from the same file images, without initializing them."""
    from functools import cache

    from amoeba_language import read_module

    root, entry = _boundary(source, root)
    read = cache(_read_file)

    @cache
    def target(path, item):
        return _resolve_import(path, item, root)

    def resolve(path, item):
        resolved = target(path, item)
        return str(source if resolved == entry else resolved)

    def dependency(path, imp):
        resolved = target(path, imp)
        if resolved == entry:
            raise ValueError('读法不能通过导入重新读取尚未读完的入口')
        return str(resolved)

    @cache
    def index(path):
        text = read(Path(path)).decode('utf-8')
        return text, index_source(text, path)

    def can_shadow(item):
        owner = entry if item.span.source == str(source) else Path(item.span.source)
        try:
            path = dependency(owner, item)
            text, (starts, imports, errors) = index(path)
        except (OSError, ValueError, RuntimeError):
            # Keep the reference so the normal loader reports the import failure.
            return False
        name = item.name.name
        positions = starts.get(name, ())
        if errors or len(positions) != 1 or any(i.name.name == name for i in imports):
            return False
        header = read_header(text, path, positions[0])
        declaration = header.function or header.effect or header.type_alias
        return not header.diagnostics and declaration is not None and not declaration.private

    def load_rule(item, member):
        path = Path(dependency(entry, item))
        lookups = []
        program, errors, texts = _read_program(path, path, member, read, dependency, lookups=lookups,
                                               can_shadow=can_shadow)
        # A failed lookup can involve several imports, none of which has a winning binding.
        for lookup in lookups:
            candidates = lookup['candidates']
            if len(candidates) > 1:
                sites = '、'.join(f"{lookup['source']}:{c['start']}" + (f" ({c['path']})" if 'path' in c else '')
                                 for c in candidates)
                message = f"{lookup['name']} 有多个定义：{sites}"
                return program, (Diagnostic(item.span, 'ambiguous_syntax', message),), texts
        return program, errors, texts

    reading = read_module(read(entry).decode('utf-8'), str(source), inputs=inputs, load_rule=load_rule,
                          can_shadow=can_shadow)
    if reading.diagnostics or not reading.program.imports:
        return reading
    program, errors, texts = _read_program(source, entry, None, read, resolve, prepared=reading.program)
    basis = (reading.version, sorted(texts.items()), [i.target for i in program.imports])
    version = sha256(json.dumps(basis).encode()).hexdigest()
    return replace(reading, program=program, diagnostics=errors, version=version)


def _load(source, root, selected=None, *, initialize=False, externals=()):
    root, entry = _boundary(source, root)

    def resolve(path, item):
        target = _resolve_import(path, item, root)
        if target == entry:
            return str(source)
        return str(target) if source.is_absolute() else relpath(target)

    return _read_program(source, entry, selected, _read_file, resolve, initialize=initialize, externals=externals)


def _read_program(source, entry, selected, read, resolve, *, lookups=None, direct=False, initialize=False,
                  externals=(), prepared=None, can_shadow=None):
    texts = {str(source): read(entry).decode('utf-8')}
    functions, imports, effects, errors, type_aliases, variables = [], [], [], [], [], []
    referenced = set()
    indexes = {}
    targets = {}
    pending = [(str(source), selected, 'entry')]
    visited = set()

    def record(name, symbol, scope, declarations, statements=()):
        if lookups is None:
            return
        candidates = [dict(kind='declaration', start=start) for start in declarations]
        candidates.extend(dict(kind='alias' if item.qualified else 'import', start=item.span.start,
                               name=item.name.name, path=item.path, target=targets.get(item))
                          for item in statements)
        lookups.append(dict(source=name, name=symbol, scope=scope, candidates=candidates))

    def load_import(path, item):
        if item in targets:
            return targets[item]
        try:
            target = resolve(path, item)
            if target not in texts:
                texts[target] = read(Path(target)).decode('utf-8')
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(Diagnostic(item.span, 'import_error', f'{item.path}：{exc}'))
            targets[item] = None
            return None
        imports.append(replace(item, target=target))
        targets[item] = target
        return target

    for name, symbol, scope in pending:
        if (name, symbol) in visited:
            continue
        visited.add((name, symbol))
        path = entry if name == str(source) else Path(name)
        if symbol is None:
            if prepared is not None and name == str(source):
                module, diagnostics = prepared, ()
            else:
                module, diagnostics = parse(texts[name], name)
            functions.extend(module.functions)
            effects.extend(module.effects)
            type_aliases.extend(module.type_aliases)
            variables.extend(module.variables)
            errors.extend(diagnostics)
            for item in module.imports:
                target = load_import(path, item)
                if target is not None:
                    pending.append((target, None, None))
            continue

        if name not in indexes:
            declarations = []
            starts, statements, diagnostics = index_source(texts[name], name, variables=declarations)
            errors.extend(diagnostics)
            by_name = {}
            for item in statements:
                by_name.setdefault(item.name.name, []).append(item)
            file_names = {v.name for v in declarations} | {i.name.name for i in statements if not i.qualified}
            modules = {i.name.name for i in statements if i.qualified}
            indexes[name] = starts, by_name, file_names, modules
            if initialize:
                # Importing a file runs its initializers even when no imported name is used.
                for item in statements:
                    target = load_import(path, item)
                    if target is not None:
                        pending.append((target, '', None))
                pending.extend((name, var.name, None) for var in declarations)
        if not symbol:
            continue
        starts, by_name, file_names, modules = indexes[name]
        discovery = {'file_names': file_names, 'modules': modules, 'externals': externals}
        declarations = starts.get(symbol, ())
        if scope:
            record(name, symbol, scope, declarations, by_name.get(symbol, ()) if declarations else ())
        header_only = direct and (scope != 'entry' or len(declarations) != 1)
        reader = read_header if header_only else read_fragment
        for start in declarations:
            fragment = reader(texts[name], name, start)
            errors.extend(fragment.diagnostics)
            if fragment.variable is not None:
                variables.append(fragment.variable)
                references = () if direct else global_references(fragment.variable, **discovery)
            elif fragment.type_alias is not None:
                type_aliases.append(fragment.type_alias)
                references = ()
            elif fragment.effect is not None:
                effects.append(fragment.effect)
                references = ()
            elif fragment.function is not None:
                fn = fragment.function
                functions.append(fn)
                if header_only:
                    references = ()
                elif direct:
                    sites = analyze(Program((fn,)), Environment('discovery')).calls
                    references = dict.fromkeys(site.call.name for site in sites
                                                if site.owner is fn and not site.dynamic)
                elif can_shadow is not None:
                    from amoeba_language import rule_references

                    references = rule_references(fn, by_name, can_shadow, file_names=file_names,
                                                 modules=modules, declarations=starts)
                else:
                    references = global_references(fn, **discovery)
            else:
                continue
            types = tuple(t.name for t in type_references(fragment.type_alias or fragment.function))
            # Qualified calls can only use a file alias, never an unrelated bare name.
            for is_reference, ref in enumerate((symbol, *references, *types)):
                head, dot, member = ref.partition('.')
                candidates = by_name.get(head, ())
                search = 'alias' if dot else 'global'
                if dot and not any(item.qualified for item in candidates):
                    record(name, ref, search, ())
                    continue
                if candidates and (head in starts or len(candidates) > 1):
                    if is_reference:
                        record(name, ref, search, starts.get(head, ()), candidates)
                    conflict = candidates[0 if head in starts else 1]
                    error = Diagnostic(conflict.name.span, 'duplicate_definition', head)
                    if error not in errors:
                        errors.append(error)
                    continue
                if head != symbol and head in starts:
                    pending.append((name, head, None))
                for item in candidates:
                    if item.qualified != bool(dot):
                        continue
                    referenced.add(item.span)
                    target = load_import(path, item)
                    if target is not None:
                        pending.append((target, member if dot else head, 'member' if dot else 'import'))
                if is_reference and lookups is not None:
                    record(name, ref, search, starts.get(head, ()),
                           (item for item in candidates if item.qualified == bool(dot)))
    startup = ()
    if initialize and selected is not None:
        startup = tuple(i for i in imports if i.span not in referenced)
        imports = [i for i in imports if i.span in referenced]
        for item in startup:
            if not item.qualified:
                matches = indexes[item.target][0].get(item.name.name, ())
                if len(matches) != 1:
                    code = 'duplicate_definition' if matches else 'unresolved_import'
                    errors.append(Diagnostic(item.name.span, code, item.name.name))
                elif item.target != item.span.source:
                    header = read_header(texts[item.target], item.target, matches[0])
                    errors.extend(header.diagnostics)
                    decl = header.function or header.variable or header.effect or header.type_alias
                    if decl is not None and decl.private:
                        errors.append(Diagnostic(item.name.span, 'private_name', item.name.name))
    program = Program(tuple(functions), tuple(imports), str(source), tuple(effects), type_aliases=tuple(type_aliases),
                      variables=tuple(variables), initialization_only=startup)
    return program, tuple(errors), texts


def _run(options, report):
    scope = getattr(options, 'scope', 'selected_entry')
    if options.action == 'check':
        report['scope'] = scope
    selected = options.entry if scope == 'entry' or options.action == 'simulate' else None
    program, errors, texts = _load(options.source, options.root, selected, initialize=options.action == 'simulate',
                                   externals=options.external)
    raw = texts[program.root].encode('utf-8')
    fields = frozenset([options.timeout_field]) if options.timeout_field else frozenset()
    settings = [sorted(set(options.external)), options.timeout_field]
    all_imports = (*program.imports, *program.initialization_only)
    if all_imports:
        settings.append([(name, sha256(text.encode()).hexdigest()) for name, text in texts.items()
                         if name != program.root])
        settings.append([item.target for item in all_imports])
    snapshot = sha256(json.dumps(settings).encode() + b'\0' + raw).hexdigest()
    report.update(snapshot=snapshot, source=str(options.source), entry=options.entry,
                  source_sha256=sha256(raw).hexdigest(), host=platform.python_version(),
                  scope=scope)
    env = Environment(snapshot, frozenset(options.external), fields)
    info = analyze(program, env)
    project = bool(all_imports) or any(d.code == 'import_error' for d in errors)
    show_source = project or options.action == 'check'

    line_starts = {name: [0, *(m.end() for m in re.finditer(r'\r\n|[\r\n]', text))]
                   for name, text in texts.items()}

    def location(span, *, include_source=show_source):
        starts = line_starts[span.source]
        line = bisect_right(starts, span.start)
        result = dict(start=span.start, end=span.end, line=line,
                      column=span.start - starts[line - 1] + 1)
        if include_source:
            result['source'] = span.source
        return result

    def annotation(expr):
        span = expr.span
        return {'text': texts[span.source][span.start:span.end], **location(span, include_source=True)}

    def returns(body):
        for statement in body:
            if isinstance(statement, Return):
                yield location(statement.span, include_source=True)
            elif isinstance(statement, (If, While, For)):
                yield from returns(statement.body)

    def diagnostic(d):
        return dict(code=d.code, message=d.message, **location(d.span))

    def hole(site):
        span = site.span
        return dict(code=site.code, function=site.function, effects=site.effects,
                    spelling=texts[span.source][span.start:span.end], **location(span))

    report['possible_effects'] = [
        dict(operation=site.call.name, caller=site.caller,
             signature='unchecked' if site.effect.params is None else 'declared',
             keys=[key.name for key in site.call.keys], **location(site.call.span, include_source=True))
        for site in info.calls if site.effect is not None
    ]
    report['real_observation'] = 'not_observed'
    if program.variables:
        report['variables'] = [{'name': v.name, 'definition': location(v.span),
                                'uses': [location(span) for span in info.uses_of(v.span)]} for v in program.variables]
    if options.action == 'check':
        if scope == 'entry':
            report['effect_scope'] = ('仅列出入口已展开的静态依赖中的效应；未展开的文件初值和导入初始化'
                                      '的效应未知，需要时请用 --scope all 检查。')
        signatures = [{'function': fn.name, 'definition': location(fn.span),
                       'parameters': {p.name: annotation(t) for p, t in zip(fn.params, fn.param_types) if t},
                       'normal_result': annotation(fn.result_type) if fn.result_type else None,
                       'return_sites': list(returns(fn.body)), 'status': 'declared'}
                      for fn in program.annotated_functions()]
        if signatures:
            report['signatures'] = signatures
        if program.type_aliases:
            report['type_aliases'] = [{'name': alias.name.name, 'definition': annotation(alias.value)}
                                      for alias in program.type_aliases]
            report['type_bindings'] = [{'reference': annotation(ref), 'definition': location(alias.name.span)}
                                       for ref, alias in info.type_bindings]
        if info.holes:
            report.update(status='incomplete', holes=[hole(site) for site in info.holes],
                          call_sites=[dict(caller=s.caller, name=s.call.name, call=location(s.call.span),
                                           target=location(s.target.span) if s.target else None)
                                      for s in info.calls],
                          next_step='补全所列定义后重新检查；结构通过不代表行为已验证')
        report['sources'] = list(texts)
        if info.program.effects:
            report['declared_effects'] = [dict(name=e.name, params=[p.name for p in e.params],
                                               **location(e.span)) for e in info.program.effects]
        report['checked'] = [dict(name=fn.name, **location(fn.span)) for fn in program.functions]
        dynamic = [dict(name=site.call.name, **location(site.call.span)) for site in info.calls if site.dynamic]
        if dynamic:
            report['deferred_calls'] = dynamic
    if options.action == 'check' and info.deferred_fields:
        report['deferred_fields'] = [dict(name=field.name, **location(field.span))
                                     for field in info.deferred_fields]
    if options.action == 'check' and project:
        if options.json:
            report['bindings'] = [dict(reference=location(ref), definition=location(target))
                                  for ref, target in info.bindings]
        else:
            names = {node.span: node.name for site in info.calls for node in (site.call, *site.call.keys)}
            report['links'] = [(names[ref], location(ref), location(target))
                               for ref, target in info.bindings if ref.source != target.source and ref in names]
    if options.action == 'simulate':
        report.update(completed=0, events=[], counted='completed_calls')
    report['diagnostics'] = [diagnostic(d) for d in errors + info.diagnostics]
    try:
        entry = info.definition(options.entry)
    except LookupError:
        if not report['diagnostics']:
            report['error'] = 'unknown_entry'
        return 1
    if options.action == 'check':
        report['effect_paths'] = [
            dict(reason=p.reason, operation=p.effect.name if p.effect else None,
                 calls=[dict(caller=s.caller, name=s.call.name, **location(s.call.span)) for s in p.calls],
                 **location(p.span)) for p in effect_paths(info, options.entry)
        ]
    if report['diagnostics']:
        return 1
    if not options.json:
        report.update(params=[p.name for p in entry.params], entry_location=location(entry.span),
                      functions=len(program.functions), calls=len(info.calls))
    if options.action == 'check':
        return 0
    if options.action == 'simulate':
        try:
            data = _scenario(options.scenario)
        except ValueError as exc:
            report.update(error='invalid_scenario', message=str(exc))
            return 2
        report['input_sha256'] = sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
        run = simulate(info, options.entry, **data)
        if run.accesses:
            report['accesses'] = [{'kind': a.kind, 'location': location(a.span),
                                   'definition': location(a.definition) if a.definition else None,
                                   'field_path': a.field_path,
                                   'writer': location(a.writer) if a.writer else None} for a in run.accesses]
        if run.contracts:
            report['contracts'] = [{'function': c.function, 'phase': c.phase, 'passed': c.passed,
                                    'annotation': annotation(c.annotation),
                                    'path': [location(s, include_source=True) for s in c.path]}
                                   for c in run.contracts]
        report.update(inputs=data, result=run.result, completed=len(run.events), remaining=run.remaining,
                      events=[dict(operation=e.name, args=e.args, response=e.response,
                                   keys=[k.name for k in e.keys],
                                   key_locations=[location(k.span) for k in e.keys],
                                   argument_locations=[location(s) for s in e.argument_spans],
                                   **location(e.span)) for e in run.events])
        if run.pending:
            pending = hole(run.pending)
            if request := run.request:
                pending.update(caller=request.site.caller, call=location(request.site.call.span),
                               arguments=dict(request.arguments), unobserved=request.unobserved)
            report.update(status='pending', pending=pending,
                          next_step='补全定义后重新运行；本次模拟没有最终结果')
            return 1
        if run.error:
            report.update(error=run.error.code, next_request=run.next_request,
                          diagnostics=[diagnostic(run.error)])
            return 1
        return 0

    from amoeba_tools import TARGETS

    report.update(target=options.target, target_tool='not_invoked')
    try:
        backend = import_module(TARGETS[options.target])
    except ModuleNotFoundError as exc:
        report.update(error='missing_component', message=exc.name)
        return 2
    try:
        flags = {'reachable': True} if options.reachable else {}
        artifact = backend.generate(info, options.entry, **flags)
    except Unsupported as exc:
        report.update(error='unsupported', message=str(exc))
        if project:
            report['diagnostics'] = [diagnostic(Diagnostic(exc.span, 'unsupported', str(exc)))]
        else:
            report.update(location(exc.span))
        return 1
    try:
        report['generator_version'] = metadata.version(TARGETS[options.target])
    except metadata.PackageNotFoundError:
        report['generator_version'] = 'source:' + sha256(Path(backend.__file__).read_bytes()).hexdigest()
    payload = artifact.text.encode('utf-8')
    with options.out.open('xb') as output:
        output.write(payload)
    if not options.json:
        report['lines'] = len(artifact.text.splitlines())
    report.update(output=str(options.out), output_sha256=sha256(payload).hexdigest(),
                  relation='generation_source', unit='unicode-codepoints', counted=artifact.counted,
                  origins=[dict(output_line=line, **location(span))
                           for line, span in artifact.origins])
    return 0


_HINTS = {
    'named_argument_required': '调用参数请写成 key=value（参数名=值）',
    'duplicate_argument': '请去掉重复的参数：{}',
    'unknown_argument': '请核对参数名：{}',
    'missing_argument': '请用 key=value 补上参数：{}',
    'arity_mismatch': '请核对入口或调用的参数个数',
    'duplicate_definition': '请去掉重复的定义：{}',
    'duplicate_parameter': '请去掉重复的形参：{}',
    'duplicate_field': '请去掉重复的记录字段：{}',
    'reserved_receiver': 'this 指向当前实例，不能重新绑定；请用 this.字段 访问或修改实例字段',
    'readonly': '对象已冻结，不能修改字段；用 clone b = a 创建可写副本',
    'cyclic_observation': '结果含循环引用，请选择要观察的字段',
    'uninitialized_capture': '请在捕获的名字绑定后再使用这个操作：{}',
    'unresolved_import': '请核对导入文件中的定义：{}',
    'not_callable': '此名称不可调用：{}',
    'unresolved_name': '使用前请先定义：{}',
    'unresolved_call': '请定义 {}，若为外部调用请用 effect 声明签名或用 --external 仅声明名称',
    'conflicting_effect': '外部操作的声明与独立签名不符：{}',
    'unsupported_effect_reference': '请直接调用外部操作 {}，不能把声明当作函数值',
    'unresolved_field': '请核对记录字段名或 --timeout-field：{}',
    'syntax_error': '请检查此处的语法和括号是否完整',
    'unsupported_string': '已读入字符串原文，当前只支持排印，不支持字符串求值或生成',
    'integer_too_long': '请缩短整数的位数',
    'unknown_type': '找不到类型 {}，请检查类型定义及显式导入',
    'cyclic_type': '类型别名循环：{}',
    'parameter_type': '{} 的入口实参不满足标注',
    'return_type': '{} 的正常返回值不满足标注',
    'supplement_type': '{} 的临时补值不满足标注',
    'expected_nat': '请使用非负整数',
    'expected_bool': '请使用布尔值',
    'expected_sequence': 'for 需要可遍历的序列',
    'underflow': '请检查减法，结果不能为负数',
    'missing_return': '请补上 return 语句',
    'step_limit': '模拟步数已达上限，请检查循环条件',
    'recursion_limit': '递归过深，请检查终止条件',
    'unsupported_field': '请核对该值是否为外部响应，以及 --timeout-field 是否正确',
    'responses_exhausted': '第 {next_request} 次调用缺少响应，请在场景的 responses 中补充响应',
    'unknown_entry': '请检查源码中是否定义了 --entry 指定的入口',
    'invalid_scenario': '请检查场景 JSON：只允许 args（整数或布尔值数组）和 responses（响应码数组）',
    'input_output': '请检查文件路径和读写权限：{}',
    'missing_component': '请安装生成组件：{}',
    'unsupported': '目标不支持此写法：{}',
}


def _value(value):
    if isinstance(value, list):
        return '[' + ', '.join(map(_value, value)) + ']'
    if isinstance(value, dict):
        return '{' + ', '.join(f'{key}={_value(item)}' for key, item in value.items()) + '}'
    if isinstance(value, str):
        return {'T': 'timeout', 'S': 'success', 'D': 'denied'}.get(value, value)
    return json.dumps(value)


def _call(name, keys, values):
    if len(keys) == len(values):
        args = (f'{k}={_value(v)}' for k, v in zip(keys, values))
    else:
        args = keys
    return f"{name}({', '.join(args)})"


def _human(options, report, status):
    def position(item):
        return f"{item.get('source', options.source)}:{item['line']}:{item['column']}"

    entry = options.entry
    if 'params' in report:
        entry = _call(entry, report['params'], report.get('inputs', {}).get('args', []))
        entry += f"（{position(report['entry_location'])}）"
    if options.action == 'check':
        scope = '入口及其依赖' if options.scope == 'entry' else '全部显式源码'
    if report.get('pending'):
        site = report['pending']
        lines = [f'模拟未决：{entry}']
        if 'call' in site:
            args = [f'{k}={_value(v)}' for k, v in site['arguments'].items()]
            args.extend(f'{k}=（未记录输入快照）' for k in site['unobserved'])
            lines.append(f"{position(site['call'])} {site['caller']} 等待 "
                         f"{site['function']}({', '.join(args)}) 的返回值")
        lines.append(f"{position(site)} {site['function']} 留有 {site['spelling']}，{report['next_step']}")
    elif status:
        action = {'check': '检查', 'simulate': '模拟', 'generate': '生成'}[options.action]
        lines = [f'{action}失败：{entry}']
        if options.action == 'check':
            lines.append(f'范围：{scope}')
    elif options.action == 'check':
        verdict = '结构检查通过，未验证行为' if report.get('holes') or report.get('signatures') else '检查通过'
        lines = [f'{verdict}：{entry}', f"范围：{scope}，{len(report['sources'])} 个文件，"
                 f"{report['functions']} 个函数，{report['calls']} 处调用"]
        for effect in report.get('declared_effects', ()):
            lines.append(f"  外部声明：{effect['name']}({', '.join(effect['params'])})（{position(effect)}）")
        for name, ref, target in report.get('links', ()):
            lines.append(f'  {name}：{position(ref)} → {position(target)}')
        for call in report.get('deferred_calls', ()):
            lines.append(f"  操作 {call['name']} 的目标待调用时核对（{position(call)}）")
        for field in report.get('deferred_fields', ()):
            lines.append(f"  字段 {field['name']} 待实际访问时核对（{position(field)}）")
    elif options.action == 'generate':
        lines = [f"已生成 {options.target}：{report['output']}（{report['lines']} 行，未运行目标工具）",
                 f'入口：{entry}']
    else:
        lines = [f"模拟结果：{_value(report['result'])}，入口：{entry}"]

    for var in report.get('variables', ()):
        lines.append(f"  文件变量 {var['name']}：{position(var['definition'])}，{len(var['uses'])} 处静态引用")
    for access in report.get('accesses', ()):
        action = {'initialize': '初始化', 'read': '读', 'write': '写', 'field_read': '读字段',
                  'uninitialized': '尚未初始化'}[access['kind']]
        field = ''.join(f'[{k}]' if type(k) is int else f'.{k}' for k in access['field_path'])
        writer = (f"，写入于 {position(access['writer'])}" if access['kind'] in ('read', 'field_read') else '')
        lines.append(f"  {action}{field} {position(access['location'])}{writer}")
    for signature in report.get('signatures', ()):
        params = [f"{k}: {t['text']}" for k, t in signature['parameters'].items()]
        if result := signature['normal_result']:
            params.append(f"正常返回: {result['text']}")
        lines.append(f"  {signature['function']} 声明：{'，'.join(params)}；实际路径待核")
    for check in report.get('contracts', ()):
        phase = {'parameter': '入口', 'return': '正常返回', 'supplement': '临时补值'}[check['phase']]
        state = '符合' if check['passed'] else '不符合'
        path = ' → '.join(position(p) for p in check['path'])
        lines.append(f"  本次 {check['function']} {phase}{state} {check['annotation']['text']}（{path}）")
    if 'effect_scope' in report:
        lines.append(report['effect_scope'])
    if effects := report.get('possible_effects'):
        operations = '、'.join(dict.fromkeys(e['operation'] for e in effects))
        lines.append(f'检查范围内的外部调用点：{operations}；未观察真实调用')
        unchecked = dict.fromkeys(e['operation'] for e in effects if e['signature'] == 'unchecked')
        if unchecked:
            lines.append(f"仅声明名称，签名未核：{'、'.join(unchecked)}")
    reasons = {'external_call': '静态可能调用', 'explicit_hole': '效应未知，省略实现',
               'dynamic_call': '效应未知，动态目标', 'unresolved_call': '效应未知，未解析调用'}
    for path in report.get('effect_paths', ()):
        route = ' → '.join([options.entry, *(step['name'] for step in path['calls'])])
        lines.append(f"  {reasons[path['reason']]}：{route}（{position(path)}）")
    for call in report.get('call_sites', ()):
        if call['target']:
            lines.append(f"  {call['caller']} 调用 {call['name']}（{position(call['call'])}）")
    for site in report.get('holes', ()):
        lines.append(f"  实现未完成：{site['function']} 留有 {site['spelling']}，效应未知（{position(site)}）")
    if report.get('holes'):
        lines.append(report['next_step'])
    diagnostics = report.get('diagnostics', [])
    if status and not diagnostics and not report.get('pending'):
        diagnostics = [report]
    for d in diagnostics:
        code = d.get('code') or d['error']
        where = options.scenario if code == 'invalid_scenario' else options.source
        if 'line' in d:
            where = position(d)
        hint = _HINTS.get(code, '{}').format(d.get('message'), next_request=report.get('next_request'))
        lines.append(f'{where} [{code}] {hint}')
    if 'completed' in report:
        lines.append(f"已完成 {report['completed']} 次外部调用")
        for i, event in enumerate(report['events'], 1):
            call = _call(event['operation'], event['keys'], event['args'])
            lines.append(f"  {i}. {call} → {_value(event['response'])}（{position(event)}）")
        if 'remaining' in report:
            remaining = report['remaining']
            lines.append(f"剩余响应（{len(remaining)}）：{', '.join(map(_value, remaining)) or '无'}")
    return '\n'.join(lines)


def command(options):
    if options.format is not None:
        from amoeba_format import command
        return command(options)
    if options.action == 'read':
        return _read_module(options)
    if options.action == 'assess':
        from amoeba_assess import command
        return command(options)
    if options.action == 'preview':
        from amoeba_evidence import preview
        return preview(options)
    if options.action == 'inspect':
        from amoeba_evidence import command
        return command(options)
    if options.action == 'replay':
        from amoeba_replay import command
        return command(options)
    report = {'action': options.action}
    try:
        status = _run(options, report)
    except (OSError, UnicodeError) as exc:
        report.update(error='input_output', message=str(exc))
        status = 2
    if status and not report.get('pending'):
        report['status'] = 'error'
        if report.get('holes'):
            report['next_step'] = '先修正结构错误，再补全留空的定义'
    print(json.dumps(report, ensure_ascii=False) if options.json else _human(options, report, status))
    return status


def main():
    from amoeba_tools import main
    return main(factory=command)


if __name__ == '__main__':
    raise SystemExit(main())
