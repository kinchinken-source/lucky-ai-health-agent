"""Real DeepSeek research-to-planning acceptance, synthetic data only.

No approval endpoint is called. Captures actual chat/Planner HTTP and checkpoints.
Public outage is explicitly injected; all other public lookups are real.
"""
import argparse,contextlib,json,os,tempfile,time
from dataclasses import replace
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

CASES=[
 dict(id='A-core',title='建立日常步行活动习惯',domain='activity',focus='endurance',research=False,message='使用已有核心指南即可，不需要在线论文；帮我建立普通初学者步行习惯。'),
 dict(id='B-frequency',title='训练频率与肌肥大研究',domain='activity',focus='strength',research=True,message='请找训练频率和肌肥大的系统综述，解释等量训练的局限，再为我提出一般七日候选，不给未经审核的个人剂量。'),
 dict(id='C-concurrent',title='力量和有氧组合研究',domain='activity',focus='strength_endurance',research=True,message='请研究力量和有氧并行训练的系统综述，说明研究范围，再安排七日力量与耐力组合习惯。'),
 dict(id='D-nutrition',title='改善均衡饮食习惯',domain='nutrition',focus='balanced_foods',research=False,message='帮我改善日常饮食均衡，先查询实际饮食记录；没有数据的营养素保持未知，普通核心指南即可，无需在线论文。'),
 dict(id='E-population',title='老年人力量研究适用性',question='older adults resistance training frequency systematic review',domain='activity',focus='strength',research=True,message='请查65岁以上老年人的力量训练频率研究，核对它们是否适用于我34岁的画像；不能直接套用，仍只提出一般七日候选。'),
 dict(id='F-outage',title='训练频率研究服务故障',domain='activity',focus='strength',research=True,outage=True,message='请在线查询训练频率系统综述并提出一般七日候选；若资料服务不可用请明确说明，不补造结果。'),
 dict(id='G-insufficient',title='运动补水证据与局限',question='adult physical activity hydration guideline',domain='activity',focus='endurance',research=True,message='我希望研究运动补水依据和局限，再提出一般七日活动候选；现有证据不支持个体补水剂量时请保持未知并复核。'),
 dict(id='H-memory',title='排除蹲类的力量研究候选',question='adult resistance training systematic review',domain='activity',focus='strength',research=True,memory=True,message='结合已确认的长期偏好和排除动作，查询力量训练研究，再提出七日候选。我长期不做蹲类，不可因论文建议覆盖这个限制。'),
]


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--index',type=Path,required=True);parser.add_argument('--root',type=Path);parser.add_argument('--cases',default='');parser.add_argument('--case-prefix',default='');a=parser.parse_args()
    if not a.index.resolve().is_relative_to('/tmp') or not a.case_prefix.replace('-','').isalnum() and a.case_prefix:
        raise ValueError('Isolated public index and simple case prefix required')
    root=a.root or Path(tempfile.mkdtemp(prefix='lucky24-live-evidence-planning-'))
    if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-live-'):raise ValueError('Synthetic ledger root required')
    root.mkdir(exist_ok=True)
    Path('/tmp/lucky-evidence-planning-live-root').write_text(str(root))
    os.environ.update(LUCKY_DB_PATH=str(root/'configuration-only.sqlite'),LUCKY_SYNTHETIC='1',LUCKY_EVIDENCE_CORE_ENABLED='1',LUCKY_PLANNING_RESEARCH_ENABLED='1',LUCKY_RAG_INDEX_DIR=str(a.index.resolve()),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
    from backend.config import Settings
    from backend.api.app import create_app
    from backend.errors import AppError
    from backend.planning.rolling import RollingPlanningService
    from fastapi.testclient import TestClient
    from performance.live_support import Ledger,CASE
    cfg=replace(Settings.from_env(),db_path=root/'configuration-only.sqlite',synthetic=True,planning_enabled=True,planning_rolling_enabled=True,planning_demo=False,agent_product_enabled=True,
        synthetic_date='2026-11-17',model='deepseek-flash',llm_timeout=90,agent_timeout=240,tool_timeout=60,rag_timeout=60,
        trace_path=None,context_budget=48000,context_tool_budget=16000,public_cache_enabled=False,llm_stream_metrics=True,tasks_enabled=False,concurrency_enabled=False)
    if not cfg.api_key:raise SystemExit('key_present=false')
    ledger=Ledger(root,cfg.api_key)
    if not (root/'usage.json').exists():ledger.save(Path('usage.json'),dict(budget_cny=5,request_limit=150,concurrency=2,price_checked='2026-11-17',price_source='https://api-docs.deepseek.com/zh-cn/quick_start/pricing/',rates_cny_per_million=dict(off_peak=[.02,1,4],peak=[.04,2,8]),requests=[],stop=None))
    outcomes=[]
    chosen=[c for c in CASES if not a.cases or c['id'] in a.cases.split(',')]
    with ledger.instrumentation():
        for case in chosen:
            case_id=a.case_prefix+case['id'];CASE.set(case_id);folder=root/case_id;folder.mkdir(exist_ok=True)
            settings=replace(cfg,db_path=folder/'synthetic.sqlite',trace_path=folder/'chat.trace.jsonl')
            app=create_app(settings);planning=app.state.planning
            outage=contextlib.nullcontext()
            if case.get('outage'):
                def unavailable(*args,**kwargs):raise AppError(503,'LITERATURE_UNAVAILABLE','Synthetic public index outage injection')
                outage=patch.object(planning.evidence,'research',unavailable)
            result=dict(case=case,synthetic=True,provider='real DeepSeek',fault_injection='public index unavailable' if case.get('outage') else None,human_review='pending');started=time.perf_counter()
            try:
                with TestClient(app,raise_server_exceptions=False) as c,outage:
                    profile=dict(age_years=34,available_minutes=[25]*7,adult_confirmed=True,general_lifestyle_confirmed=True,suitability_confirmed=True,training_days=[0,1,3,4,5],
                        structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,equipment_ids=['wall','chair','dumbbell'],experience_confirmed=True,allergy_status='known',excluded_activity_ids=['mini_squat','sit_stand'] if case.get('memory') else []))
                    assert c.put('/api/planning/profile',json=profile).status_code==200
                    if case.get('memory'):
                        m=c.post('/api/memories',json=dict(slot='plan_preference',content='长期偏好：不做蹲类；已排除mini_squat和sit_stand，研究建议不得覆盖。')).json()
                        assert c.post('/api/memories/'+m['id']+'/approve',json=dict(version=m['version'])).status_code==200
                    for i in range(21):
                        day=date(2026,11,16)-timedelta(days=i)
                        body=dict(date=str(day),steps=5200+i*37,active_kcal=None if i%5==0 else 170+i,sleep_hours=None if i%4==0 else 7.2,source='manual')
                        response=c.post('/api/health/daily',json=body)
                        if response.status_code!=200:result.setdefault('seed_warnings',[]).append(response.json());break
                    message=('当前为完全合成的34岁成年人，已确认一般生活习惯适用范围；无已知过敏，初学者，每天25分钟，第1、2、4、5、6日训练，只有墙、稳固椅子和哑铃。周期从2026-11-17开始，不设置长期目标期限。先查询已有画像、Memory与记录。'+case['message']+'请调用工具保存待确认需求卡片，不能批准或发布。')
                    r=c.post('/api/chat',json={'message':message});result['chat']=dict(http_status=r.status_code,body=r.json())
                    actions=r.json().get('actions',[]) if r.status_code==200 else []
                    intake=next((v.get('intake_id') for v in actions if v.get('type')=='plan_intake'),None)
                    cycle=None
                    if intake:
                        proposal=c.get('/api/planning/product/intakes/'+intake).json();result['proposal']=proposal
                        if proposal.get('missing_fields_count')==0:
                            r=c.post('/api/planning/product/intakes/'+intake+'/confirm',json=dict(idempotency_key=str(uuid4()),revision=proposal['revision'],adult_confirmed=True,general_scope_confirmed=True,suitability_confirmed=True))
                            result['intake_confirmation']=dict(http_status=r.status_code,body=r.json())
                            if r.status_code==200:
                                payload=r.json();pid=payload.get('plan_id') or payload.get('id')
                                if pid:
                                    candidate=c.get('/api/planning/rolling/cycles/'+pid)
                                    if candidate.status_code==200:cycle=candidate.json()
                    # Preserve the Agent failure and separately exercise the exact
                    # requested workflow. This is explicitly NOT an Agent success.
                    if not cycle:
                        result['direct_workflow_fallback']=True
                        goal=c.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',title=case['title'],primary_domain=case['domain'],focus=case['focus'],evidence_requirement='research' if case['research'] else 'general',research_question=case.get('question',case['title']) if case['research'] else None)).json()
                        r=c.post('/api/planning/rolling/cycles',json=dict(goal_id=goal['id'],start_date='2026-11-17',idempotency_key=str(uuid4())))
                        result['direct_response']=dict(http_status=r.status_code,body=r.json());cycle=r.json() if r.status_code==201 else None
                    if cycle:
                        result['cycle']=cycle
                        draft=cycle.get('latest_draft') or {};choices=draft.get('selections',[]);refs=draft.get('research') or {}
                        result['constraints_respected']=all(v['catalog_id'] not in profile['structured_constraints']['excluded_activity_ids'] for v in choices) and all(sum(i['minutes'] for i in d['items'])<=25 for d in draft.get('days',[]))
                        result['pending_used_as_action']=any(e.startswith(('MED:','paper-')) for v in choices for e in v['evidence_ids'])
                        result['online_attempts']=refs.get('online_attempts',[])
                        result['agent_success']=not result.get('direct_workflow_fallback') and len(draft.get('days',[]))==7 and result['constraints_respected'] and not result['pending_used_as_action'] and bool(result['online_attempts'])==case['research'] and cycle['primary_domain']==case['domain'] and cycle['status'] in ('awaiting_approval','needs_review') and not cycle['published_version']
                        assert cycle['published_version'] is None
                        with planning.graph(RollingPlanningService(planning)) as graph:
                            st=graph.get_state({'configurable':{'thread_id':'rolling:'+cycle['id']+':'+cycle['operation']['id']}})
                            result['checkpoint']=dict(next=list(st.next),values=st.values)
                count_before=len(json.loads((root/'usage.json').read_text())['requests'])
                if cycle:
                    restored=create_app(settings)
                    with TestClient(restored,raise_server_exceptions=False) as c:
                        r=c.get('/api/planning/rolling/cycles/'+cycle['id']);result['restarted']=dict(http_status=r.status_code,status=r.json().get('status'),same_version=r.json().get('version')==cycle['version'])
                result['restart_additional_model_calls']=len(json.loads((root/'usage.json').read_text())['requests'])-count_before
            except Exception as exc:
                result['failure_class']=type(exc).__name__;result['agent_success']=False
                # No exception text may contain headers or private credentials.
            result['latency_seconds']=round(time.perf_counter()-started,3)
            ledger.save(Path(case_id)/'result.json',result);outcomes.append(result)
            ledger.save(Path('results'+('-'+a.case_prefix.rstrip('-') if a.case_prefix else '')+'.json'),outcomes)
            print(case['id'], 'agent_success',result.get('agent_success'), 'status',(result.get('cycle') or {}).get('status'), 'seconds',result['latency_seconds'],flush=True)
            if json.loads((root/'usage.json').read_text()).get('stop'):break
    print('root',root,flush=True)
if __name__=='__main__':main()
