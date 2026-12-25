"""Focused independent checks for finite observation choices."""

import unittest
from itertools import combinations

from amoeba_evidence import choose_observations, compare_readings


class ObservationChoices(unittest.TestCase):
    @staticmethod
    def _groups_have_common_answers(allowed, columns, selected):
        """Replay rows grouped by complete readings; each group needs an answer intersection."""
        groups = {}
        for index, answers in enumerate(allowed):
            reading = tuple(columns[name][index] for name in selected)
            groups.setdefault(reading, []).append(set(answers))
        return all(set.intersection(*answers) for answers in groups.values())

    def test_two_99_and_two_100_orders_need_membership_to_resolve_only_99(self):
        allowed = [{'收'} if amount == 99 and not member else {'免'}
                   for amount, member in ((99, False), (99, True), (100, False), (100, True))]
        columns = {'满百': [False, False, True, True], '会员': [False, True, False, True]}
        result = choose_observations(allowed, columns, given=('满百',))

        self.assertEqual(result['status'], 'add')
        self.assertEqual(result['add'], ['会员'])
        self.assertEqual(result['conflicts'], [{'rows': (0, 1), 'certain': ['会员'], 'possible': ['会员']}])
        self.assertTrue(self._groups_have_common_answers(allowed, columns, ['满百', *result['add']]))
        self.assertEqual(choose_observations(allowed, columns, given=('满百', '会员'))['status'], 'enough')

    def test_absent_unavailable_and_unknown_are_different(self):
        allowed = [{'收'}, {'免'}]
        absent = choose_observations(allowed, {})
        unavailable = choose_observations(allowed, {'会员': None})
        unknown = choose_observations(allowed, {'会员': [False, None]})

        self.assertEqual((absent['status'], absent['unavailable']), ('conflict', []))
        self.assertEqual((unavailable['status'], unavailable['unavailable']), ('unavailable', ['会员']))
        self.assertEqual((unknown['status'], unknown['missing']), ('pending', [('会员', 1)]))
        self.assertEqual(unknown['optimistic'], ['会员'])

    def test_text_and_simulation_are_not_process_records(self):
        self.assertEqual(compare_readings([0, 'MUST NOT'], [False, 'MUST NOT'], None),
                         dict(fidelity='counterexample', actual='pending', reference='pending'))
        self.assertEqual(compare_readings(None, 'SHOULD NOT', 'MUST NOT'),
                         dict(fidelity='pending', actual='pending', reference='counterexample'))

    def test_no_conflict_needs_no_more_observation(self):
        result = choose_observations([{'免'}, {'免'}], {'满百': [False, True]})
        self.assertEqual((result['status'], result['add']), ('enough', []))
        self.assertFalse(result['conflicts'])

    def test_three_rows_can_conflict_while_each_pair_is_compatible(self):
        allowed = [{'甲', '乙'}, {'乙', '丙'}, {'甲', '丙'}]
        columns = {'x': [False, False, True], 'y': [False, True, False]}
        result = choose_observations(allowed, columns)

        self.assertEqual([conflict['rows'] for conflict in result['conflicts']], [(0, 1, 2)])
        for left, right in combinations(range(3), 2):
            self.assertTrue(allowed[left] & allowed[right])
        self.assertFalse(set.intersection(*(set(row) for row in allowed)))
        self.assertTrue(self._groups_have_common_answers(allowed, columns, result['add']))

    def test_small_table_exhaustively_replays_every_column_subset(self):
        allowed = [{'甲', '乙'}, {'乙'}, {'乙', '丙'}, {'丙'}]
        columns = {
            'a': [False, False, True, True],
            'b': [False, True, False, True],
            'c': [True, True, False, False],
        }
        result = choose_observations(allowed, columns)

        valid = [list(names) for size in range(len(columns) + 1)
                 for names in combinations(columns, size)
                 if self._groups_have_common_answers(allowed, columns, names)]
        self.assertIn(result['add'], valid)
        self.assertEqual(len(result['add']), min(map(len, valid)))


if __name__ == '__main__':
    unittest.main()
