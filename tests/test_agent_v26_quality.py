import copy,json
from uuid import uuid4
from datetime import timedelta
from backend.planning.rich import RichOutput,assess
from backend.planning.models import Constraints
from backend.planning.rolling import RollingPlanningService
from backend.planning.snapshot import capture_manifest
from backend.planning.structured import request_data
from test_planning_v22_api import client
from test_planning_v23_rich import rich_ready

def context(c,cycle):
 service=RollingPlanningService(c.app.state.planning)
 with service.store.connect() as db:return capture_manifest(service,db,cycle['id'])[2]

def test_every_action_has_source_scope_and_human_status_but_rest_does_not(client):
 cy=rich_ready(client);draft=cy['latest_draft'];rows=draft['recommendation_support']
 assert len(rows)==draft['weekly_summary']['planned_actionable_slots']
 assert all(r['within_curated_task_scope'] and r['human_review_status']=='pending' for r in rows)
 assert all(r['individual_dose_support']=='not_established' and r['beyond_evidence'] is None for r in rows)
 assert all(s['source_updated_on'] and s['checked_on'] and s['population']['min_age']==18 for r in rows for s in r['sources'])
 assert not any(r['slot_id'].endswith(':rest') for r in rows)

def test_existing_source_id_with_changed_content_or_population_is_not_support(client):
 cy=rich_ready(client);ctx=context(client,cy);output=RichOutput(selections=cy['latest_draft']['selections'])
 for mutate in ('text','population'):
  changed=copy.deepcopy(ctx);source=next(s for s in changed['evidence'] if s['id']==output.selections[0].evidence_ids[0])
  if mutate=='text':source['text']='同ID的不同内容，未核对支持范围'
  else:source['population']={'min_age':65,'max_age':None,'label':'65岁以上'}
  report=assess(output,changed)
  assert report['status']=='needs_review'
  assert any(r['rule']=='evidence_scope_not_verified' for r in report['review_issues'])

def test_generation_citations_are_scoped_to_available_tasks_not_legacy_guideline_ids(client):
 cy=rich_ready(client);ctx=context(client,cy)
 ctx['evidence'].append(dict(id='who-activity-aerobic-1',topic='activity',text='Historical general principle'))
 data=request_data(ctx)
 allowed={eid for task in data['catalog'].values() for eid in task['evidence_ids_allowed']}
 assert data['evidence'] and all(e['id'] in allowed for e in data['evidence'])
 assert all('scope_audit' in e for e in data['evidence'])
 assert 'who-activity-aerobic-1' not in {e['id'] for e in data['evidence']}
 assert 'who-activity-aerobic-1' in {e['id'] for e in ctx['evidence']}

def test_explicit_dislike_survives_repair_and_is_a_hard_constraint(client):
 cy=rich_ready(client);ctx=context(client,cy);out=RichOutput(selections=cy['latest_draft']['selections'])
 aid=out.selections[0].catalog_id;ctx['profile']['structured_constraints']['excluded_activity_ids']=[aid]
 sid=out.selections[0].slot_id;data=request_data(ctx,{'slot_ids':[sid]})
 assert aid not in data['catalog'] and data['pinned_user_constraints']['excluded_activity_ids']==[aid]
 assert any(e['rule']=='user_excluded_activity' for e in assess(out,ctx)['hard_errors'])

def test_inventory_and_unsupported_basis_cannot_be_overridden_by_model(client):
 cy=rich_ready(client);ctx=context(client,cy);out=RichOutput(selections=cy['latest_draft']['selections'])
 ctx['profile']['structured_constraints']['equipment_ids']=[]
 assert all(not e['equipment'] for e in request_data(ctx)['catalog'].values())
 out.selections[0].basis_record_ids=['training:made-up']
 assert any(e['rule']=='invented_basis_reference' for e in assess(out,ctx)['hard_errors'])

def test_combination_uses_available_day_order_not_calendar_parity(client):
 cy=rich_ready(client,focus='strength_endurance',available_minutes=[30,0,30,0,30,0,30],training_days=[0,2,4,6])
 rows=cy['latest_draft']['days'];choices=[d['items'][1]['slot_id'].split(':')[1] for d in rows if len(d['items'])>1]
 assert choices==['strength1','aerobic1','strength1','aerobic1']

def test_sparse_30day_data_and_training_pain_are_observations_not_diagnosis(client):
 today=client.app.state.store.today()
 for days,steps in [(0,2000),(20,7000)]:
  assert client.post('/api/health/daily',json={'date':str(today-timedelta(days=days)),'steps':steps}).status_code==200
 assert client.post('/api/planning/logs',json=dict(date=str(today),kind='training',content='合成实际不适记录',minutes=None,reason_code='pain_or_discomfort')).status_code==200
 cy=rich_ready(client);p=cy['latest_draft']['personalization_summary']
 assert p['health_observations']['steps']['observed_days']==2
 assert p['health_observations']['sleep_hours']['mean'] is None
 assert p['training_reason_counts']['pain_or_discomfort']==1 and not p['missing_is_zero']
 assert cy['status']=='needs_review'

def test_confirmed_memory_update_and_delete_invalidate_draft_without_reintroducing_history(client):
 first=client.post('/api/memories',json={'slot':'activity','content':'偏好稳妥的室内活动'}).json()
 cy=rich_ready(client);ctx=context(client,cy);data=request_data(ctx)
 assert any(m['id']==first['id'] for m in data['personalization']['confirmed_memories'])
 assert 'model_inferences' in data['personalization']['provenance']
 changed=client.patch('/api/memories/'+first['id'],json={'version':first['version'],'content':'偏好轻缓骑行，仍核对已确认器材'}).json()
 assert client.get('/api/planning/rolling/cycles/'+cy['id']).json()['stale']
 assert client.delete('/api/memories/'+first['id']+'?version='+str(changed['version'])).status_code==204
 fresh=context(client,cy)
 assert not fresh['personalization']['confirmed_memories']

def test_profile_rejects_contradictory_confirmed_preferences():
 import pytest
 with pytest.raises(ValueError):Constraints(excluded_activity_ids=['cycle_easy'],preferred_activity_ids=['cycle_easy'])

def test_candidate_render_uses_its_read_view_while_another_writer_waits_to_commit(client):
 import sqlite3,threading,time
 cy=rich_ready(client);service=RollingPlanningService(client.app.state.planning)
 reserved=threading.Event();errors=[]
 def writer():
  try:
   with sqlite3.connect(service.store.path,timeout=5) as conn:
    conn.execute('BEGIN IMMEDIATE');conn.execute('UPDATE health_profiles SET version=version')
    reserved.set();conn.commit()
  except Exception as exc:errors.append(exc);reserved.set()
 with service.store.connect() as db:
  manifest,_,ctx=capture_manifest(service,db,cy['id'])
  thread=threading.Thread(target=writer);thread.start();assert reserved.wait(2)
  time.sleep(.03) # The writer is waiting for this read view, not holding data hostage.
  draft=service.assemble(cy['id'],cy['version'],RichOutput(selections=cy['latest_draft']['selections']),ctx,manifest)
  assert str(draft.goal_id)==manifest['goal_id'] and draft.review['status']=='awaiting_approval'
 thread.join(6);assert not thread.is_alive() and not errors
