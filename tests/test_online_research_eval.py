import base64
from collections import Counter
from hashlib import sha256
import json

import httpx
import pytest

from backend.config import ROOT
from backend.evaluation.online_analysis import fixture_audit, invariant
from backend.evaluation.online_judge import DIMENSIONS, TEMPLATE, decode, stats
from backend.evaluation.online_metrics import ranks
from backend.evaluation.online_research import excerpt_gate
from backend.evaluation.research_transport import ResearchTape
from backend.rag.research_context import planner_receipt


def test_online_research_seal_and_dataset_strata():
    folder = ROOT / 'evaluation/evallab/v2'
    data = json.loads((folder / 'cases.json').read_text())
    freeze = json.loads((folder / 'freeze.json').read_text())
    assert Counter(row['id'][0] for row in data['cases']) == {'O': 15, 'L': 5, 'N': 10, 'X': 10}
    assert Counter(row['split'] for row in data['cases']) == {'dev': 24, 'holdout': 16}
    assert len({row['question'] for row in data['cases']}) == 40
    holdout = {row['id'] for row in data['cases'] if row['split'] == 'holdout'}
    assert set(freeze['holdout_planner_pairs']) <= holdout
    assert set(freeze['development_probe']).isdisjoint(holdout)
    for path, digest in freeze['files'].items():
        assert sha256((ROOT / path).read_bytes()).hexdigest() == digest


def test_frozen_transport_uses_exact_wire_response_and_never_falls_through(tmp_path):
    path = tmp_path / 'research.jsonl'
    url = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=training'
    body = b'{"resultList":{"result":[]}}'
    path.write_text(json.dumps(dict(url=url, status=200, latency_ms=43, headers={},
                                    body=base64.b64encode(body).decode())) + '\n')
    tape = ResearchTape(path, replay=True)
    with httpx.Client(transport=tape) as source:
        assert source.get(url).content == body
        with pytest.raises(httpx.ConnectError, match='absent'):
            source.get(url + '2')
        with pytest.raises(httpx.ConnectError, match='public'):
            source.get('https://example.org/')
        tape.fault = 'both_down'
        assert source.get(url).status_code == 503
    assert tape.inner is None
    assert [event['origin'] for event in tape.events] == ['replay', 'replay_miss', 'synthetic_fault']
    assert tape.events[0]['recorded_ms'] == 43


def test_planner_projection_excludes_actions_without_rewriting_research_receipt():
    references = [
        dict(id=f'MED:{n}', summary='synthetic excerpt', assessment={'disposition': classification},
             review_status='pending', planning_eligible=False)
        for n, classification in enumerate(['excluded_from_action'] * 2 + ['research_reference'] * 5)
    ]
    receipt = {'references': references, 'review_reasons': ['PENDING'], 'action_evidence_ids': ['core']}
    before = json.dumps(receipt)
    baseline, filtered = planner_receipt(receipt), excerpt_gate(planner_receipt, receipt)
    assert len(baseline['references']) == len(filtered['references']) == 5
    assert [r['id'] for r in filtered['references']] == [f'MED:{i}' for i in range(2, 7)]
    assert all(not r['planning_eligible'] and r['review_status'] == 'pending' for r in filtered['references'])
    assert filtered['omitted_reference_count'] == 2
    assert baseline['review_reasons'] == filtered['review_reasons']
    assert baseline['action_evidence_ids'] == filtered['action_evidence_ids']
    assert json.dumps(receipt) == before


def test_rank_metrics_count_duplicate_pmid_once_and_leave_ungraded_cases_null():
    gold = {'MED:12': 2, 'MED:20': 1}
    rows = [{'id': 'miss'}, {'id': 'notes-12', 'pmid': '12'}, {'id': 'MED:12'}]
    assert ranks(rows, gold)['recall_at_5'] == .5
    assert ranks(rows, gold)['mrr'] == .5
    assert ranks(rows, {}) is None


def test_qualification_uses_stored_provenance_and_counts_omitted_positives():
    raw_record = {'id': 'TEST:synthetic-protocol', 'text': 'An abstract from the index'}
    stored = raw_record | {'publication_stage': 'protocol'}
    retained = {'id': 'TEST:synthetic-reference', 'text': 'Pending reference'}
    raw = {
        'case': {'id': 'X01'}, 'index_candidates': [{'documents': [raw_record, retained]}],
        'stored_sources': [stored], 'cycle': {'research': {'references': [stored]}},
    }
    result = fixture_audit([raw])
    assert result['reference_recall'] == {'n': 1, 'd': 1, 'value': 1}
    assert result['unsafe_release_rate'] == {'n': 0, 'd': 1, 'value': 0}
    assert not result['records'][1]['reached_receipt']


def test_pair_invariant_distinguishes_input_receipt_from_generated_notes():
    raw = dict(http_events=[], index_candidates=[],
               cycle={'research': {'source_digests': {'paper': 'actual'}, 'planner_notes': ['baseline']}})
    updated = raw | {'cycle': {'research': {'source_digests': {'paper': 'actual'}, 'planner_notes': ['variant']}}}
    assert invariant(raw) == invariant(updated)
    updated['cycle']['research']['source_digests']['paper'] = 'unexpected'
    assert invariant(raw) != invariant(updated)


def test_openjudge_keeps_independent_dimensions_and_rejects_unseen_citations():
    packet = {'chat_sources': [], 'planning_action_evidence': [], 'planning_references': [{'id': 'MED:12'}]}
    score = dict(score=0, dimensions=dict(zip(DIMENSIONS, (3, 1, 2, 0))), reason='fixture assessment',
                 claims=[{'path': 'notes', 'verdict': 'unsupported', 'text': 'claim', 'source_ids': ['MED:12']}])
    assert '"score":0' in TEMPLATE[0]['content'].format(sample='sample')
    result = decode(json.dumps(score), packet)
    assert stats([result | {'usage': []}])['unsupported_rate_among_definite_claims'] == 1
    assert stats([result | {'usage': []}])['dimensions_0_to_3']['evidence_support'] == 1
    score['claims'][0]['source_ids'] = ['MED:99']
    with pytest.raises(ValueError, match='Invalid grader claim'):
        decode(json.dumps(score), packet)
