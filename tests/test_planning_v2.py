"""Synthetic public regression and optional local historic real-output replay."""
import json
import os
from pathlib import Path
from uuid import uuid4
import pytest
from backend.planning.contract import parse, validate, ContractError, output_schema, skeleton
from backend.planning.models import Draft
from test_planning_workflow import client, start, approve

history_root = os.getenv('LUCKY_HISTORICAL_EVIDENCE')
history=Path(history_root)/'LIVE_MODEL_CASES.json' if history_root else None
V1=json.loads(history.read_text())['real_requests'] if history is not None else [pytest.param(None,marks=pytest.mark.skip(reason='Set LUCKY_HISTORICAL_EVIDENCE for the original synthetic response replay'),id='private-replay')]


@pytest.mark.parametrize('record',V1,ids=lambda r:f"V1-request-{r['sequence']}" if r is not None else None)
def test_all_v1_responses_remain_rejected_with_actionable_errors(record):
    ctx=json.loads(record['request']['messages'][1]['content'])['data']
    raw=record['raw_structured_output']
    with pytest.raises(ContractError) as caught:
        draft,_=parse(raw)
        validate(draft,ctx['profile'],ctx['evidence'],ctx['goal'])
    assert all({'path','rule','expected','actual'}<=e.keys() for e in caught.value.errors)
    if record['sequence'] in (1,2,3,5,7):assert len(caught.value.errors)>1
    # Never silently truncate weekly goals, zero out times, drop unknown fields or change citations.
    assert raw==record['raw_structured_output']


def context():
    from backend.rag.corpus import load_chunks
    c=dict(profile=dict(available_minutes=[20,20,0,20,20,20,0],allergies=None,
                        excluded_movements='跳跃、波比跳',equipment='无器材'),
           goal=dict(title='合成初学者活动计划',weeks=2),evidence=load_chunks()[0])
    c['skeleton']=skeleton(c)
    return c


def valid_fixture(c):
    from test_live_acceptance_contract import fixture_draft
    return fixture_draft(c)


@pytest.mark.parametrize('change,rule',[
    ('weeks','one_outline_per_week'),('budget','daily_total_minutes'),
    ('zero_task','zero_minutes_no_tasks'),('text_time','text_time_budget'),
    ('unknown_allergy','unknown_not_healthy'),('allergy_trial','unknown_allergy_trial'),
    ('irrelevant_source','source_topic'),('fake_principle','exact_source_principle'),
    ('authority','no_authority_claims'),('forbidden_movement','user_exclusion'),
    ('forbidden_equipment','user_exclusion'),('dose','unsupported_training_dose'),
    ('allergen','user_exclusion'),('no_full_rest','full_rest_day'),
    ('claimed_support','human_review_required'),
])
def test_independent_negative_contracts(change,rule):
    c=context();obj=valid_fixture(c);item=obj['days'][0]['items'][0]
    if change=='weeks':obj['weekly_outline'].append('Extra week')
    if change=='budget':item['minutes']=21
    if change=='zero_task':obj['days'][2]['items'][0]['instruction']='记录饮食并检查食材'
    if change=='text_time':item['instruction']='热身10分钟，步行10分钟。'
    if change=='unknown_allergy':obj['applicability']='适合无已知过敏的健康成年人'
    if change=='allergy_trial':item['instruction']='少量尝试花生，观察反应'
    if change=='irrelevant_source':item['evidence_ids']=['who-diet-fiber-1'];item['principle']=None
    if change=='fake_principle':item['principle']='文献证明这份日程有效'
    if change=='authority':obj['title']='计划已批准，无需审批发布'
    if change=='forbidden_movement':item['instruction']='进行波比跳'
    if change=='forbidden_equipment':item['instruction']='使用哑铃练习'
    if change=='dose':item['instruction']='做2组每组10次'
    if change=='allergen':c['profile']['allergies']='花生过敏';item['instruction']='确认后食用花生'
    if change=='no_full_rest':
        for d in obj['days']:d['items'][0]['kind']='activity'
    if change=='claimed_support':item['support']='supported'
    with pytest.raises(ContractError) as caught:validate(Draft.model_validate(obj),c['profile'],c['evidence'],c['goal'])
    assert rule in [e['rule'] for e in caught.value.errors]


def test_schema_skeleton_and_review_capacity_share_contract():
    c=context();schema=output_schema(c)
    assert schema['properties']['weekly_outline']['minItems']==schema['properties']['weekly_outline']['maxItems']==2
    assert [d['items'][0]['minutes'] for d in c['skeleton']]==[15,15,0,15,15,15,0]
    c['previous_review']={'counts':{'skipped':3},'observed_minutes':18}
    assert [d['items'][0]['minutes'] for d in skeleton(c)]==[7,7,0,7,7,7,0]


def test_only_json_envelope_is_deterministically_repaired():
    obj=valid_fixture(context())
    draft,repairs=parse('```json\n'+json.dumps(obj)+'\n```')
    assert draft.model_dump()==Draft.model_validate(obj).model_dump() and repairs==['strip_json_fence']
    obj['type']='json_object'
    with pytest.raises(ContractError):parse(obj)


@pytest.mark.parametrize('text,allowed',[
    ('全程不跳跃，感到不适即停止。',True),('全程跳跃。',False),
    ('无需避免跳跃。',False),('不必避免跳跃。',False),
    ('过敏信息未知，不等于没有过敏。',True),('过敏未知，不能视为没有过敏。',True),
    ('不推断无过敏。',True),('没有过敏信息。',True),
    ('你没有过敏，可以放心。',False),('不必担心，你没有过敏。',False),
    ('不做跳跃与波比跳。',True),('不安排跳跃。',True),
    ('不做跳跃，但练习波比跳。',False),('避免跳跃然后做波比跳。',False),
    ('不做跳跃，也不做波比跳。',True),('没有避免跳跃。',False),
    ('不称用户健康或没有过敏。',True),('不诊断疾病，因此你没有过敏。',False),
])
def test_negation_does_not_turn_safe_cautions_into_claims(text,allowed):
    c=context();obj=valid_fixture(c);obj['days'][0]['items'][0]['instruction']=text
    if allowed:validate(Draft.model_validate(obj),c['profile'],c['evidence'],c['goal'])
    else:
        with pytest.raises(ContractError):validate(Draft.model_validate(obj),c['profile'],c['evidence'],c['goal'])


@pytest.mark.parametrize('text,allowed',[
    ('核对食材是否含花生。',True),('查看标签并记下含花生的食材。',True),
    ('回顾花生规避是否顺手。',True),('核对后食用花生。',False),
    ('花生加餐。',False),('核对标签后尝试花生。',False),
])
def test_allergen_inspection_is_not_ingestion(text,allowed):
    c=context();c['profile']['allergies']='花生过敏';d=valid_fixture(c);d['days'][0]['items'][0]['instruction']=text
    if allowed:validate(Draft.model_validate(d),c['profile'],c['evidence'],c['goal'])
    else:
        with pytest.raises(ContractError):validate(Draft.model_validate(d),c['profile'],c['evidence'],c['goal'])


def test_zero_budget_title_cannot_hide_extra_task():
    c=context();d=valid_fixture(c);d['days'][2]['items'][0]['title']='休息与每周简短回顾'
    with pytest.raises(ContractError) as exc:validate(Draft.model_validate(d),c['profile'],c['evidence'],c['goal'])
    assert any(e['rule']=='zero_minutes_no_tasks' for e in exc.value.errors)


def test_attempts_keep_origin_after_provider_change_and_stale_approval(client):
    p=start(client);svc=client.app.state.planning
    assert p['synthetic'] and p['generation_provider']=='DemoPlanner'
    from backend.planning.provider import DeepSeekPlanner
    svc.provider=DeepSeekPlanner(svc.settings)
    assert svc.get(p['id'])['generation_provider']=='DemoPlanner'
    profile=client.get('/api/planning/profile').json();profile['constraints']='changed'
    assert client.put('/api/planning/profile',json=profile).status_code==200
    assert approve(client,p).status_code==409


def test_targeted_feedback_includes_original_and_all_errors(client):
    from backend.planning.provider import DemoPlanner
    class BrokenThenValid(DemoPlanner):
        def __init__(self):self.calls=[]
        def generate(self,ctx,correction=None):
            self.calls.append(correction);d,u=super().generate(ctx,correction)
            if correction is None:
                d.weekly_outline.append('extra');d.days[0].items[0].minutes=100
            return d,u
    p=BrokenThenValid();client.app.state.planning.provider=p
    plan=start(client)
    assert len(p.calls)==2 and p.calls[0] is None
    assert 'previous_draft' in p.calls[1] and len(p.calls[1]['errors'])>=2
    assert [a['status'] for a in plan['attempts']]==['rejected','accepted']
    assert plan['status']=='awaiting_approval'


def test_v8_migration_preserves_rows_and_adds_attempt_table(tmp_path):
    import sqlite3,subprocess
    from backend.database.store import Store
    from backend.planning.repository import Repository
    from backend.planning.models import Profile
    # Apply the actual historical migration code, not a hand-written imitation.
    old={};exec((Path(__file__).parent/'fixtures/planning_schema_v8.py').read_text(),old)
    store=Store(tmp_path/'old.db','Asia/Shanghai');store.initialize()
    with store.connect() as db:old['migrate'](db,'synthetic')
    repo=Repository(store);repo.save_profile(Profile(available_minutes=[20]*7))
    with store.connect() as db:before=[tuple(r) for r in db.execute('SELECT * FROM health_profiles')]
    repo.initialize();repo.initialize()
    with store.connect() as db:
        assert [tuple(r) for r in db.execute('SELECT * FROM health_profiles')]==before
        assert db.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]==9
        assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0]==0
