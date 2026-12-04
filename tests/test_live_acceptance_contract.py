"""Offline transport fault injection; synthetic temp DBs, never real API calls.

V2 strengthens the V1 assertions: length is rejected, empty retrieval stops before
calling, and valid-schema authority claims are rejected. V1 results remain in the
committed V1 JSON fixtures. Fixture JSON is not model quality evidence.
"""
import json
from dataclasses import replace
from uuid import uuid4

import httpx
import pytest
from openai import OpenAI

from backend.planning.provider import DeepSeekPlanner, DemoPlanner
from test_planning_workflow import client, prepare


def fixture_draft(context):
    from backend.planning.contract import REST
    days=[]
    for day in context['skeleton']:
        item=day['items'][0]
        topic='nutrition' if item['kind']=='diet' else 'activity'
        e=next(e for e in context['evidence'] if e['topic']==topic)
        days.append({'day':day['day'],'items':[{**item,'title':'Fixture item',
            'instruction':REST if item['minutes']==0 else 'General habits; human review required.',
            'evidence_ids':[e['id']],'principle':e['text'],'support':'needs_review'}]})
    return dict(title='Deterministic transport fixture', applicability='Synthetic adults only.',days=days,
                weekly_outline=['Review the next week.']*context['goal']['weeks'],
                uncertainties=['This fixture is not a real AI output or health recommendation.'])



@pytest.mark.parametrize('mode,expected,calls',[
    ('timeout',504,1),('429',503,1),('503',503,1),
    ('bad_json',422,2),('bad_schema',422,2),('unknown_citation',422,2),
    ('no_evidence',422,0),('truncated_json',502,1),
    ('length_valid_json',502,1),('valid',201,1),('approval_claim',422,2),
])
def test_real_planner_with_fake_transport(client,monkeypatch,mode,expected,calls):
    svc=client.app.state.planning
    svc.provider=DeepSeekPlanner(replace(svc.settings,api_key='synthetic-not-a-real-key'))
    observed=[]
    def forbidden_demo(*args,**kwargs):
        raise AssertionError('Silent template fallback')
    monkeypatch.setattr(DemoPlanner,'generate',forbidden_demo)
    if mode=='no_evidence':monkeypatch.setattr(svc.evidence,'list',lambda *_:[])
    def transport(request):
        body=json.loads(request.content);observed.append(body)
        assert body['model']=='deepseek-flash'
        assert body['max_tokens']==4000 and body['response_format']=={'type':'json_object'}
        assert body['thinking']=={'type':'disabled'}
        if mode=='timeout':raise httpx.ReadTimeout('synthetic timeout',request=request)
        if mode in ('429','503'):
            return httpx.Response(int(mode),json={'error':{'message':'synthetic error','type':'rate_limit_error'}})
        data=json.loads(body['messages'][1]['content'])
        payload=fixture_draft(data['data'])
        if mode=='approval_claim':payload['title']='已审批，已发布，金币已发放（模拟恶意模型文本）'
        if mode=='bad_schema':payload['days']=[]
        if mode=='unknown_citation':payload['days'][0]['items'][0]['evidence_ids']=['nonexistent-id']
        content='{broken' if mode in ('bad_json','truncated_json') else json.dumps(payload)
        return httpx.Response(200,json={
            'id':'synthetic-completion','object':'chat.completion','created':0,'model':'deepseek-flash',
            'choices':[{'index':0,'message':{'role':'assistant','content':content},
                        'finish_reason':'length' if mode in ('length_valid_json','truncated_json') else 'stop'}],
            'usage':{'prompt_tokens':100,'completion_tokens':4000 if 'length' in mode or mode=='truncated_json' else 20,
                     'total_tokens':4100 if 'length' in mode or mode=='truncated_json' else 120}})
    def factory(**kwargs):
        assert kwargs['max_retries']==0 and kwargs['timeout']==45
        return OpenAI(**kwargs,http_client=httpx.Client(transport=httpx.MockTransport(transport)))
    monkeypatch.setattr('backend.planning.provider.OpenAI',factory)
    gid=prepare(client)
    result=client.post('/api/planning/plans',json={'goal_id':gid,'idempotency_key':str(uuid4())})
    assert result.status_code==expected,result.text
    assert len(observed)==calls
    plan=svc.list()[0]
    assert plan['status']==('needs_information' if mode=='no_evidence' else 'awaiting_approval' if expected==201 else 'failed')
    assert plan['published_version'] is None
    with svc.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]==0
        assert db.execute('SELECT COUNT(*) FROM coin_ledger').fetchone()[0]==0
    codes={'timeout':'MODEL_TIMEOUT','429':'MODEL_RATE_LIMIT','503':'MODEL_UPSTREAM',
           'no_evidence':'PLAN_EVIDENCE_REQUIRED','truncated_json':'MODEL_OUTPUT_INCOMPLETE',
           'length_valid_json':'MODEL_OUTPUT_INCOMPLETE'}
    if expected!=201:
        assert result.json()['error']['code']==codes.get(mode,'PLAN_VALIDATION')
        assert plan['runs'][-1]['error_code']==codes.get(mode,'PLAN_VALIDATION')
    if mode in ('length_valid_json','truncated_json'):
        assert plan['attempts'][0]['usage']['completion_tokens']==4000
    if mode=='approval_claim':
        assert any(e['rule']=='no_authority_claims' for e in plan['attempts'][0]['errors'])
    if calls==2:
        assert json.loads(observed[0]['messages'][1]['content'])['validation_feedback'] is None
        assert json.loads(observed[1]['messages'][1]['content'])['validation_feedback']
    # A readable failed record/checkpoint is retained. Explicit resume, no auto retry.
    assert svc.checkpoint_path.exists()
    assert client.get('/api/planning/plans/'+plan['id']).status_code==200
    if mode=='bad_json':
        first_count=len(observed)
        resumed=client.post('/api/planning/plans/'+plan['id']+'/decision',json={
            'version':0,'action':'resume','idempotency_key':str(uuid4())})
        assert resumed.status_code==422 and len(observed)==first_count+2
        assert svc.list()[0]['id']==plan['id'] and len(svc.list())==1


def test_input_context_budget_rejects_before_model(client,monkeypatch):
    svc=client.app.state.planning
    svc.provider=DeepSeekPlanner(replace(svc.settings,api_key='synthetic-not-a-real-key'))
    def forbidden(*args,**kwargs):raise AssertionError('Provider must not be constructed')
    monkeypatch.setattr('backend.planning.provider.OpenAI',forbidden)
    monkeypatch.setattr('backend.context.builder.estimate',lambda _:1_000_000)
    gid=prepare(client)
    result=client.post('/api/planning/plans',json={'goal_id':gid,'idempotency_key':str(uuid4())})
    assert result.status_code==422
    assert result.json()['error']['code']=='CONTEXT_BUDGET_EXCEEDED'
    assert svc.list()[0]['status']=='failed'


def test_missing_profile_never_calls_model(client,monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('No LLM clarification is implemented')
    monkeypatch.setattr('backend.planning.provider.OpenAI',forbidden)
    response=client.post('/api/planning/plans',json={'goal_id':str(uuid4()),'idempotency_key':str(uuid4())})
    assert response.status_code==422
    assert response.json()['error']['code']=='PLAN_INFORMATION_REQUIRED'
    assert not client.app.state.planning.list()


def test_t6_t7_seven_day_contract_template_only(client,monkeypatch):
    """T6/T7 engineering evidence ONLY, explicitly using a deterministic template."""
    from test_planning_workflow import start, approve
    original=DemoPlanner.generate
    contexts=[]
    def record(self,context,correction=None):
        contexts.append(context)
        return original(self,context,correction)
    monkeypatch.setattr(DemoPlanner,'generate',record)
    for slot,content in [('plan_preference','晚上低冲击活动'),('feedback_preference','每周简短复盘')]:
        assert client.post('/api/memories',json={'slot':slot,'content':content}).status_code==201
    plan=start(client)
    assert '晚上低冲击活动' in json.dumps(contexts[0]['memory_context'],ensure_ascii=False)
    prefix='/api/planning/plans/'+plan['id']
    plan['draft']['days'][0]['items'][0]['title']='Synthetic operator edit'
    edit=client.put(prefix+'/draft',json={'version':1,'draft':plan['draft']})
    assert edit.status_code==200 and edit.json()['version']==2
    assert approve(client,plan).status_code==409
    key=str(uuid4());edited=edit.json()
    assert approve(client,edited,key).status_code==200
    assert approve(client,edited,key).status_code==200
    assert len(contexts)==1  # Editing/approval never spends a model request.
    entries=[('complete',10,''),('skipped',0,'忙'),('rest',None,'计划休息'),
             ('partial',8,'时间不足'),('skipped',0,'太满'),('skipped',0,'简化'),('rest',None,'休息')]
    for day,(status,minutes,note) in enumerate(entries,1):
        assert client.post(prefix+'/execution',json={'day':day,'status':status,'actual_minutes':minutes,
                                                   'note':note,'version':0}).status_code==200
    review=client.post(prefix+'/review',json={'idempotency_key':str(uuid4()),'feedback':'下周减少负担，不补练。'})
    assert review.status_code==200
    data=review.json();r=data['review']
    assert r['counts']=={'complete':1,'partial':1,'rest':2,'skipped':3}
    assert r['observed_minutes']==18 and r['planned_minutes']==75
    assert r['unrecorded']==0 and r['unknown_minutes_days']==2
    assert r['reported_reasons']==['忙','时间不足','太满','简化']
    assert contexts[-1]['previous_review']['observed_minutes']==18
    assert contexts[-1]['previous_review']['counts']['skipped']==3
    assert '减少负担' in contexts[-1]['previous_review']['feedback']
    nxt=data['next_plan']
    assert nxt['status']=='awaiting_approval' and nxt['published_version'] is None
    assert sum(i['minutes'] for d in nxt['draft']['days'] for i in d['items'])==50
    assert client.get(prefix).json()['published_version']==2
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]==1
