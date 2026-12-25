"""Run: python tests/inventory/check_inventory.py WHEEL_DIRECTORY

Exit 1: paths match, models still missing. Exit 2: inventory or input error.
This seed records examples, not evidence that a model ran.
"""

import argparse
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile, ZipFile


@dataclass(frozen=True)
class Module:
    source: str
    entries: str
    examples: tuple[str, ...]
    model_gap: str


# Independent inputs and expectations shared by both modules.
QUERY = ('tests/consumer/test_sdk.py::Consumer::test_query_program_without_running_it: '
         '入口 -> 下一步 -> 读取(2): only 下一步 directly reads; removing 读取 '
         'gives unresolved_call at demo.al[11:25].')
NESTED = ('tests/consumer/test_sdk.py::Consumer::test_two_calls_do_not_collapse_to_one_edge: '
          '测量(测量()): preserve both call sites m[0:3] and m[4:8].')

# (wheel distribution, archive member) -> first-party production source
MODULES = {
    ('amoeba_core', 'amoeba_core/__init__.py'): Module(
        'packages/core/amoeba_core/__init__.py',
        'amoeba_core.analyze, amoeba_core.effect_paths',
        (QUERY, NESTED, 'tests/consumer/test_effect_paths.py: recursion propagates a call and a hole.'),
        'Resolve definitions, visit nested calls and diagnose duplicate or missing names.',
    ),
    ('amoeba_core', 'amoeba_core/inquiry.py'): Module(
        'packages/core/amoeba_core/inquiry.py', 'amoeba_core.inquire, check_positive, Inquiry.against',
        ('tests/consumer/test_inquiry.py: explicit input yields S; changing the environment '
         'invalidates that observation without executing the new program.',
         'tests/integration/test_positive.py: remove the assumption to lose the lower bound.',),
        'Separate an unanswered question, an observation and obsolete evidence.',
    ),
    ('amoeba_core', 'amoeba_core/contracts.py'): Module(
        'packages/core/amoeba_core/contracts.py', 'amoeba_core.type_references, bind_types, accepts',
        ('tests/consumer/test_types.py: resolve a file alias without executing it; reject a cycle.',),
        'Model explicit type lookup, required fields and the entry and return boundaries.',
    ),
    ('amoeba_core', 'amoeba_core/flow.py'): Module(
        'packages/core/amoeba_core/flow.py', 'amoeba_core.flow.program_flow',
        ('tests/integration/test_flow.py: match returns across entries, recursion and unknown boundaries.',),
        'Match returns to calls and preserve unknown boundaries through recursion.',
    ),
    ('amoeba_core', 'amoeba_core/dataflow.py'): Module(
        'packages/core/amoeba_core/dataflow.py', 'amoeba_core.dataflow.data_flow',
        ('tests/integration/test_dataflow.py: track actual arguments, returns and unknown writes.',),
        'Follow values across calls and returns without assuming the effects of unknown writes.',
    ),
    ('amoeba_core', 'amoeba_core/boundaries.py'): Module(
        'packages/core/amoeba_core/boundaries.py', 'amoeba_core.boundaries.boundaries',
        ('tests/integration/test_boundaries.py: challenge single-user regions with a second user or shared writes.',),
        'Model exclusive use and shared state before treating a region as separable.',
    ),
    ('amoeba_core', 'amoeba_core/histories.py'): Module(
        'packages/core/amoeba_core/histories.py', 'amoeba_core.histories.separate',
        ('tests/consumer/test_histories.py: compare final replies before and after one deletion.',
         'tests/integration/test_partition.py: distinguish a delayed read from a shared write.'),
        'Model bounded reply groups without inferring ownership of the state.',
    ),
    ('amoeba_core', 'amoeba_core/messages.py'): Module(
        'packages/core/amoeba_core/messages.py', 'amoeba_core.messages.factor, replay',
        ('tests/consumer/test_messages.py: replay outputs from messages on a binary tree.',
         'tests/integration/test_partition.py: recompute minimum widths and ties for different consumers.'),
        'Model row labels and tied minimum-cost trees on a complete finite product.',
    ),
    ('amoeba_core', 'amoeba_core/discovery.py'): Module(
        'packages/core/amoeba_core/discovery.py', 'amoeba_core.discovery.discover, compare_runs',
        ('tests/integration/test_discovery.py: compare under a fixed key mapping and reject an extra audit event.',),
        'Model bounded agreement on returns, failures, ordered events and remaining responses, not equivalence.',
    ),
    ('amoeba_core', 'amoeba_core/protocol.py'): Module(
        'packages/core/amoeba_core/protocol.py', 'amoeba_core.protocol.protocol_graph, simulated_protocol',
        ('tests/integration/test_protocol.py: distinguish possible prefixes from simulated prefixes.',),
        'Separate possible protocol behavior from the prefix reached in simulation.',
    ),
    ('amoeba_core', 'amoeba_core/assembly.py'): Module(
        'packages/core/amoeba_core/assembly.py', 'amoeba_core.assembly.assembly_graph',
        ('tests/integration/test_assembly.py: distinguish shared instances from unknown resources.',),
        'Track instance sharing without assuming resource identity.',
    ),
    ('amoeba_core', 'amoeba_core/selection.py'): Module(
        'packages/core/amoeba_core/selection.py', 'amoeba_core.selection.project, control_view',
        ('tests/consumer/test_selection.py: filter hand-built graph edges and retain directional references.',
         'tests/integration/test_selection.py: select only 日报 without expanding 月报 and preserve black-box boundaries.'),
        'Model selective expansion and black-box boundaries in the control view.',
    ),
    ('amoeba_core', 'amoeba_core/pagination.py'): Module(
        'packages/core/amoeba_core/pagination.py', 'amoeba_core.pagination.Page, paginate, reassemble',
        ('tests/consumer/test_pagination.py: respect page budgets under high fan-out and preserve parallel edges.',
         'tests/consumer/test_reassembly.py: reconstruct cross-page cycles and reject damaged or mixed pages.'),
        'Model graph partitioning without losing edges across pages.',
    ),
    ('amoeba_core', 'amoeba_core/structure.py'): Module(
        'packages/core/amoeba_core/structure.py', 'amoeba_core.structure.Query, Certificate, prove',
        ('tests/consumer/test_structure.py: check paths, closure, cycles or topological order, mandatory vertices and reverse impact.',),
        'Produce certificates for structural queries on a graph.',
    ),
    ('amoeba_core', 'amoeba_core/verify_structure.py'): Module(
        'packages/core/amoeba_core/verify_structure.py', 'amoeba_core.verify_structure.verify',
        ('tests/consumer/test_verify_structure.py: reject partial graphs and forged certificates.',),
        'Verify structural certificates against the complete original graph.',
    ),
    ('amoeba_core', 'amoeba_core/quotation.py'): Module(
        'packages/core/amoeba_core/quotation.py', 'amoeba_core.quotation.quote',
        ('tests/consumer/test_quotation.py: distinguish a bound definition from its use sites without execution.',),
        'Model source identities, syntax containment and references to declarations.',
    ),
    ('amoeba_core', 'amoeba_core/program.al'): Module(
        'packages/core/amoeba_core/program.al', '读入, 查名, 使用处, 引用, 组合, 替换',
        ('tests/integration/test_program_example.py: look up the order query twice and compose a changed condition.',),
        'Model selection and ordered composition of versioned source fragments.',
    ),
    ('amoeba_core', 'amoeba_core/graph.al'): Module(
        'packages/core/amoeba_core/graph.al', 'Amoeba graph library, 查依赖, 查中介',
        ('tests/integration/test_graph_analysis.py: analyze the graph library.',
         'tests/integration/test_architecture.py: detect direct and indirect bypasses of required mediators.'),
        'Independently exercise and review the library against expected graph results.',
    ),
    ('amoeba_core', 'amoeba_core/simulation.py'): Module(
        'packages/core/amoeba_core/simulation.py', 'amoeba_core.simulate',
        ('self/response_cursor.al and self/response_cursor.json: model and implementation regions for R1 and R5.',
         'tests/integration/test_cursor_model.py: trace the actual cursor, overcount R5 and restore.',
         'tests/integration/test_simulation.py: R5 completes once, waits for request 2.',
         'tests/integration/test_graph_values.py: graph arguments and 接上.'),
        'Only the response cursor is bound; cover short circuit, arithmetic and the other simulation paths.',
    ),
    ('amoeba_tools', 'amoeba_tools/recheck.py'): Module(
        'packages/tools/amoeba_tools/recheck.py', 'amoeba_tools.recheck.Rechecks.compute, revoke',
        ('tests/integration/test_incremental.py: disable reuse after a disagreement with a cold result.',
         'tests/toolchain/dialects/test_semantics.py: edit a guard and undo in the standalone installation.'),
        'Model deterministic keys, identity sharing, revocation and cold verification.',
    ),
    ('amoeba_tools', 'amoeba_tools/ls.py'): Module(
        'packages/tools/amoeba_tools/ls.py', 'amoeba_tools.ls.serve',
        ('tests/toolchain/dialects/editor.lua: Neovim compares the unsaved text with the CLI.',),
        'Model full-document synchronization, position conversion and versioned replies.',
    ),
    ('amoeba_tools', 'amoeba_tools/document.py'): Module(
        'packages/tools/amoeba_tools/document.py', 'amoeba_tools.document.Service.inspect, select, command',
        ('tests/toolchain/dialects/test_document_cli.py: check an unsaved rename without the factory frontend.',),
        'Model component selection, document versions, current diagnostics, completion and navigation.',
    ),
    ('amoeba_tools', 'amoeba_tools/__init__.py'): Module(
        'packages/tools/amoeba_tools/__init__.py', 'amoeba_tools.main',
        ('tests/integration/test_tools_entry.py: parse commands without implicitly loading a reader.',
         'tests/isolated.sh: run the installed command with and without the default distribution.'),
        'Model command selection and the unavailable default handler.',
    ),
    ('amoeba_cli', 'amoeba_cli.py'): Module(
        'packages/cli/amoeba_cli.py', 'amoeba_cli.main, command',
        ('tests/integration/test_cli.py: a scene cannot override the source budget.',),
        'Model input validation, statuses and target selection.',
    ),
    ('amoeba_cli', 'amoeba_language.py'): Module(
        'packages/cli/amoeba_language.py', 'amoeba_language.read_module, read_document',
        ('tests/integration/test_scoped_document.py: resolve one preferred spelling and restore the enclosing rules.',
         'tests/integration/test_language.py: select earlier rules without executing file initializers.',
         'tests/integration/test_block_transform.py: apply user transformations without running the block.',
         'tests/integration/test_language_rules.py: distinguish a rule override from a named language switch.',
         'tests/integration/test_language_cli.py: reopen with explicit inputs after a deferred read.'),
        'Model rule selection, scope and missing compile-time inputs.',
    ),
    ('amoeba_cli', 'amoeba_program.py'): Module(
        'packages/cli/amoeba_program.py', 'amoeba_program.preview, adopt',
        ('tests/integration/test_program.py: recheck source fragments and reject stale or altered drafts.',),
        'Model reconstruction of a proposed program, provenance and explicit adoption.',
    ),
    ('amoeba_cli', 'amoeba_trial.py'): Module(
        'packages/cli/amoeba_trial.py', 'amoeba_trial.Question, Edit, Case, trial',
        ('tests/integration/test_trials.py: check proposed edits against the original question.',
         'tests/integration/test_trial_examples.py: original upstream values 3 and 6 rule out both replacements; '
         'sharing prevents independent edits.'),
        'Model when upstream observations or shared use invalidate a proposed edit.',
    ),
    ('amoeba_cli', 'amoeba_graph_edit.py'): Module(
        'packages/cli/amoeba_graph_edit.py', 'amoeba_graph_edit.fold_bindings, preview, adopt',
        ('tests/integration/test_graph_edit.py: rederive reviewed edits from pinned source and reject conflicting budgets.',
         'tests/integration/test_report_budgets.py: check both report budgets against independent response expectations.'),
        'Model binding selection and adoption of reviewed source edits.',
    ),
    ('amoeba_cli', 'amoeba_pages.py'): Module(
        'packages/cli/amoeba_pages.py', 'amoeba_pages.Diagram, export',
        ('tests/integration/test_pages.py: check same-directory navigation and stable exports.',
         'tests/integration/test_comparisons.py: keep components disconnected and check cross-page comparison budgets.'),
        'Model stable page names and links between exported diagrams.',
    ),
    ('amoeba_cli', 'amoeba_format.py'): Module(
        'packages/cli/amoeba_format.py', 'amoeba_format.format_path, command',
        ('tests/integration/test_format.py: bad input and links do not change unrelated files.',),
        'Model selected paths, dialect-local formatting, reread and safe replacement.',
    ),
    ('amoeba_cli', 'amoeba_recheck.py'): Module(
        'packages/cli/amoeba_recheck.py', 'amoeba_recheck.Rechecks, amoeba_recheck.supported, amoeba_recheck.check_consumer',
        ('tests/integration/test_incremental.py: withdraw the only root of a cycle, retain independent support.',
         'tests/integration/test_response_codes.py: retry and release disagree after a code change.'),
        'Model exact dependencies, revocation, cold comparison and rejection on disagreement.',
    ),
    ('amoeba_cli', 'amoeba_assess.py'): Module(
        'packages/cli/amoeba_assess.py', 'amoeba_assess.assess',
        ('tests/integration/test_assess.py: adding a zero batch only refutes sample equality.',),
        'Trace the claim and its membership rule to their uses; recheck without assuming permission.',
    ),
    ('amoeba_cli', 'amoeba_evolution.py'): Module(
        'packages/cli/amoeba_evolution.py', 'amoeba_evolution.trace',
        ('tests/integration/test_evolution.py: inspect a removed branch without executing the project.',),
        'Distinguish a parent change and its stated rationale from a later inference.',
    ),
    ('amoeba_cli', 'amoeba_evidence.py'): Module(
        'packages/cli/amoeba_evidence.py',
        'amoeba_evidence.inspect, compare_readings, choose_observations, evidence_graph',
        ('tests/integration/test_hotspots.py: two overlapping UTF-8 ranges and a changed second file.',
         'tests/integration/test_observation_choices.py: membership separates equal amounts; unknown is not false.',
         'tests/integration/test_evidence_graph.py: a source location is not a hit.',
         'tests/integration/test_external_observation.py: partial output on timeout is not a business answer.'),
        'Trace confirmed observations to selected bytes without treating a prediction or a command as a hit.',
    ),
    ('amoeba_cli', 'amoeba_replay.py'): Module(
        'packages/cli/amoeba_replay.py', 'amoeba_replay.replay',
        ('tests/integration/test_replay.py: 100 costs 8 instead of 0; omitting it leaves 2/3.',),
        'Rebuild required observations from the original question, not the draft.',
    ),
    ('amoeba_cli', 'amoeba_session.py'): Module(
        'packages/cli/amoeba_session.py', 'amoeba_session.capture, start, Snapshot.read, Snapshot.analysis, '
        'Run.inquire, Run.begin, Run.reply, Run.leave',
        ('tests/integration/test_snapshot.py: A reads 1 and 3 after B changes them to 2 and 4.',),
        'Model explicit dependency capture, late loads and isolation of active runs.',
    ),
    ('amoeba_frontend', 'amoeba_frontend/blocks.py'): Module(
        'packages/frontend/amoeba_frontend/blocks.py', 'amoeba_frontend.blocks.as_functions',
        ('packages/frontend/tests/test_blocks.py: track original arguments, call and block positions.',
         'tests/integration/test_retry_block.py: compare the loop, operation, local expansion and cold reread.'),
        'Model operation generation, lexical binding and recovery of ordinary function text.',
    ),
    ('amoeba_frontend', 'amoeba_frontend/layout_reader.py'): Module(
        'packages/frontend/amoeba_frontend/layout_reader.py', 'amoeba_frontend.read_derived',
        ('packages/frontend/tests/test_layout_reader.py: nested indentation and incompatible whitespace prefixes.',),
        'Model local operator tokens and indentation boundaries.',
    ),
    ('amoeba_frontend', 'amoeba_frontend/scoped.py'): Module(
        'packages/frontend/amoeba_frontend/scoped.py', 'amoeba_frontend.scoped.language, Layout',
        ('packages/frontend/tests/test_scoped.py: stop at the opening brace before the next language.',
         'tests/integration/test_operator_versions.py: change the operator, delete a rule and undo in cold processes.'),
        'Model syntax headers and their interaction with ordinary names.',
    ),
    ('amoeba_frontend', 'amoeba_frontend/__init__.py'): Module(
        'packages/frontend/amoeba_frontend/__init__.py', 'amoeba_frontend.read_fragment, parse, steps, read_document',
        ('packages/frontend/tests/test_frontend.py: stop at 31 before rejecting § at 39.',
         'packages/frontend/tests/test_steps.py: inspect step boundaries.'),
        'Model fragment boundaries, recovery and offsets.',
    ),
    ('amoeba_python', 'amoeba_python/__init__.py'): Module(
        'packages/python/amoeba_python/__init__.py', 'amoeba_python.generate',
        ('packages/python/tests/test_generate.py: consume T,S once each and leave D.',),
        'Model calls and source-mapped event order.',
    ),
    ('amoeba_lean', 'amoeba_lean/__init__.py'): Module(
        'packages/lean/amoeba_lean/__init__.py', 'amoeba_lean.generate',
        ('tests/proofs/Retry.lean: zero budget returns the first response, count 1.',),
        'Model loop lowering and unsupported inputs.',
    ),
    ('amoeba_mermaid', 'amoeba_mermaid/__init__.py'): Module(
        'packages/mermaid/amoeba_mermaid/__init__.py', 'amoeba_mermaid.graph, generate',
        ('packages/mermaid/tests/test_mermaid.py: no reachable back edge at zero.',),
        'Model branch exits, reachable views and origins.',
    ),
    ('amoeba_mermaid', 'amoeba_mermaid/pages.py'): Module(
        'packages/mermaid/amoeba_mermaid/pages.py', 'amoeba_mermaid.pages.render_page',
        ('packages/mermaid/tests/test_pages.py: render page boundaries and edge conditions.',
         'packages/mermaid/tests/test_comparisons.py: render comparisons only as undirected annotations.'),
        'Model boundary references and preserve conditions in page diagrams.',
    ),
    ('amoeba_sdk', 'amoeba_sdk/translation.py'): Module(
        'packages/sdk/amoeba_sdk/translation.py', 'amoeba_sdk.translation.translate, restore',
        ('tests/consumer/test_translation.py: reject a changed operation, misplaced comment or lost origin.',),
        'Model re-reading a target, matching its ordered operations and recovering the source.',
    ),
    ('amoeba_sdk', 'amoeba_sdk/rules.py'): Module(
        'packages/sdk/amoeba_sdk/rules.py', 'amoeba_sdk.rules.resolve_rules',
        ('tests/consumer/test_rules.py: permute competing definitions and check both permissions.',),
        'Model explicit rule replacement, conflicts and sealed language semantics.',
    ),
    ('amoeba_sdk', 'amoeba_sdk/reading.py'): Module(
        'packages/sdk/amoeba_sdk/reading.py', 'amoeba_sdk.reading.read_scoped',
        ('tests/consumer/test_reading.py: hand off between independent readers and restore nested scopes.',),
        'Model progressive reading, retained syntax and restoration of language versions.',
    ),
    ('amoeba_sdk', 'amoeba_sdk/__init__.py'): Module(
        'packages/sdk/amoeba_sdk/__init__.py',
        'amoeba_sdk: Span, Diagnostic, Environment, Effect, EffectPath, Literal, StringLiteral, Name, Field, Binary, Call, '
        'same_structure, '
        'Vertex, Edge, Graph.expression, align_sources, '
        'TypeRef, TypeAlias, TypeBinary, RecordType, ContractCheck, LayoutToken, format_source, '
        'Expression, Assign, While, Return, Statement, Function, Program, Requirement, Program.check_requirements, CallSite, '
        'Analysis, Analysis.definition, Analysis.uses_of, Analysis.direct_effects, Artifact, Unsupported',
        (QUERY, NESTED, 'tests/consumer/test_graph.py: graph values and their expressions.'),
        'Validate source ranges, select unique definitions and filter direct effects.',
    ),
}


def check(directory):
    actual = Counter()
    for wheel in sorted(directory.glob('*.whl')):
        distribution = wheel.name.split('-', 1)[0]
        with ZipFile(wheel) as archive:
            actual.update((distribution, path) for path in archive.namelist()
                          if path.endswith(('.py', '.al')))

    mismatch = False
    for key in sorted(actual.keys() | MODULES.keys()):
        distribution, path = key
        if key not in MODULES:
            entries = [module.entries for (owner, _), module in MODULES.items()
                       if owner == distribution]
            candidates = ', '.join(entries) or 'unknown'
            print(f'UNCLASSIFIED {distribution}: {path}; check entries: {candidates}')
            mismatch = True
            continue
        if actual[key] != 1:
            print(f'Expected one {distribution}: {path}, found {actual[key]}')
            mismatch = True
        module = MODULES[key]
        print(f'UNMODELED {distribution}: {path} <- {module.source}')
        print(f'  entries: {module.entries}\n  missing model: {module.model_gap}')
        for example in module.examples:
            print(f'  example: {example}')
    return 2 if mismatch else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    args = parser.parse_args()
    try:
        raise SystemExit(check(args.directory))
    except (BadZipFile, OSError) as error:
        parser.error(str(error))
