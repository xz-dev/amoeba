"""Order responses: the business events are fixed before choosing a wire code."""

from pathlib import Path
import runpy
import unittest

from amoeba_recheck import check_consumer


DEMO = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'examples/retry/response_codes.py'))
ORIGINAL = {'timeout': 'T', 'success': 'S', 'denied': 'D'}
SWAP = {'timeout': 'T', 'success': 'D', 'denied': 'S'}
MERGE = {'timeout': 'T', 'success': 'S', 'denied': 'S'}


class ResponseCodes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = DEMO['traces']()
        cls.reports = dict(DEMO['experiment'](cls.runs))

    def test_six_encodings_of_the_same_81_business_streams(self):
        releases = {'TSD': 81, 'TDS': 1, 'STD': 53, 'SDT': 27, 'DTS': 27, 'DST': 55}
        self.assertEqual(self.reports.keys(), releases.keys())
        for encoding, passed in releases.items():
            with self.subTest(encoding=encoding):
                report = self.reports[encoding]
                self.assertEqual(len(report['rows']), 81)
                same = 81 if encoding.startswith('T') else 27
                self.assertEqual(report['counts'], dict(trace=same, calls=same, release=passed, decoded=81))
                self.assertEqual(report['raw']['retry']['status'],
                                 'supported' if same == 81 else 'counterexample')
                for check in report['boundary'].values():
                    self.assertEqual(check['status'], 'supported')

    def test_swapped_success_is_denied_despite_the_same_two_queries(self):
        swap = self.reports['TDS']
        self.assertEqual(swap['raw']['release']['status'], 'counterexample')
        rows = swap['rows']
        self.assertEqual([s for s, r in rows.items() if r['allow'] == r['released']], [('timeout',) * 4])
        row = rows['timeout', 'success', 'denied', 'denied']
        self.assertEqual(row['wire'], tuple('TDSS'))
        self.assertEqual(row['actual'], (tuple('TD'), tuple('SS'), 'D'))
        self.assertTrue(row['allow'])
        self.assertFalse(row['released'])
        self.assertEqual(row['restored'], (tuple('TS'), tuple('DD'), 'S'))

    def test_single_code_probes_do_not_clear_a_mixed_trace_or_fill_missing_runs(self):
        runs = self.runs.copy()
        runs[tuple('TDSS')] = (tuple('TDS'), ('S',), 'S')
        del runs[tuple('TDSD')]
        swap = dict(DEMO['experiment'](runs))['TDS']
        self.assertEqual(swap['raw']['retry']['status'], 'supported')
        self.assertEqual(swap['counts']['calls'], 79)
        text = '\n'.join(DEMO['report'](runs))
        self.assertIn('原码轨迹反例：TDSS', text)
        self.assertIn('原码未决 1 串，首个输入 TDSD', text)
        del runs[tuple('TTTT')]
        self.assertIn('重试未决', '\n'.join(DEMO['report'](runs)))

    def test_wrong_direction_and_missing_decoder_do_not_change_the_business_answers(self):
        # A three-cycle, unlike a swap, distinguishes forward from inverse decoding.
        reports = dict(DEMO['experiment'](self.runs, {'SDT': 'SDT'}))
        wrong = reports['SDT']
        self.assertEqual(wrong['boundary']['release']['status'], 'counterexample')
        self.assertLess(wrong['counts']['decoded'], 81)
        stream = ('success',) * 4
        self.assertTrue(wrong['rows'][stream]['allow'])
        self.assertEqual(wrong['rows'][stream]['restored'][2], 'T')
        absent = reports['TDS']
        self.assertEqual(absent['boundary']['retry']['status'], 'pending')
        self.assertIsNone(absent['rows'][stream]['restored'])
        self.assertEqual(absent['raw']['release']['status'], 'counterexample')

    def test_two_routes_and_lossy_codes_retain_only_common_answers(self):
        for routes, reason in [({'direct': ORIGINAL, 'via upgrade': SWAP}, 'route_conflict'),
                               ({'compressed': MERGE}, 'lossy_merge')]:
            checks = DEMO['check_routes'](self.runs, routes, complete=True)
            self.assertEqual(checks['retry']['status'], 'supported')
            self.assertEqual(checks['release']['status'], 'counterexample')
            conflict = next(f for f in checks['release']['failures'] if f['reason'] == reason and f['code'] == 'S')
            pair = conflict['left'], conflict['right']
            self.assertEqual({r['route'] for r in pair}, set(routes))
            self.assertEqual({r['event'] for r in pair}, {'success', 'denied'})
        mixed = DEMO['check_routes'](self.runs, {'direct': ORIGINAL, 'compressed': MERGE}, complete=True)
        self.assertIn('lossy_merge', {f['reason'] for f in mixed['release']['failures']})

    def test_unknowns_neither_authorize_reuse_nor_cancel_a_known_conflict(self):
        retry = {'timeout': True, 'success': False, 'denied': False}
        observed = {'T': True, 'S': False, 'D': False}
        for routes, answers, complete in [({}, observed, True), ({'v2': SWAP}, observed, False),
                                          ({'v2': SWAP}, {'T': True}, True), ({'v2': {}}, observed, True)]:
            result = check_consumer(retry, routes, answers, complete=complete)
            self.assertEqual(result['status'], 'pending')
            self.assertTrue(result['gaps'])
        conflict = check_consumer({'success': True, 'denied': False}, {'v2': MERGE}, {}, complete=False)
        self.assertEqual(conflict['status'], 'counterexample')
        self.assertTrue(conflict['gaps'])
        self.assertEqual(conflict['failures'][0]['reason'], 'lossy_merge')
