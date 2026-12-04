import json

import pytest

from backend.evaluation import evallab
from backend.evaluation.schema import EvaluationRun
from backend.evaluation.openjudge_adapter import agreement, read_human
from backend.evaluation.retrieval_ab import preserve_reference, score


def hit(name, value, pending=False, **kwargs):
    return dict(id=name, rerank_score=value, review_status='pending' if pending else 'source_note',
                text='synthetic source', planning_eligible=not pending, **kwargs)


def test_reference_policy_preserves_strong_pending_as_context_only():
    pending = hit('abstract', .72, True)
    guide = hit('guideline', .15)
    result = preserve_reference([pending, guide], [guide], .2, 3)
    assert [s['id'] for s in result] == ['abstract', 'guideline']
    assert result[0]['review_status'] == 'pending'
    assert not result[0]['planning_eligible']


def test_reference_policy_respects_existing_floor_and_skips_disqualified_records():
    guide = hit('guideline', .15)
    good = hit('good', .85, True)
    for pending in (hit('weak', .19, True), good | {'retracted': True},
                    good | {'publication_stage': 'protocol'}, good | {'content_scope': 'metadata_only'}):
        assert preserve_reference([pending, guide], [guide], .2, 3) == [guide]
    strong_guide = hit('guide', .22)
    assert preserve_reference([good, strong_guide], [strong_guide], .2, 3) == [strong_guide]


def test_rank_failure_attribution_distinguishes_final_policy_and_abstention():
    stages = dict(vector=['paper'], bm25=['other'], rrf=['paper','other'], shortlist=['paper','other'],
                  post_filter_rank=['paper','other'])
    selected = {'evidence': [hit('other', .1)]}
    assert score(selected, stages, ['paper'])['miss_attribution'] == {'paper': 'final_selection_policy'}
    assert score({'evidence': [], 'rejection_reason': 'weak_reranker_match'}, stages,
                 ['paper'])['miss_attribution'] == {'paper': 'weak_reranker_match'}
    assert score(selected, stages, ['missing'])['miss_attribution'] == {'missing': 'candidate_miss'}
    assert score({'evidence': []}, stages, [])['correct_abstention'] is True


def test_run_contracts_keeps_old_scoring_and_captures_actual_trace(tmp_path, monkeypatch):
    import sys
    output = tmp_path/'eval'
    monkeypatch.setattr(sys, 'argv', ['evallab', 'contracts', '--limit', '1', '--output', str(output)])
    evallab.main()
    observed = EvaluationRun.model_validate_json((output/'runs.jsonl').read_text().strip())
    assert observed.case.case_id == 'dev-tools-01'
    assert observed.deterministic['contract_pass']
    assert observed.tools[0]['tool'] == 'get_today_health' and observed.tools[0]['executed']
    assert observed.tools[0]['submitted_arguments'] == '{}'
    assert observed.cost_cny == 0 and observed.tokens['paid_tokens'] == 0
    assert observed.judge is None and observed.case.label_review.status == 'pending'
    assert (output/observed.trace).is_file()


def test_independent_labels_require_signature_and_agreement_preserves_disagreements(tmp_path):
    labels = dict(version='evallab-judge-zh-v1', label_origin='independent_human',
                  reviewer='fixture reviewer', reviewed_at='2026-11-18T12:00:00+08:00',
                  labels=[dict(case_id='C01',score=3),dict(case_id='C02',score=0)])
    path = tmp_path/'labels.json'
    path.write_text(json.dumps(labels | {'reviewer': ''}))
    with pytest.raises(ValueError, match='Signed'):
        read_human(path, {'C01','C02'})
    path.write_text(json.dumps(labels))
    accepted = read_human(path, {'C01','C02'})
    outcome = agreement([dict(case_id='C01',score=2),dict(case_id='C02',score=0)], accepted)
    assert outcome['exact_agreement']==.5 and outcome['mean_absolute_error']==.5
    assert outcome['disagreements'][0]['case_id']=='C01'


def test_sealed_assets_have_no_exact_query_overlap_with_tuning():
    import re
    import unicodedata

    def normalize(s):
        return re.sub(r'[\W_]+','',unicodedata.normalize('NFKC',s).casefold())

    core = json.loads((evallab.ROOT/'evaluation/evidence_v27/cases.json').read_text())
    diagnosis = json.loads((evallab.ROOT/'evaluation/evidence_planning/holdout.json').read_text())['cases']
    held = json.loads((evallab.DATA/'rag_holdout.json').read_text())['cases']
    assert not {normalize(r['query']) for r in core+diagnosis} & {normalize(r['query']) for r in held}
    pins = json.loads((evallab.DATA/'rag_freeze.json').read_text())
    assert all(evallab.sha((evallab.ROOT/p).read_bytes()) == h for p,h in pins.items())
