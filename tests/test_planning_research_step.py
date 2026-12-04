"""Temporary business DB + Mock public retrieval; no paid requests in regression."""
import copy,json
from uuid import uuid4
import pytest
from test_planning_v23_nutrition import product_client
from test_planning_v23_rich import RichFixturePlanner
from backend.planning import research_step
from backend.planning.rolling import RollingPlanningService
from backend.planning.models import ResumeV22
from backend.errors import AppError

@pytest.fixture
def research_client(product_client,monkeypatch):
    monkeypatch.setenv('LUCKY_EVIDENCE_CORE_ENABLED','1');monkeypatch.setenv('LUCKY_PLANNING_RESEARCH_ENABLED','1')
    c=product_client;p=c.app.state.planning;p.evidence.initialize()
    c.put('/api/planning/profile',json=dict(age_years=34,available_minutes=[25]*7,adult_confirmed=True,general_lifestyle_confirmed=True,suitability_confirmed=True,
        structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,equipment_ids=['wall','chair','dumbbell'],experience_confirmed=True,allergy_status='known')))
    calls=[]
    paper=dict(id='MED:30558493',title='Effects of resistance training frequency on measures of muscle hypertrophy',
        text='This is a bounded test abstract, not medical evidence.',url='https://pubmed.ncbi.nlm.nih.gov/30558493/',version='fixture',
        population=dict(min_age=None,max_age=None,label='unverified'),review_status='pending',planning_eligible=False,content_scope='abstract',study_types=['Systematic Review'])
    def search(query,timeout):calls.append(('local',query));return dict(status='ok',evidence=[copy.deepcopy(paper)],collection_digest='fixture')
    def online(query,source,*args):
        calls.append((source,query))
        with p.store.connect() as db:db.execute('INSERT OR IGNORE INTO evidence_references VALUES(?,?,?,?)',(paper['id'],paper['version'],json.dumps(paper),p.repo.stamp()))
        return dict(evidence=[copy.deepcopy(paper)],external_results=1)
    monkeypatch.setattr(research_step,'local_search',search);monkeypatch.setattr(p.evidence,'research',online)
    class Recorder(RichFixturePlanner):
        contexts=[]
        def generate(self,ctx,correction=None):self.contexts.append(copy.deepcopy(ctx));return super().generate(ctx,correction)
    p.provider=Recorder()
    return c,calls,paper


def start(c,title='训练频率系统综述',**changes):
    r=c.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',primary_domain='activity',focus='strength',title=title)|changes);assert r.status_code==201,r.text
    request=dict(goal_id=r.json()['id'],start_date='2026-11-10',idempotency_key=str(uuid4()))
    r=c.post('/api/planning/rolling/cycles',json=request);assert r.status_code==201,r.text
    return r.json(),request


def test_research_enters_real_graph_and_planner_without_promotion(research_client):
    c,calls,paper=research_client;cycle,request=start(c)
    assert [k for k,_ in calls]==['local','europe_pmc']
    assert cycle['status']=='needs_review' and cycle['published_version'] is None
    ctx=c.app.state.planning.provider.contexts[0]
    assert ctx['research']['references'][0]['planning_eligible'] is False
    assert paper['id'] not in {s['id'] for s in ctx['evidence']}
    assert 'specific_action_evidence_insufficient' in ctx['research']['review_reasons']
    assert c.post('/api/planning/rolling/cycles',json=request).json()['id']==cycle['id']
    assert len(calls)==2 and len(c.app.state.planning.provider.contexts)==1
    assert cycle['latest_draft']['research']['references'][0]['assessment']['individual_suitability']=='pending'


def test_basic_candidate_stays_offline(research_client):
    c,calls,_=research_client;cycle,_=start(c,'一般成年人力量习惯')
    assert not calls and cycle['status']=='awaiting_approval'
    assert cycle['latest_draft']['research'] is None


def test_explicit_requirement_survives_short_title(research_client):
    c,calls,_=research_client
    cycle,_=start(c,'力量习惯',evidence_requirement='research',research_question='training frequency systematic review')
    assert len(calls)==2 and cycle['latest_draft']['research']['routing']['reason']=='explicit_research_intent'


def test_outage_is_bounded_and_visible_not_demo_fallback(research_client,monkeypatch):
    c,calls,_=research_client
    def unavailable(query,source,*args):calls.append((source,query));raise AppError(503,'LITERATURE_UNAVAILABLE','injected unavailable')
    monkeypatch.setattr(c.app.state.planning.evidence,'research',unavailable)
    cycle,_=start(c);receipt=cycle['latest_draft']['research']
    assert [k for k,_ in calls]==['local','europe_pmc','pubmed']
    assert 'online_evidence_unavailable_or_empty' in receipt['review_reasons']
    assert cycle['status']=='needs_review'


def test_population_retracted_protocol_references_do_not_qualify_actions():
    source=dict(population=dict(min_age=65,max_age=None),text='abstract',review_status='pending',planning_eligible=False,content_scope='abstract')
    assert research_step.qualify(source,{'age_years':34})['disposition']=='excluded_from_action'
    for change in (dict(retracted=True),dict(publication_stage='protocol'),dict(text='')):
        assert research_step.qualify(source|change,{'age_years':70})['disposition']=='excluded_from_action'


def test_source_change_invalidates_draft_and_edit_cannot_clear_gate(research_client):
    c,_,paper=research_client;cycle,_=start(c);p=c.app.state.planning
    r=c.put(f"/api/planning/rolling/cycles/{cycle['id']}/slots",json=dict(version=cycle['version'],expected_cycle_revision=cycle['revision'],idempotency_key=str(uuid4()),output=dict(selections=cycle['latest_draft']['selections']),feedback='synthetic edit'))
    assert r.status_code==200,r.text
    assert r.json()['status']=='needs_review' and r.json()['latest_draft']['research']
    with p.store.connect() as db:
        body=json.loads(db.execute('SELECT body FROM evidence_references WHERE id=?',(paper['id'],)).fetchone()[0]);body['text']='Changed abstract'
        db.execute('UPDATE evidence_references SET body=? WHERE id=?',(json.dumps(body),paper['id']))
    refreshed=c.get(f"/api/planning/rolling/cycles/{cycle['id']}").json()
    assert refreshed['stale'] and refreshed['latest_draft'] is None


def test_restart_resume_reuses_receipt_and_candidate(research_client):
    c,calls,_=research_client;cycle,_=start(c);p=c.app.state.planning
    before=len(p.provider.contexts)
    result=RollingPlanningService(p).resume(cycle['operation']['id'],ResumeV22(idempotency_key=uuid4(),expected_operation_revision=cycle['operation']['revision']))
    assert result['id']==cycle['id'] and len(calls)==2 and len(p.provider.contexts)==before


def test_research_commit_survives_checkpoint_boundary_failure(research_client,monkeypatch):
    c,calls,_=research_client
    original=RollingPlanningService.research_node
    injected=[]
    def fail_once(self,state):
        value=original(self,state)
        if not injected:injected.append(True);raise RuntimeError('after business receipt, before checkpoint save')
        return value
    monkeypatch.setattr(RollingPlanningService,'research_node',fail_once)
    goal=c.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',title='训练频率系统综述',primary_domain='activity',focus='strength')).json()
    r=c.post('/api/planning/rolling/cycles',json=dict(goal_id=goal['id'],start_date='2026-11-10',idempotency_key=str(uuid4())))
    assert r.status_code==500
    cycle=c.get('/api/planning/rolling/cycles').json()[0];op=cycle['operation']
    assert op['calls_reserved']==0 and len(calls)==2
    resumed=RollingPlanningService(c.app.state.planning).resume(op['id'],ResumeV22(idempotency_key=uuid4(),expected_operation_revision=op['revision']))
    assert resumed['status']=='needs_review' and len(calls)==2
    assert len(c.app.state.planning.provider.contexts)==1


def test_core_source_interpretation_is_reviewed_not_unknown(research_client):
    c,_,_=research_client;p=c.app.state.planning
    class CoreNotes(RichFixturePlanner):
        def generate(self,context,correction=None):
            output,usage=super().generate(context,correction)
            return output.model_copy(update={'research_notes':[__import__('backend.planning.rich',fromlist=['ResearchNote']).ResearchNote(source_ids=['nhs-strength-v23'],observation='来源是一般动作笔记。',limitations='不是个人剂量或安全确认。')]}),usage
    p.provider=CoreNotes();cycle,_=start(c,'一般成年人力量习惯')
    assert cycle['status']=='needs_review' and cycle['latest_draft']['research']['planner_notes']
    assert cycle['latest_draft']['research']['online_attempts']==[]


def test_research_context_compacts_excerpts_without_promoting_eligibility():
    from backend.rag.research_context import tool_result,planner_receipt
    source=dict(id='MED:1',title='Unverified research',text='中文长摘要。'*3000,review_status='pending',planning_eligible=False,population=dict(min_age=65,max_age=None),content_scope='abstract',full_text_read=False,study_types=['Protocol'],publication_stage='protocol',limitations=['Not individual support'])
    compact=tool_result(dict(retrieval_route='online_research',evidence=[source]*6))
    assert len(compact['evidence'])==4 and len(compact['evidence'][0]['text'])==700
    assert compact['evidence'][0]['publication_stage']=='protocol' and not compact['evidence'][0]['planning_eligible']
    assert compact['evidence'][0]['content_scope']=='research_excerpt' and compact['evidence'][0]['source_content_scope']=='abstract'


def test_compacted_research_remains_renderable_as_actual_citation():
    from backend.rag.research_context import tool_result
    from backend.agent.runtime import grounded_reply
    original=dict(id='MED:30558493',title='Source title',organization='PubMed',url='https://pubmed.ncbi.nlm.nih.gov/30558493/',section='Abstract',published='2019',kb_version='pubmed-v23',text='abstract '*1000,review_status='pending',planning_eligible=False)
    retained=tool_result(dict(retrieval_route='online_research',evidence=[original]))['evidence'][0]
    reply,sources,status=grounded_reply('参考摘要 [资料:MED:30558493]',{retained['id']:retained},True,False)
    assert status=='cited' and sources[0]['organization']=='PubMed'
    assert sources[0]['excerpt']==original['text'][:700]


def test_source_refresh_allows_fresh_explicit_generation_not_stale_replay(research_client):
    c,calls,paper=research_client;cycle,_=start(c);p=c.app.state.planning
    with p.store.connect() as db:
        body=json.loads(db.execute('SELECT body FROM evidence_references WHERE id=?',(paper['id'],)).fetchone()[0]);body['limitations']=['New uncertainty']
        db.execute('UPDATE evidence_references SET body=? WHERE id=?',(json.dumps(body),paper['id']))
    data=dict(base_version=cycle['version'],expected_cycle_revision=cycle['revision'],idempotency_key=str(uuid4()))
    r=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations',json=data)
    assert r.status_code==200,r.text
    assert r.json()['version']==2 and not r.json()['stale']
    assert len(calls)==4
    # A different key with the same current facts replays that fresh candidate.
    data['base_version']=2;data['idempotency_key']=str(uuid4())
    replay=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations',json=data)
    assert replay.status_code==200 and replay.json()['version']==2 and len(calls)==4


def test_knowledge_tool_online_route_uses_same_bounded_excerpt(research_client,monkeypatch):
    import asyncio
    c,_,paper=research_client
    class Local:
        async def search(self,*args,**kwargs):return dict(status='insufficient',evidence=[])
        async def close(self):pass
    c.app.state.agent.knowledge=Local()
    def research(*args,**kwargs):
        return dict(retrieval_route='online_research',external_results=1,evidence=[paper|dict(text='long abstract '*4000,organization='PubMed',section='Abstract',published='2019',kb_version='fixture')])
    monkeypatch.setattr(c.app.state.planning.evidence,'research',research)
    result=asyncio.run(c.app.state.agent.tool('search_health_knowledge',json.dumps(dict(query='training frequency systematic review')),{'question':'查系统综述'}))
    assert len(result['evidence'][0]['text'])==700 and result['evidence'][0]['content_scope']=='research_excerpt'
    assert result['evidence'][0]['review_status']=='pending' and result['evidence'][0]['organization']=='PubMed'


def test_withheld_research_reply_keeps_saved_intake_discoverable(research_client):
    from test_backend import FakeProvider,call,tool_message
    c,_,_=research_client
    c.app.state.agent.provider=FakeProvider([
        tool_message(call('get_planning_context','{}')),
        tool_message(call('research_literature',json.dumps(dict(query='training frequency systematic review')))),
        tool_message(call('propose_plan',json.dumps(dict(mode='create',title='训练频率研究',primary_domain='activity',focus='strength',start_date='2026-11-10',evidence_requirement='research')))),
        {'role':'assistant','content':'需求已保存，请确认卡片。'}])
    r=c.post('/api/chat',json={'message':'查训练频率系统综述并保存七日计划需求'})
    assert r.status_code==200,r.text
    body=r.json()
    assert body['evidence_status']=='invalid_citation' and body['sources']==[]
    assert body['actions'][0]['type']=='plan_intake' and '计划需求已保存' in body['reply']
    assert '未采用这段解读' in body['reply']
    assert c.get('/api/planning/rolling/cycles').json()==[]
