"""Exercise the inventory CLI without importing or building either package."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile


class Inventory(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name)
        for target in ('frontend', 'python', 'lean', 'mermaid', 'tools'):
            self.wheel('amoeba_' + target)
        self.wheel('amoeba_cli')

    def wheel(self, distribution, *members):
        path = self.directory / f'{distribution}-0.1.0-py3-none-any.whl'
        with ZipFile(path, 'w') as archive:
            module = distribution + ('.py' if distribution == 'amoeba_cli' else '/__init__.py')
            archive.writestr(module, '')
            if distribution == 'amoeba_tools':
                archive.writestr('amoeba_tools/document.py', '')
                archive.writestr('amoeba_tools/ls.py', '')
                archive.writestr('amoeba_tools/recheck.py', '')
            if distribution == 'amoeba_cli':
                archive.writestr('amoeba_session.py', '')
                archive.writestr('amoeba_replay.py', '')
                archive.writestr('amoeba_evidence.py', '')
                archive.writestr('amoeba_evolution.py', '')
                archive.writestr('amoeba_assess.py', '')
                archive.writestr('amoeba_recheck.py', '')
                archive.writestr('amoeba_format.py', '')
                archive.writestr('amoeba_pages.py', '')
                archive.writestr('amoeba_graph_edit.py', '')
                archive.writestr('amoeba_trial.py', '')
                archive.writestr('amoeba_program.py', '')
                archive.writestr('amoeba_language.py', '')
            if distribution == 'amoeba_sdk':
                archive.writestr('amoeba_sdk/translation.py', '')
                archive.writestr('amoeba_sdk/reading.py', '')
                archive.writestr('amoeba_sdk/rules.py', '')
            if distribution == 'amoeba_frontend':
                archive.writestr('amoeba_frontend/blocks.py', '')
                archive.writestr('amoeba_frontend/layout_reader.py', '')
                archive.writestr('amoeba_frontend/scoped.py', '')
            if distribution == 'amoeba_mermaid':
                archive.writestr('amoeba_mermaid/pages.py', '')
            if distribution == 'amoeba_core':
                archive.writestr('amoeba_core/simulation.py', '')
                archive.writestr('amoeba_core/contracts.py', '')
                archive.writestr('amoeba_core/inquiry.py', '')
                archive.writestr('amoeba_core/flow.py', '')
                archive.writestr('amoeba_core/dataflow.py', '')
                archive.writestr('amoeba_core/boundaries.py', '')
                archive.writestr('amoeba_core/histories.py', '')
                archive.writestr('amoeba_core/messages.py', '')
                archive.writestr('amoeba_core/discovery.py', '')
                archive.writestr('amoeba_core/protocol.py', '')
                archive.writestr('amoeba_core/assembly.py', '')
                archive.writestr('amoeba_core/selection.py', '')
                archive.writestr('amoeba_core/pagination.py', '')
                archive.writestr('amoeba_core/structure.py', '')
                archive.writestr('amoeba_core/verify_structure.py', '')
                archive.writestr('amoeba_core/graph.al', '')
                archive.writestr('amoeba_core/quotation.py', '')
                archive.writestr('amoeba_core/program.al', '')
            for member in members:
                archive.writestr(member, 'def helper(): return 1\n')

    def check(self, expected_status):
        script = Path(__file__).with_name('check_inventory.py')
        result = subprocess.run(
            [sys.executable, '-I', '-B', '-S', script, self.directory],
            capture_output=True, encoding='utf-8', timeout=10,
        )
        self.assertEqual(result.returncode, expected_status, result.stdout + result.stderr)
        self.assertFalse(result.stderr, result.stderr)
        return result.stdout

    def test_matching_wheels_are_still_unmodeled(self):
        self.wheel('amoeba_core')
        self.wheel('amoeba_sdk')
        report = self.check(1)
        for package in ('core', 'sdk'):
            self.assertIn(f'UNMODELED amoeba_{package}: amoeba_{package}/__init__.py '
                          f'<- packages/{package}/amoeba_{package}/__init__.py', report)
        self.assertIn('UNMODELED amoeba_sdk: amoeba_sdk/rules.py', report)
        self.assertIn('Analysis.direct_effects', report)
        self.assertIn('amoeba_core.analyze', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/inquiry.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/simulation.py', report)
        self.assertIn('self/response_cursor.al', report)
        self.assertIn('self/response_cursor.json', report)
        self.assertIn('Only the response cursor is bound', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_session.py', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_replay.py', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_evidence.py', report)
        self.assertIn('choose_observations, evidence_graph', report)
        self.assertIn('test_evidence_graph.py: a source location is not a hit.', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_evolution.py', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_assess.py', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_recheck.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/flow.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/dataflow.py', report)
        self.assertIn('amoeba_core.dataflow.data_flow', report)
        self.assertIn('test_dataflow.py: track actual arguments, returns and unknown writes.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/boundaries.py', report)
        self.assertIn('amoeba_core.boundaries.boundaries', report)
        self.assertIn('test_boundaries.py: challenge single-user regions with a second user or shared writes.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/histories.py', report)
        self.assertIn('amoeba_core.histories.separate', report)
        self.assertIn('tests/consumer/test_histories.py:', report)
        self.assertIn('test_partition.py: distinguish a delayed read from a shared write.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/messages.py', report)
        self.assertIn('amoeba_core.messages.factor, replay', report)
        self.assertIn('tests/consumer/test_messages.py:', report)
        self.assertIn('test_partition.py: recompute minimum widths and ties for different consumers.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/discovery.py', report)
        self.assertIn('amoeba_core.discovery.discover, compare_runs', report)
        self.assertIn('test_discovery.py: compare under a fixed key mapping and reject an extra audit event.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/protocol.py', report)
        self.assertIn('amoeba_core.protocol.protocol_graph, simulated_protocol', report)
        self.assertIn('test_protocol.py: distinguish possible prefixes from simulated prefixes.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/assembly.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/selection.py '
                      '<- packages/core/amoeba_core/selection.py', report)
        self.assertIn('amoeba_core.selection.project, control_view', report)
        self.assertIn('tests/consumer/test_selection.py: filter hand-built graph edges and retain directional references.', report)
        self.assertIn('tests/integration/test_selection.py: select only 日报 without expanding 月报 and preserve black-box boundaries.', report)
        self.assertIn('amoeba_frontend.read_fragment, parse, steps', report)
        self.assertIn('packages/frontend/tests/test_steps.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/structure.py', report)
        self.assertIn('amoeba_core.structure.Query, Certificate, prove', report)
        self.assertIn('tests/consumer/test_structure.py: check paths, closure, cycles or topological order, '
                      'mandatory vertices and reverse impact.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/verify_structure.py', report)
        self.assertIn('amoeba_core.verify_structure.verify', report)
        self.assertIn('tests/consumer/test_verify_structure.py: reject partial graphs and forged certificates.', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/contracts.py', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_format.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/graph.al '
                      '<- packages/core/amoeba_core/graph.al', report)
        self.assertIn('Vertex, Edge, Graph.expression', report)
        self.assertIn('graph arguments and 接上', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/pagination.py '
                      '<- packages/core/amoeba_core/pagination.py', report)
        self.assertIn('amoeba_core.pagination.Page, paginate, reassemble', report)
        self.assertIn('tests/consumer/test_reassembly.py:', report)
        self.assertIn('tests/consumer/test_pagination.py: respect page budgets under high fan-out and preserve parallel edges.', report)
        self.assertIn('UNMODELED amoeba_mermaid: amoeba_mermaid/pages.py '
                      '<- packages/mermaid/amoeba_mermaid/pages.py', report)
        self.assertIn('amoeba_mermaid.pages.render_page', report)
        self.assertIn('packages/mermaid/tests/test_pages.py: render page boundaries and edge conditions.', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_pages.py <- packages/cli/amoeba_pages.py', report)
        self.assertIn('amoeba_pages.Diagram, export', report)
        self.assertIn('tests/integration/test_pages.py: check same-directory navigation and stable exports.', report)
        self.assertIn('packages/mermaid/tests/test_comparisons.py:', report)
        self.assertIn('tests/integration/test_comparisons.py:', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_graph_edit.py <- packages/cli/amoeba_graph_edit.py', report)
        self.assertIn('amoeba_graph_edit.fold_bindings, preview, adopt', report)
        self.assertIn('tests/integration/test_graph_edit.py:', report)
        self.assertIn('tests/integration/test_report_budgets.py:', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_trial.py <- packages/cli/amoeba_trial.py', report)
        self.assertIn('amoeba_trial.Question, Edit, Case, trial', report)
        self.assertIn('tests/integration/test_trials.py:', report)
        self.assertIn('tests/integration/test_trial_examples.py:', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/quotation.py', report)
        self.assertIn('UNMODELED amoeba_core: amoeba_core/program.al', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_program.py', report)
        self.assertIn('tests/consumer/test_quotation.py:', report)
        self.assertIn('tests/integration/test_program_example.py:', report)
        self.assertIn('tests/integration/test_program.py:', report)
        self.assertIn('UNMODELED amoeba_sdk: amoeba_sdk/reading.py', report)
        self.assertIn('UNMODELED amoeba_frontend: amoeba_frontend/layout_reader.py', report)
        self.assertIn('UNMODELED amoeba_frontend: amoeba_frontend/scoped.py', report)
        self.assertIn('UNMODELED amoeba_cli: amoeba_language.py', report)
        self.assertIn('UNMODELED amoeba_frontend: amoeba_frontend/blocks.py', report)
        self.assertIn('UNMODELED amoeba_sdk: amoeba_sdk/translation.py', report)
        self.assertIn('UNMODELED amoeba_tools: amoeba_tools/__init__.py', report)
        self.assertIn('UNMODELED amoeba_tools: amoeba_tools/document.py', report)
        self.assertIn('UNMODELED amoeba_tools: amoeba_tools/ls.py', report)
        self.assertIn('UNMODELED amoeba_tools: amoeba_tools/recheck.py', report)
        self.assertEqual(report.count('  missing model: '), 48)
        self.assertEqual(report.count('Consumer::test_query_program_without_running_it'), 2)
        self.assertEqual(report.count('Consumer::test_two_calls_do_not_collapse_to_one_edge'), 2)

    def test_private_module_is_not_filtered_out(self):
        self.wheel('amoeba_core', 'amoeba_core/_internal/_helper.py')
        self.wheel('amoeba_sdk')
        report = self.check(2)
        self.assertIn('UNCLASSIFIED amoeba_core: amoeba_core/_internal/_helper.py; '
                      'check entries: amoeba_core.analyze', report)

    def test_unknown_amoeba_module_is_not_filtered_out(self):
        self.wheel('amoeba_core', 'amoeba_core/unknown.al')
        self.wheel('amoeba_sdk')
        self.assertIn('UNCLASSIFIED amoeba_core: amoeba_core/unknown.al;', self.check(2))

    def test_missing_wheel_is_not_a_match(self):
        self.wheel('amoeba_sdk')
        self.assertIn('Expected one amoeba_core: amoeba_core/__init__.py, found 0',
                      self.check(2))
