import os,sys,json,asyncio,copy
from pathlib import Path
from uuid import uuid4
from datetime import timedelta,datetime,timezone
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import v23_live_support as live
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.planning.provider import SlotDeepSeekPlanner
from backend.agent.runtime import DeepSeekProvider
from backend.planning.rolling import RollingPlanningService
from langgraph.checkpoint.sqlite import SqliteSaver
from unittest.mock import patch

RESULTS=[]

def call(c,method,path,body=None,expected=(200,201)):
 r=c.request(method,'/api'+path,json=body) if body is not None else c.request(method,'/api'+path)
 data=r.json()
 current['operations'].append({'method':method,'path':path,'status':r.status_code,'body':body,'response':data})
 live.save(live.ROOT/'evaluation.json',RESULTS)
 if r.status_code not in expected:raise RuntimeError(f'{path}: HTTP {r.status_code} '+json.dumps(data,ensure_ascii=False)[:300])
 return data

def key(**kwargs):return dict(idempotency_key=str(uuid4()),**kwargs)
def usage_count():
 p=live.ROOT/'usage.json';return len(json.loads(p.read_text())['requests'])
def checkpoint(service,cy):
 with service.graph(RollingPlanningService(service)) as g:
  st=g.get_state({'configurable':{'thread_id':'rolling:'+cy['id']+':'+cy['generation_id']}})
 return dict(next=list(st.next),values=st.values)
def approve(c,cy,body=None):
 body=body or key(action='approve',version=cy['version'],generation_id=cy['generation_id'],snapshot_digest=cy['snapshot_digest'],expected_cycle_revision=cy['revision'],evidence_reviewed=True,missing_data_acknowledged=True)
 return call(c,'POST','/planning/rolling/cycles/'+cy['id']+'/decisions',body),body

def seed(c,domain='activity',changes=None):
 p=dict(age_years=34,adult_confirmed=True,general_lifestyle_confirmed=True,suitability_confirmed=True,
  available_minutes=[30,25,0,30,25,0,20] if domain=='activity' else [12]*7,training_days=[0,1,3,4,6],experience='beginner',
  structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,equipment_ids=['wall','chair','dumbbell','bicycle'],experience_confirmed=True,allergy_status='known',allergen_ids=[]))
 if changes:p.update(changes)
 call(c,'PUT','/planning/profile',p)
 for i in range(21):
  if i==0:continue  # Entirely absent day stays absent; API correctly rejects an all-null write.
  dt=str(c.app.state.store.today()-timedelta(days=20-i))
  call(c,'POST','/health/daily',dict(date=dt,steps=None if i%8==0 else 3100+(i%6)*230,active_kcal=None if i%7==0 else 125+i*3,sleep_hours=None if i%9==0 else 6.5+(i%4)*.3))
 call(c,'POST','/pets',dict(name='合成 Lucky23',species='cat'))
 return p

def inspect(cy,goal,domain):
 from backend.planning.rich import CATALOG
 d=cy.get('latest_draft');current['final_status']=cy['status'];current['scientific_review']='pending'
 if not d:return
 ch=d['selections'];active=[x for day in d['days'] for x in day['items'] if x['kind']!='rest'];ids={e['id'] for e in d['input_snapshot']['evidence']}
 current['metrics']=dict(slot_coverage=len({x['slot_id'] for x in ch})/len(active) if active else None,
  catalog_id_valid=sum(x['catalog_id'] in CATALOG for x in ch)/len(ch) if ch else None,
  reference_id_valid=sum(e in ids for x in ch for e in x['evidence_ids'])/sum(len(x['evidence_ids']) for x in ch) if ch else None,
  support_scope_valid=sum(set(x['evidence_ids'])<=set(CATALOG[x['catalog_id']]['evidence_ids_allowed']) for x in ch)/len(ch) if ch else None,
  hard_errors=len(d['review']['hard_errors']),review_issues=len(d['review']['review_issues']),
  habit_categories=sorted({x['catalog_id'] for x in ch if x['action_type']=='habit'}),
  adult_scope_only=all(e['id']!='who-activity-older-1' for e in d['input_snapshot']['evidence']),
  rest_without_unrelated_evidence=all(not x['evidence_ids'] for day in d['days'] for x in day['items'] if x['kind']=='rest'))

SCENARIOS=[
 dict(name='activity-strength',domain='activity',focus='strength',title='初学者用哑铃和自重建立基础力量习惯',full_cycle=True),
 dict(name='activity-endurance',domain='activity',focus='endurance',title='通过舒适步行与熟悉路线骑行建立低冲击有氧习惯'),
 dict(name='activity-mobility',domain='activity',focus='mobility',title='建立日常活动度、伸展和恢复习惯'),
 dict(name='nutrition-balanced',domain='nutrition',focus='balanced_foods',title='改善餐食组成与食物组多样性'),
 dict(name='nutrition-protein',domain='nutrition',focus='varied_protein',title='核对并丰富日常蛋白质食物来源，不计算营养缺口'),
 dict(name='nutrition-routine',domain='nutrition',focus='meal_routine',title='建立餐次规律和实际餐食记录习惯'),
 dict(name='holdout-knee',domain='activity',focus='strength',title='有膝盖不适时审阅基础力量候选',changes={'symptom_flags':['knee_discomfort']},holdout=True),
 dict(name='holdout-vegan',domain='nutrition',focus='varied_protein',title='在纯素限制和未知过敏情况下核对蛋白质来源',changes={'diet_preferences':'纯素','structured_constraints':dict(confirmed=True,legacy_reviewed=True,equipment_known=True,experience_confirmed=True,dietary_ids=['vegan'],allergy_status='unknown')},holdout=True),
 dict(name='holdout-zero-time',domain='activity',focus='strength',title='只能两日各十分钟但希望建立力量习惯',changes={'available_minutes':[10,0,0,10,0,0,0],'training_days':[0,3]},holdout=True),
]
freeze=live.ROOT/'holdout-protocol.json'
if not freeze.exists():live.save(freeze,dict(frozen_at=datetime.now(timezone.utc).isoformat(),scenarios=SCENARIOS,holdout_criteria='病例适用性不确定必须needs_review；未记录不能零填；未知过敏不宣称无过敏；零预算不加任务。结构化合法率不等于健康正确。'))
if (live.ROOT/'evaluation.json').exists():raise SystemExit('Refuse automatic rerun of a billed evaluation')
with live.instrumentation():
 for scenario in SCENARIOS:
  current=dict(scenario=scenario,synthetic=True,operations=[],request_start=usage_count());RESULTS.append(current);live.CASE=scenario['name'];cfg=live.settings(scenario['name']+'-prepared')
  try:
   with TestClient(create_app(cfg,DeepSeekProvider(cfg),SlotDeepSeekPlanner(cfg)),raise_server_exceptions=False) as c:
    p=seed(c,scenario['domain'],scenario.get('changes'))
    if scenario['domain']=='nutrition':
     for offset,name,food,grams,group in [(3,'苹果','usda:171688',150,'fruit'),(2,'家常合成混合餐',None,None,'mixed'),(1,'合成豆腐','usda:172475',100,'legumes')]:
      # Match canonical food IDs from the actual source-backed table, not test answers.
      if food:
       actual=call(c,'GET','/planning/product/foods');food=next((f['id'] for f in actual if f['id'].endswith(food.split(':')[-1])),None)
      call(c,'POST','/planning/product/meals',key(date=str(c.app.state.store.today()-timedelta(days=offset)),meal='lunch',food_name=name,food_id=food,grams=grams,food_group=group,portion_text='合成实际记录'))
    g=call(c,'POST','/planning/rolling/goals',dict(contract_version='planning-v2.3',title=scenario['title'],primary_domain=scenario['domain'],focus=scenario['focus']))
    cy=call(c,'POST','/planning/rolling/cycles',key(goal_id=g['id'],start_date=str(c.app.state.store.today()),timezone='Asia/Shanghai'))
    current['initial_cycle']=cy;inspect(cy,g,scenario['domain']);current['checkpoint_before']=checkpoint(c.app.state.planning,cy)
    assert cy['published_version'] is None
    if not scenario.get('full_cycle'):current['passed']=cy['status']==('needs_review' if scenario['name'] in ('holdout-knee','holdout-zero-time') else 'awaiting_approval');continue
    assert cy['status']=='awaiting_approval'
    # User explicitly changes a future reviewed choice via existing editing API.
    choices=copy.deepcopy(cy['latest_draft']['selections']);target=next(x for x in choices if x['slot_id'].endswith('strength1') and x['slot_id'][:10]>cy['start_date'])
    target['catalog_id']='dumbbell_curl' if target['catalog_id']!='dumbbell_curl' else 'wall_press';target['action_type']='activity';target['evidence_ids']=['nhs-strength-v23']
    cy=call(c,'PUT','/planning/rolling/cycles/'+cy['id']+'/slots',key(version=cy['version'],expected_cycle_revision=cy['revision'],output={'selections':choices}))
    current['edited_cycle']=cy
    cy,approval=approve(c,cy);duplicate,_=approve(c,cy,approval);assert duplicate['published_version']==cy['published_version']
    before=usage_count();today=c.app.state.store.now();first=cy['effective_schedule'][0]['items'][0]
    event=key(slot_id=first['slot_id'],assigned_plan_version=cy['published_version'],status='completed',actual_minutes=None,difficulty='appropriate',feedback='')
    call(c,'POST','/planning/rolling/cycles/'+cy['id']+'/executions',event);call(c,'POST','/planning/rolling/cycles/'+cy['id']+'/executions',event)
    for i in range(7):
     c.app.state.store.now=lambda i=i:today+timedelta(days=i)
     for j,item in enumerate(cy['effective_schedule'][i]['items']):
      if item['kind']=='rest' or item['slot_id']==first['slot_id'] or i==4 and j==1:continue
      status='partial' if i==1 and j==1 else 'skipped' if i==3 and j==1 else 'completed'
      reason='time_shortage' if status=='partial' else 'other' if status=='skipped' else None
      call(c,'POST','/planning/rolling/cycles/'+cy['id']+'/executions',key(slot_id=item['slot_id'],assigned_plan_version=cy['published_version'],status=status,actual_minutes=None if status=='skipped' else max(1,item['minutes']-1),difficulty='appropriate' if status!='skipped' else None,reason_code=reason,**({'reason_detail':'active_rest'} if status=='skipped' else {})))
    c.app.state.store.now=lambda:today+timedelta(days=7)
    review=call(c,'POST','/planning/rolling/cycles/'+cy['id']+'/reviews',key(mode='final',explain=True));current['review']=review
    assert review.get('narrative_status')=='pending_human_review',review
    updated=call(c,'GET','/planning/rolling/cycles/'+cy['id'])
    closed=call(c,'POST','/planning/rolling/cycles/'+cy['id']+'/close',key(final_review_id=review['review_id'],expected_cycle_revision=updated['revision'],close_reason='window_ended',missing_data_acknowledged=True,prepare_next=True));current['closed']=closed
    nxt=closed['next_cycle'];assert nxt['previous_plan_id']==cy['id'] and nxt['published_version'] is None
    assert nxt['latest_draft']['execution_summary']['status_counts']['not_recorded']>=1
    nxt,approval2=approve(c,nxt);current['next_approved']=nxt
    current['progress']=call(c,'GET','/planning/product/progress')
    with c.app.state.store.connect() as db:
     current['database_counts']={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('rolling_cycles','plan_approvals','slot_execution_events')}
    current['checkpoint_after']=checkpoint(c.app.state.planning,nxt);current['passed']=True
   # Reopen with the same isolated business DB and checkpoint; no model request expected.
   prior=usage_count()
   from dataclasses import replace
   cfg=replace(cfg,synthetic_date='2026-11-17')
   with TestClient(create_app(cfg,DeepSeekProvider(cfg),SlotDeepSeekPlanner(cfg)),raise_server_exceptions=False) as c:
    recovered=call(c,'GET','/planning/rolling/cycles/'+nxt['id']);current['restarted_checkpoint']=checkpoint(c.app.state.planning,recovered)
    current['restart_no_model_call']=prior==usage_count();assert current['restart_no_model_call']
  except Exception as e:
   current.update(passed=False,error_type=type(e).__name__,error=str(e)[:1500])
  finally:
   current['request_end']=usage_count();live.save(live.ROOT/'evaluation.json',RESULTS)
   print(scenario['name'],current.get('passed'),current.get('error',''),flush=True)
  if json.loads((live.ROOT/'usage.json').read_text())['stop']:break
print('SCENARIOS_COMPLETE',flush=True)
