"""Independent finite checks for a cold RFC replay. Reads data, never calls HTTP."""

from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys


NAMES = ('方法不宜', '代理禁止', '再次不宜')
DRAFTS = ('reference', 'omit', 'weak', 'exception', 'fifth')
CLIENT = ['client', 'SHOULD NOT']
PROXY = ['proxy', 'MUST NOT']
SCENES = list(product(('PUT', 'POST-known', 'POST-U', 'POST-once'), (0, 1), (0, 1), (0, 1)))


def check(report, data, model):
    source = report['source']
    assert sha256(data).hexdigest() == source['sha256'] == '21c1cdce6ab0e5509b04d84a28000836c7a087cf786efe6f04877ebfff47232a'
    assert sha256(model).hexdigest() == report['model'] == 'b03658a5819b9cfb268610c3a98fc8cd00050818784ca460e3979220d8829e4b'
    assert source['section'] == [181014, 183424] and source['context'].encode() == data[181014:183424]
    sentences = []
    for clause, name, role, (start, end) in zip(source['clauses'], NAMES, (CLIENT, PROXY, CLIENT),
                                                ((182181, 182449), (183291, 183352), (183354, 183422)), strict=True):
        region = clause['region']
        assert [clause['subject'], clause['force']] == role
        assert (region['id'], region['start'], region['end']) == (name, start, end)
        assert region['text'].encode() == data[start:end]
        sentences.append(region['text'])
    for edit, hits in [('swap', [2]), ('copy', [0, 2]), ('negation', [])]:
        change = report['relocation'][edit]
        assert change['binding'] == 'stale'
        assert [s.split()[:4] for s in change['sentences']] == [s.split()[:4] for s in sentences]
        assert [i for i, s in enumerate(change['sentences']) if s == sentences[0]] == hits
        assert change['matches']['方法不宜']['hits'] == hits
    assert report['relocation']['copy']['matches']['再次不宜']['status'] == 'missing'

    drafts = report['drafts']
    assert len({drafts[k]['version'] for k in DRAFTS}) == 5
    differences = {}
    for name in DRAFTS:
        draft = drafts[name]
        mapping = draft['mapping']
        assert mapping['real_observation'] == 'not_observed' and not draft['unexplained']
        assert draft['missing'] == (['代理禁止'] if name == 'omit' else [])
        linked = [key for key in NAMES if key not in draft['missing']]
        assert set(mapping['reverse']) == set(linked) == set(draft['submitted'])
        assert [r['text'] for r in mapping['regions']] == sentences
        for key in linked:
            index, = mapping['reverse'][key]
            link = mapping['links'][index]
            assert link['definition'] == key and link['regions'] == [key] and link['status'] == 'located'
            if name in ('reference', 'weak', 'fifth'):
                assert link['text'].encode() == model[link['start']:link['end']]
        changed = blocked = 0
        for scene, row in zip(SCENES, draft['rows'], strict=True):
            kind, proxy, detectable, again = scene
            assert tuple(row['scene']) == scene and set(row['args']) == set(linked)
            first = kind in ('POST-U', 'POST-once')
            second = proxy and kind == 'POST-once'
            expected = [CLIENT if first and not detectable else None, PROXY if second else None, CLIENT if again else None]
            candidate = expected.copy()
            if name == 'exception' and first:
                candidate[0] = CLIENT
            if name == 'omit':
                candidate[1] = None
            if second and (name == 'weak' or (name == 'fifth' and again)):
                candidate[1] = ['proxy', 'SHOULD NOT']
            assert row['expected'] == row['original'] == expected and row['translated'] == candidate
            for field, differs in [('obligations', expected != candidate), ('action', any(expected) != any(candidate))]:
                verdict = 'counterexample' if differs else 'match'
                assert row[field] == dict(actual='match', reference=verdict, fidelity=verdict)
            changed += expected != candidate
            blocked += any(expected) != any(candidate)
        differences[name] = changed, blocked
    assert list(differences.values()) == [(0, 0), (4, 1), (4, 0), (8, 3), (2, 0)]

    # Recompute the observation columns from all rows, not from the proposed plan.
    columns = {}
    for index, scene in enumerate(SCENES):
        suffix = ':' + ':'.join(map(str, scene))
        readings = [drafts[k]['rows'][index]['translated'] for k in DRAFTS]
        columns['拦截' + suffix] = [any(r) for r in readings]
        for i, key in enumerate(NAMES):
            columns[key + suffix] = [r[i] == (PROXY if i == 1 else CLIENT) for r in readings]
    result = report['observations']
    assert result['columns'] == columns
    first = '代理禁止:POST-once:1:0:0'
    later = '代理禁止:POST-once:1:0:1'
    assert result['four']['add'] == [first] and result['fifth']['add'] == [later]
    assert columns[first][:4] == [True, False, False, True]
    assert result['actions_only']['conflicts'][0]['rows'] == [0, 2]
    assert result['fifth']['conflicts'][0]['rows'] == [0, 4]
    assert [result[k]['status'] for k in ('policy', 'hidden', 'unknown')] == ['enough', 'unavailable', 'pending']
    actions = [key for key in columns if key.startswith('拦截:')]
    def kept(keys):
        return [all(columns[k][i] == columns[k][0] for k in keys) for i in range(5)]
    assert kept(actions) == [True, False, True, False, True]
    assert kept(actions + [first]) == [True, False, False, False, True]
    assert kept(actions + [first, later]) == [True, False, False, False, False]
    assert len(result['bare']['add']) == 2 and kept(result['bare']['add'])[:4] == [True, False, False, False]
    fees = report['fees']
    assert fees['amount_only']['conflicts'][0]['rows'] == [0, 1] and fees['membership']['add'] == ['会员']
    assert [fees[k]['status'] for k in ('complete', 'hidden', 'unknown')] == ['enough', 'unavailable', 'pending']
    print('各稿 32 行（条款差，动作差）：', differences)
    print('四稿补查', first, '；第五稿再查', later, '；同额订单补查会员。')


if __name__ == '__main__':
    if not __debug__ or len(sys.argv) != 4:
        raise SystemExit('usage: python -IB tests/toolchain/protocol/check.py report.json 9110.txt retry.al (no -O)')
    report, rfc, translation = map(Path, sys.argv[1:])
    check(json.loads(report.read_bytes()), rfc.read_bytes(), translation.read_bytes())
