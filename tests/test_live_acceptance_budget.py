"""Acceptance ledger guards only; no SDK/client is created and no network used."""
from types import SimpleNamespace

import pytest

from backend.errors import AppError
from scripts.acceptance.live_v1 import Budget


def arguments():
    return dict(model='deepseek-flash',max_tokens=4000,
                extra_body={'thinking':{'type':'disabled'}},
                messages=[{'role':'user','content':'synthetic'}])


def response(usage=None,model='deepseek-flash'):
    return SimpleNamespace(model=model,usage=SimpleNamespace(model_dump=lambda:usage) if usage else None,
                           choices=[SimpleNamespace(finish_reason='stop',message=SimpleNamespace(content='{}'))])


def test_persisted_reservations_limit_restarts_to_eight(tmp_path):
    path=tmp_path/'usage.json'
    for i in range(8):
        ledger=Budget(path,'T1');assert ledger.reserve(arguments())['sequence']==i+1
    ledger=Budget(path,'T8')
    with pytest.raises(AppError) as err:ledger.reserve(arguments())
    assert err.value.code=='LIVE_REQUEST_LIMIT'
    assert len(Budget(path,'T8').data['requests'])==8


@pytest.mark.parametrize('reason,usage,model',[
    ('UNKNOWN_USAGE',None,'deepseek-flash'),
    ('UNEXPECTED_RESPONSE_MODEL',{'prompt_tokens':10,'completion_tokens':20,'total_tokens':30},'other-model'),
    ('ANOMALOUS_USAGE',{'prompt_tokens':10,'completion_tokens':4001,'total_tokens':4011},'deepseek-flash'),
])
def test_unknown_or_anomalous_results_stop_further_requests(tmp_path,reason,usage,model):
    ledger=Budget(tmp_path/'usage.json','T1');row=ledger.reserve(arguments())
    ledger.complete(row,response(usage,model),.1)
    assert ledger.data['stopped']==reason
    if reason!='ANOMALOUS_USAGE':assert row['cost_cny_peak_bound'] is None
    with pytest.raises(AppError) as err:ledger.reserve(arguments())
    assert err.value.code=='LIVE_STOPPED'


def test_cache_pricing_and_eighth_success_stop(tmp_path):
    ledger=Budget(tmp_path/'usage.json','T1')
    usage={'prompt_tokens':100,'completion_tokens':20,'total_tokens':120,
           'prompt_cache_hit_tokens':64,'prompt_cache_miss_tokens':36}
    for _ in range(8):
        row=ledger.reserve(arguments());ledger.complete(row,response(usage),.1)
    assert row['cost_cny_peak_bound']==pytest.approx((64*.04+36*2+20*8)/1e6)
    assert row['cost_cny_off_peak']*2==pytest.approx(row['cost_cny_peak_bound'])
    assert ledger.data['stopped']=='REQUEST_LIMIT'


def test_first_round_cost_and_input_limits_prevent_send(tmp_path):
    ledger=Budget(tmp_path/'usage.json','T1')
    args=arguments();args['messages'][0]['content']='a'*32001
    with pytest.raises(AppError) as err:ledger.reserve(args)
    assert err.value.code=='LIVE_INPUT_LIMIT' and not ledger.data['requests']
    ledger.data['requests']=[{'reservation_cny':5,'cost_cny_peak_bound':None}]
    with pytest.raises(AppError) as err:ledger.reserve(arguments())
    assert err.value.code=='LIVE_COST_LIMIT' and ledger.data['stopped']=='COST_LIMIT'
