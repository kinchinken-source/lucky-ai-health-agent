from types import SimpleNamespace
import pytest
from backend.errors import AppError
from scripts.acceptance.live_v2 import Budget


def args():return dict(model='deepseek-flash',max_tokens=4000,messages=[dict(role='user',content='synthetic')])


def result(usage=True):
    data=dict(prompt_tokens=100,completion_tokens=20,total_tokens=120,prompt_cache_hit_tokens=64,prompt_cache_miss_tokens=36)
    return SimpleNamespace(model='deepseek-flash',usage=SimpleNamespace(model_dump=lambda:data) if usage else None,
        choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='{}'))])


def test_v2_exactly_sixteen_including_corrections(tmp_path):
    b=Budget(tmp_path/'ledger.json','synthetic')
    for i in range(16):
        b.complete(b.reserve(args()),result(),.01)
        b=Budget(tmp_path/'ledger.json','correction' if i%2 else 'initial')
    assert b.data['stopped']=='REQUEST_LIMIT' and len(b.data['requests'])==16
    with pytest.raises(AppError):b.reserve(args())


def test_v2_cost_stop_reserves_before_send(tmp_path):
    b=Budget(tmp_path/'ledger.json','synthetic')
    b.data['requests']=[dict(status='received',reservation_cny=2,cost_cny_peak_bound=2)]
    with pytest.raises(AppError):b.reserve(args())
    assert b.data['stopped']=='COST_LIMIT' and len(b.data['requests'])==1


def test_v2_crash_or_missing_usage_cannot_be_free(tmp_path):
    path=tmp_path/'ledger.json';b=Budget(path,'initial');b.reserve(args())
    b=Budget(path,'retry')
    assert b.data['stopped']=='UNRESOLVED_REQUEST'
    with pytest.raises(AppError):b.reserve(args())
    b=Budget(tmp_path/'other.json','unknown');r=b.reserve(args());b.complete(r,result(False),.1)
    assert b.data['stopped']=='UNKNOWN_USAGE' and r['usage'] is None and r['cost_cny_peak_bound'] is None


def test_v2_rejects_different_model_and_oversized_prompt(tmp_path):
    b=Budget(tmp_path/'ledger.json','synthetic');p=args();p['model']='other-model'
    with pytest.raises(AppError):b.reserve(p)
    p=args();p['messages'][0]['content']='x'*96001
    with pytest.raises(AppError):b.reserve(p)
    assert b.data['requests']==[]


def test_case_cap_counts_restarts_without_spending_global_budget(tmp_path):
    path=tmp_path/'ledger.json';b=Budget(path,'one',1)
    b.complete(b.reserve(args()),result(),.01)
    b=Budget(path,'one',1)
    with pytest.raises(AppError) as exc:b.reserve(args())
    assert exc.value.code=='LIVE_CASE_LIMIT' and len(b.data['requests'])==1
    assert b.data['stopped'] is None
    other=Budget(path,'two',1)
    other.complete(other.reserve(args()),result(),.01)
    assert len(other.data['requests'])==2
