"""Evidence changes use temporary synthetic stores and public MockTransport only."""
import asyncio,copy,json
from pathlib import Path
from uuid import uuid4
import httpx,pytest
from backend.rag.corpus import config,load_chunks
from backend.rag.routing import route,public_query
from backend.rag.support import EvidenceClaim,evaluate_claim,coverage_check
from backend.errors import AppError
from test_planning_v23_nutrition import product_client
from test_backend import FakeProvider,call,tool_message

@pytest.fixture
def expanded(monkeypatch):
    monkeypatch.setenv('LUCKY_EVIDENCE_CORE_ENABLED','1')


def test_legacy_collection_remains_14_and_core_is_versioned(expanded,monkeypatch):
    chunks,digest=load_chunks();assert len(chunks)==38 and len({c['document_id'] for c in chunks})==13
    assert len({c['id'] for c in chunks})==38
    assert all(c['human_health_review']=='pending' for c in chunks)
    papers=[c for c in chunks if c.get('pmid')]
    assert len(papers)==3 and all(c['review_status']=='pending' and not c['planning_eligible'] for c in papers)
    assert all(c.get('population') and c['content_scope'] and c['source_check'] for c in chunks)
    monkeypatch.delenv('LUCKY_EVIDENCE_CORE_ENABLED');assert len(load_chunks()[0])==14


def test_routing_is_on_demand_not_all_queries_online():
    assert route('查力量训练系统综述',{'status':'ok'})['route']=='online_research'
    assert route('一般步行建议',{'status':'ok'})['route']=='local_only'
    assert route('补水',{'status':'insufficient'})['reason']=='local_evidence_insufficient'
    assert route('睡眠',{'status':'unavailable'})['route']=='local_only'
    assert route('诊断我是否患病',{'status':'insufficient'})['route']=='local_only'

@pytest.mark.parametrize('query',['我的姓名和健康记录','my medical record','name@example.org','{"age":34}','13812345678'])
def test_private_queries_not_sent_online(query):
    with pytest.raises(AppError) as exc:public_query(query)
    assert exc.value.code=='RESEARCH_PRIVACY'


def test_coverage_never_approves_semantic_support():
    assert not coverage_check('肌肥大训练频率',[{'support_topics':['strength']}])['covered']
    assert coverage_check('训练频率',[{'support_topics':['training_frequency']}])['semantic_entailment']=='pending'


def source():
    return dict(id='source',text='一般成人可进行力量活动。',topic='activity',review_status='source_note',
        content_scope='curated_guideline_note',support_topics=['strength'],population=dict(min_age=18,max_age=64,label='成人'))


def test_false_citation_quote_scope_population_and_retraction():
    s=source();c=EvidenceClaim(text='这种食物治疗疾病',source_ids=['source'],topic='nutrition',support_quote='不存在的片段')
    assert 'claim_topic_mismatch' in evaluate_claim(c,[s],{'age_years':34})['hard_errors']
    c=EvidenceClaim(text=s['text'],source_ids=['source'],topic='activity',support_quote=s['text'],claim_type='source_excerpt')
    good=evaluate_claim(c,[s],{'age_years':34});assert good['status']=='source_excerpt_only' and good['human_health_review']=='pending'
    assert 'population_mismatch' in evaluate_claim(c,[s],{'age_years':70})['hard_errors']
    assert 'source_retracted' in evaluate_claim(c,[s|{'retracted':True}],{'age_years':34})['hard_errors']
    c=c.model_copy(update={'text':'所以你应该每周练七次','claim_type':'individual_recommendation'})
    assert set(evaluate_claim(c,[s])['review_issues'])>={'claim_entailment_unverified','individual_suitability_pending'}


def test_pending_abstract_never_promoted_by_initialization(product_client,expanded):
    planning=product_client.app.state.planning;planning.evidence.initialize()
    papers=[s for s in planning.evidence.list() if s['id'].startswith('paper-')]
    assert len(papers)==3 and all(s['review_status']=='pending' and not s['planning_eligible'] for s in papers)
    planning.evidence.initialize();assert len([s for s in planning.evidence.list() if s['id'].startswith('paper-')])==3


def test_plan_generation_remains_offline_and_snapshot_excludes_pending(product_client,expanded,monkeypatch):
    from test_planning_v23_rich import rich_ready
    # Public HTTP is forbidden: a seven-day candidate must not silently research.
    def blocked(*a,**k):raise AssertionError('planning must not perform online HTTP')
    monkeypatch.setattr(httpx.Client,'send',blocked)
    product_client.app.state.planning.evidence.initialize()
    cycle=rich_ready(product_client)
    assert cycle['published_version'] is None
    selected=cycle['latest_draft']['input_snapshot']
    text=json.dumps(selected,ensure_ascii=False)
    assert 'paper-30558493' not in text and 'paper-34757594' not in text


def test_research_import_stays_pending_outside_index(product_client,expanded):
    def handler(r):return httpx.Response(200,json={'resultList':{'result':[dict(id='987654321',source='MED',title='A real-index-shaped fixture',pubYear='2026',abstractText='Fixture only.',pubTypeList={'pubType':['Systematic Review']})]}})
    before=load_chunks()[1]
    result=product_client.app.state.planning.evidence.research('public review',transport=httpx.MockTransport(handler))
    assert result['index_ingestion']=='not_performed' and result['planning_promotion']=='not_performed'
    paper=next(s for s in result['evidence'] if s['id']=='MED:987654321')
    assert paper['review_status']=='pending' and not paper['planning_eligible']
    assert load_chunks()[1]==before


def test_expanded_chat_routes_local_research_query_and_keeps_scope(product_client,expanded,monkeypatch):
    from backend.planning.research import provenance
    c=product_client;seen=[]
    class Knowledge:
        async def search(self,query,method='vector',profile=None):return {'status':'insufficient','evidence':[]}
        async def close(self):pass
    c.app.state.agent.knowledge=Knowledge()
    def research(query,*args):
        seen.append(query)
        record=provenance(dict(id='MED:42',title='Fixture systematic review',url='https://pubmed.ncbi.nlm.nih.gov/42/',
            text='Fixture abstract about frequency.',study_types=['Systematic Review'],year='2026',section='Abstract',content_scope='abstract',review_status='pending'))
        return dict(evidence=[record],external_results=1,retrieval_route='online_research')
    monkeypatch.setattr(c.app.state.planning.evidence,'research',research)
    c.app.state.agent.provider=FakeProvider([tool_message(call('search_health_knowledge','{"query":"training frequency systematic review"}')),
        {'role':'assistant','content':'摘要结果仍需核对。[资料:MED:42]'}])
    r=c.post('/api/chat',json={'message':'帮我找力量训练系统综述'})
    assert r.status_code==200,r.text
    body=r.json();assert len(seen)==1 and body['evidence_status']=='needs_review'
    assert body['sources'][0]['content_scope']=='abstract' and body['sources'][0]['support_review']['human_health_review']=='pending'


def test_no_tool_research_answer_cannot_pretend_search(product_client,expanded):
    product_client.app.state.agent.provider=FakeProvider([{'role':'assistant','content':'我已经检索最新研究，结论非常确定。'}])
    body=product_client.post('/api/chat',json={'message':'帮我找最新研究'}).json()
    assert body['evidence_status']=='insufficient' and '尚未完成' in body['reply']


def test_specific_plan_without_curated_support_blocks_provider(product_client,expanded):
    c=product_client
    c.app.state.planning.evidence.initialize()
    c.put('/api/planning/profile',json=dict(age_years=34,available_minutes=[20]*7,adult_confirmed=True,general_lifestyle_confirmed=True,
        suitability_confirmed=True,structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,experience_confirmed=True)))
    goal=c.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',title='肌肥大训练频率',primary_domain='activity',focus='strength')).json()
    class NeverCalled:
        synthetic=True
        def generate(self,*args,**kwargs):raise AssertionError('Insufficient evidence must block Provider')
    c.app.state.planning.provider=NeverCalled()
    r=c.post('/api/planning/rolling/cycles',json=dict(goal_id=goal['id'],start_date='2026-11-10',idempotency_key=str(uuid4())))
    assert r.status_code==201,r.text
    assert r.json()['status']=='needs_information' and r.json()['latest_draft'] is None
    assert r.json()['error_code']=='PLAN_EVIDENCE_REQUIRED'


def test_publication_identifiers_survive_pubmed_xml():
    from backend.planning.research import PubMedClient
    def handler(request):
        if request.url.path.endswith('esearch.fcgi'):return httpx.Response(200,json={'esearchresult':{'idlist':['42']}})
        return httpx.Response(200,text='<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>42</PMID><Article><ArticleTitle>Fixture review</ArticleTitle><AuthorList><Author><ForeName>A</ForeName><LastName>Researcher</LastName></Author></AuthorList></Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.fixture/test</ArticleId><ArticleId IdType="pmc">PMC42</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>')
    record=PubMedClient(httpx.MockTransport(handler)).search('strength research')[0]
    assert record['doi']=='10.fixture/test' and record['pmcid']=='PMC42' and record['authors']==['A Researcher']
    assert record['human_health_review']=='pending'


def test_claim_check_endpoint_keeps_research_pending(product_client):
    r=product_client.post('/api/planning/product/evidence/check',json=dict(text='个体处方',topic='activity',source_ids=['unknown-id']))
    assert r.status_code==200
    assert r.json()['status']=='rejected' and 'unknown_source_id' in r.json()['hard_errors']
    assert r.json()['human_health_review']=='pending'


def test_high_cosine_does_not_override_weak_reranker(expanded):
    from types import SimpleNamespace
    from backend.rag.engine import Engine
    class Vector(list):
        def tolist(self):return list(self)
    class Embed:
        def encode(self,*a,**k):return Vector([1.0])
    class Collection:
        def query(self,**kw):return {'ids':[['s']],'distances':[[.05]]}
    class Reranker:
        score=.01
        def predict(self,*a,**k):return [self.score]
    engine=Engine.__new__(Engine)
    engine.cfg=SimpleNamespace(kb_version='health-v27-test',candidate_k=12,top_k=3,min_similarity=.45,
        min_top_rerank_score=.2,embedding=SimpleNamespace(query_prefix=''),reranker=SimpleNamespace(mode='cross_encoder'))
    engine.chunks=[dict(id='s',text='一般力量训练',support_topics=['strength'])];engine.by_id={'s':engine.chunks[0]}
    engine.search_texts={'s':'一般力量训练'};engine.embed=Embed();engine.collection=Collection();engine.reranker=Reranker();engine.digest='synthetic'
    result=engine.search('力量训练',method='hybrid_reranker')
    assert result['status']=='insufficient' and result['rejection_reason']=='weak_reranker_match'
    assert not result['evidence']
    engine.reranker.score=.95
    assert engine.search('力量训练',method='hybrid_reranker')['status']=='ok'


def test_reading_population_research_is_not_individual_application():
    from backend.rag.routing import population_filter
    from backend.rag.support import review_citations
    older=source()|{'population':dict(min_age=65,max_age=None,label='65岁及以上')}
    profile={'age_years':34,'adult_confirmed':True}
    assert population_filter(profile,research=True) is None
    assert 'population_mismatch' in review_citations('力量活动',[older],population_filter(profile))['issues']
    info=review_citations('老年力量系统综述',[older],population_filter(profile,research=True))
    assert info['human_health_review']=='pending' and 'claim_entailment_unverified' in info['issues']


def test_research_fusion_does_not_promote_local_pending_paper(product_client,expanded):
    paper=next(c for c in load_chunks()[0] if c['id']=='paper-30558493-abstract-note-1')
    transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'resultList':{'result':[]}}))
    result=product_client.app.state.planning.evidence.research('training frequency',hybrid={'status':'ok','evidence':[paper]},transport=transport)
    found=next(c for c in result['evidence'] if c['id']==paper['id'])
    assert found['review_status']=='pending' and not found['planning_eligible']
    assert found['content_scope']=='authored_abstract_note'
