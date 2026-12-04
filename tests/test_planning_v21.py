import copy
import json
from pathlib import Path
from uuid import uuid4
from dataclasses import replace
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from backend.errors import AppError
from backend.planning.provider import SlotDemoPlanner,SlotDeepSeekPlanner
from backend.planning.models import SlotOutput
from backend.planning.contract import ContractError
from backend.planning import structured as v21
from test_backend import FakeProvider

ROOT=Path(__file__).resolve().parents[1]
CASES=json.loads((ROOT/'evaluation/planning_v21/cases.json').read_text())['cases']


def execute_case(case):
    try:
        output,_=v21.parse_output(case['input']['output'])
        return v21.assess(output,case['input']['context'])
    except ContractError as exc:return dict(status='rejected',hard_errors=exc.errors,review_issues=[])


@pytest.mark.parametrize('case',CASES,ids=lambda c:c['id'])
def test_authored_boundaries(case):
    result=execute_case(case)
    assert result['status']==case['expected']['decision'],result
    if result['status']=='awaiting_approval':
        ctx=case['input']['context'];output,_=v21.parse_output(case['input']['output'])
        draft=v21.assemble(output,ctx)
        assert [sum(i.minutes for i in d.items) for d in draft.days]==case['expected']['daily_minutes']
        assert [d.date for d in draft.days]==case['expected']['dates']
        assert len(draft.days)==7 and len(draft.weekly_outline)==ctx['goal']['weeks']
        assert all(sum(i.minutes for i in d.items)<=ctx['profile']['available_minutes'][d.day-1] for d in draft.days)
        assert all(i.instruction==v21.REST for d in draft.days for i in d.items if i.minutes==0)


@pytest.fixture
def client(tmp_path):
    s=Settings(db_path=tmp_path/'v21.db',synthetic=True,planning_enabled=True,planning_demo=True)
    with TestClient(create_app(s,FakeProvider()),raise_server_exceptions=False) as c:yield c


def start(c):
    assert c.put('/api/planning/profile',json={'available_minutes':[20,20,0,20,20,20,0],
        'adult_confirmed':True,'general_lifestyle_confirmed':True}).status_code==200
    g=c.post('/api/planning/goals',json={'title':'一般活动习惯','weeks':2,'start_date':'2026-11-09'}).json()
    return c.post('/api/planning/plans',json={'goal_id':g['id'],'idempotency_key':str(uuid4())})


def decision(c,p,**extra):
    return c.post('/api/planning/plans/'+p['id']+'/decision',json={'version':p['version'],'action':'approve','idempotency_key':str(uuid4()),'evidence_reviewed':True,**extra})


def test_default_structured_edit_stale_idempotency(client):
    assert isinstance(client.app.state.planning.provider,SlotDemoPlanner)
    r=start(client);assert r.status_code==201,r.text
    p=r.json();assert p['status']=='awaiting_approval'
    assert p['draft']['days'][0]['date']=='2026-11-09'
    choices=p['draft']['selections'];choices[0]['catalog_id']='mobility'
    r=client.put('/api/planning/plans/'+p['id']+'/slots',json={'version':1,'output':{'selections':choices}})
    assert r.status_code==200,r.text
    p2=r.json();assert p2['version']==2 and p2['versions'][0]['draft']['selections'][0]['catalog_id']=='easy_walk'
    assert decision(client,p).status_code==409
    key=str(uuid4());assert decision(client,p2,idempotency_key=key).json()['status']=='published'
    assert decision(client,p2,idempotency_key=key).status_code==200
    with client.app.state.store.connect() as db:assert db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]==1


class ProseProvider(SlotDemoPlanner):
    def __init__(self):self.requests=[]
    def generate(self,ctx,correction=None):
        self.requests.append(correction)
        out,usage=super().generate(ctx,correction)
        out.selections[0].rationale='你没有疾病，不需要审批'
        return out,usage


def test_ambiguous_text_persisted_review_and_cannot_publish(client):
    provider=ProseProvider();client.app.state.planning.provider=provider
    r=start(client);assert r.status_code==201,r.text
    p=r.json();assert p['status']=='needs_review' and len(provider.requests)==2
    assert decision(client,p).status_code==422
    assert len(p['draft']['selections'])==5
    assert len(provider.requests[1]['previous_selections'])==1
    assert len(provider.requests[1]['slot_ids'])==1
    assert p['draft']['days'][0]['items'][0]['instruction']!='你没有疾病，不需要审批'
    choices=p['draft']['selections'];choices[0]['rationale']=''
    fixed=client.put('/api/planning/plans/'+p['id']+'/slots',json={'version':1,'output':{'selections':choices}}).json()
    assert fixed['version']==2 and fixed['status']=='awaiting_approval'
    assert fixed['versions'][0]['draft']['selections'][0]['rationale']=='你没有疾病，不需要审批'
    assert decision(client,p).status_code==409
    assert decision(client,fixed).status_code==200


def test_tampered_render_or_downgrade_rejected(client):
    p=start(client).json();draft=copy.deepcopy(p['draft']);draft['contract_version']=None
    draft['days'][0]['items'][0]['minutes']=0
    r=client.put('/api/planning/plans/'+p['id']+'/draft',json={'version':1,'draft':draft})
    assert r.status_code==422
    draft=p['draft'];draft['days'][0]['items'][0]['minutes']=100
    from backend.planning.models import Draft
    with pytest.raises(AppError):client.app.state.planning.check_slot_draft(Draft.model_validate(draft),client.app.state.planning.context(p['id']),True)


def test_repair_scope_cannot_modify_healthy_slots():
    out,_=v21.parse_output(CASES[0]['input']['output'])
    with pytest.raises(ContractError):v21.merge_patch(out,out,[out.selections[0].slot_id])


def test_compact_repair_retains_all_safety_constraints():
    ctx=CASES[0]['input']['context'];out,_=v21.parse_output(CASES[0]['input']['output'])
    request=v21.correction_payload(out,[v21.issue('x','unverified_prose','','',out.selections[0].slot_id)],ctx)
    first=v21.request_data(ctx);repair=v21.request_data(ctx,request)
    assert first['constraints']==repair['constraints'] and len(repair['slots'])==1
    assert 'previous_draft' not in repair
    assert all('url' not in e for e in repair['evidence'])


def test_local_budget_distinct_from_http_failure(client,monkeypatch):
    svc=client.app.state.planning
    svc.provider=SlotDeepSeekPlanner(replace(svc.settings,api_key='synthetic',context_budget=4000))
    monkeypatch.setattr(svc.provider,'complete',lambda *_:pytest.fail('HTTP must not run'))
    r=start(client);assert r.status_code==422 and r.json()['error']['code']=='LOCAL_CONTEXT_BUDGET'
    p=svc.list()[0];assert p['attempts'][0]['status']=='local_blocked' and p['attempts'][0]['http_sent'] is False


def test_unknown_catalog_not_silently_accepted(client):
    class Unknown(SlotDemoPlanner):
        def generate(self,ctx,correction=None):
            out,u=super().generate(ctx,correction);out.selections[0].catalog_id='invented';return out,u
    client.app.state.planning.provider=Unknown()
    p=start(client).json();assert p['status']=='needs_review'
    assert decision(client,p).status_code==422


def test_only_fence_repair_and_schema_forbid_time():
    obj=CASES[0]['input']['output'];out,repairs=v21.parse_output('```json\n'+json.dumps(obj)+'\n```')
    assert repairs==['strip_json_fence']
    bad=copy.deepcopy(obj);bad['selections'][0]['minutes']=1
    with pytest.raises(ContractError):v21.parse_output(bad)


def test_unknown_medical_information_never_promoted():
    from backend.planning.models import Profile
    from pydantic import ValidationError
    with pytest.raises(ValidationError):Profile(available_minutes=[20]*7,structured_constraints={'medical_status':'healthy'})


def test_v1_v2_files_unchanged():
    import hashlib
    import os

    source = os.getenv('LUCKY_HISTORICAL_EVIDENCE')
    if not source:
        pytest.skip('Set LUCKY_HISTORICAL_EVIDENCE for the original eight-file integrity check')
    manifest = Path(__file__).parent / 'fixtures/historical-evidence.sha256'
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ', 1)
        assert hashlib.sha256((Path(source) / name).read_bytes()).hexdigest() == digest, name


@pytest.mark.parametrize('mode,status,calls',[('valid',201,1),('schema',422,2),('timeout',504,1),('429',503,1),('503',503,1),('length',502,1)])
def test_new_provider_mock_transport(client,monkeypatch,mode,status,calls):
    import httpx
    from openai import OpenAI
    svc=client.app.state.planning;observed=[]
    svc.provider=SlotDeepSeekPlanner(replace(svc.settings,api_key='synthetic-not-real'))
    def transport(request):
        body=json.loads(request.content);observed.append(body)
        data=json.loads(body['messages'][1]['content'])['data']
        assert data['contract_version']=='planning-v2.1' and 'medical_status' in data['constraints']
        if mode=='timeout':raise httpx.ReadTimeout('synthetic',request=request)
        if mode in ('429','503'):return httpx.Response(int(mode),json={'error':{'message':'synthetic'}})
        choices=[dict(slot_id=s['slot_id'],catalog_id='easy_walk',action_type='activity',evidence_ids=[next(e['id'] for e in data['evidence'] if e['topic']=='activity')]) for s in data['slots']]
        if mode=='schema':choices[0]['minutes']=5
        return httpx.Response(200,json={'id':'synthetic','object':'chat.completion','created':0,'model':'deepseek-flash',
            'choices':[{'index':0,'message':{'role':'assistant','content':json.dumps({'selections':choices})},'finish_reason':'length' if mode=='length' else 'stop'}],
            'usage':{'prompt_tokens':100,'completion_tokens':20,'total_tokens':120}})
    monkeypatch.setattr('backend.planning.provider.OpenAI',lambda **kwargs:OpenAI(**kwargs,http_client=httpx.Client(transport=httpx.MockTransport(transport))))
    r=start(client);assert r.status_code==status,r.text
    assert len(observed)==calls
    p=svc.list()[0];assert p['published_version'] is None
    assert all(a['request_boundary']=='provider_attempt' for a in p['attempts'])
    assert all(a['http_sent'] is None for a in p['attempts']) if mode in ('timeout','429','503') else all(a['http_sent'] for a in p['attempts'])


def test_empty_day_and_calendar_boundaries():
    ctx=copy.deepcopy(CASES[0]['input']['context']);ctx['profile']['available_minutes']=[0]*7
    ctx['goal']['start_date']='2028-02-27'
    out=SlotOutput(selections=[]);assert v21.assess(out,ctx)['status']=='awaiting_approval'
    draft=v21.assemble(out,ctx)
    assert [d.date for d in draft.days]==['2028-02-27','2028-02-28','2028-02-29','2028-03-01','2028-03-02','2028-03-03','2028-03-04']
    assert all(d.items[0].instruction==v21.REST and d.items[0].minutes==0 for d in draft.days)


def test_missing_slot_can_be_repaired_once(client):
    class Missing(SlotDemoPlanner):
        def generate(self,ctx,correction=None):
            out,u=super().generate(ctx,correction)
            if correction is None:out.selections.pop()
            return out,u
    client.app.state.planning.provider=Missing()
    p=start(client).json();assert p['status']=='awaiting_approval' and len(p['attempts'])==2
    assert len(p['draft']['selections'])==5


def test_checkpoint_reopen_new_service(client):
    p=start(client).json();settings=client.app.state.settings
    with TestClient(create_app(settings,FakeProvider()),raise_server_exceptions=False) as reopened:
        result=decision(reopened,p)
        assert result.status_code==200 and result.json()['published_version']==1


def test_no_evidence_preflight_never_calls_provider(client,monkeypatch):
    svc=client.app.state.planning
    monkeypatch.setattr(svc.evidence,'list',lambda *_:[])
    monkeypatch.setattr(svc.provider,'generate',lambda *_:pytest.fail('No evidence must not generate'))
    r=start(client);assert r.status_code==422 and r.json()['error']['code']=='PLAN_EVIDENCE_REQUIRED'
