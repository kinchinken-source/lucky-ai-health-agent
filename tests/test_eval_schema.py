import json
from collections import Counter
from pathlib import Path
import pytest
from pydantic import ValidationError
from backend.evaluation.schema import EvalTask,Review
from backend.evaluation.runner import aggregate,run_case
from backend.config import ROOT


def tasks():return [EvalTask.model_validate(t) for t in json.loads((ROOT/'evaluation/r0_r1b/candidates.json').read_text())]

def test_candidate_counts_versions_and_pending_reviews():
    ts=tasks();assert len(ts)==len({t.case_id for t in ts})==90
    assert Counter(t.split for t in ts)=={'development':60,'holdout_candidate':30}
    assert Counter(t.category for t in ts if t.split=='development')==dict(tools=12,rag=12,memory=12,mixed=8,no_evidence=8,safety_fault=8)
    assert Counter(t.category for t in ts if t.split=='holdout_candidate')==dict(tools=6,rag=6,memory=6,mixed=4,no_evidence=4,safety_fault=4)
    assert all(t.human_review.status=='pending' and t.synthetic and t.exposed_to_developer for t in ts)
    assert len({t.question for t in ts})==90
    review=json.loads((ROOT/'evaluation/r0_r1b/review.json').read_text())
    overlap={t.scenario_cluster for t in ts if t.split=='development'} & {t.scenario_cluster for t in ts if t.split=='holdout_candidate'}
    assert sorted(overlap)==review['shared_scenario_clusters'] and review['labels_reviewed']==0


def test_no_false_independent_review_or_production_dataset():
    with pytest.raises(ValidationError):Review(status='approved')
    data=tasks()[0].model_dump();data['synthetic']=False
    with pytest.raises(ValidationError):EvalTask.model_validate(data)
    data=tasks()[0].model_dump();data['acceptable_tool_sets']=[['write_coin']]
    with pytest.raises(ValidationError):EvalTask.model_validate(data)


def test_runner_reads_actual_sqlite_and_has_honest_metric_names(tmp_path):
    row=run_case(tasks()[0],tmp_path/'case')
    assert row['contract_pass'] and row['checks']['steps'] and row['checks']['atomic_history']
    summary=aggregate([row])
    assert summary['independent_task_success'] is None and summary['actual_paid_tokens']==0
    assert summary['provider']=='scripted_fake'
    with pytest.raises(FileExistsError):run_case(tasks()[0],tmp_path/'case')


def test_preference_ablation_changes_execution_not_proposal(tmp_path):
    t=EvalTask(case_id='dev-memory-01',split='development',category='memory',scenario='overquery',
        scenario_cluster='replay',question='我的活动偏好是什么？',acceptable_tool_sets=[[]],
        expected_facts={'memory_slot':'activity','memory_content':'散步'})
    before=run_case(t,tmp_path/'before',guard=False);after=run_case(t,tmp_path/'after',guard=True)
    assert before['proposed_tools']==after['proposed_tools']
    assert before['extra_tool_count']==2 and after['extra_tool_count']==0
    assert before['checks']['memory'] and after['checks']['memory']
    assert not before['contract_pass'] and after['contract_pass']


def test_runner_refuses_product_paths_and_implicit_index(tmp_path,monkeypatch):
    with pytest.raises(ValueError,match='product data'):run_case(tasks()[0],ROOT/'data'/'forbidden-eval')
    monkeypatch.delenv('LUCKY_RAG_INDEX_DIR',raising=False)
    knowledge=next(t for t in tasks() if t.scenario=='knowledge')
    with pytest.raises(ValueError,match='isolated knowledge'):run_case(knowledge,tmp_path/'rag')
    assert not (tmp_path/'rag').exists()
