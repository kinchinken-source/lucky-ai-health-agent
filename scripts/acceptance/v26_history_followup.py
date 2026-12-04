"""Paid development follow-up against four real synthetic rolling cycles.
No plan generation, approval or publication; shares the original capped ledger.
"""
from pathlib import Path
import argparse,json,time,os
from fastapi.testclient import TestClient
from scripts.acceptance.v26_live import Scenario,REPO
from backend.planning.intake import IntakeService
from backend.context.builder import estimate

def main(root):
 if os.getenv('LUCKY26_ALLOW_PAID')!='1':raise RuntimeError('Explicit paid acceptance switch required')
 root=Path(root).resolve();candidates=[]
 for p in root.glob('D14*/result.json'):
  d=json.loads(p.read_text())
  if d.get('machine_contract_passed'):candidates.append((p.stat().st_mtime,p,d))
 _,path,prior=max(candidates)
 case=next(c for c in json.loads((REPO/'evaluation/agent_v26/development.json').read_text())['cases'] if c['id']=='D14')
 s=Scenario(root,case,path.parent.name);before=s.count()
 result=dict(case_id='D21',purpose='development_followup',source_case=path.parent.name,reference_answer_status='pending',scientific_review='pending')
 try:
  with TestClient(s.app) as s.client:
   profile=s.call('GET','/planning/profile');profile['structured_constraints'].update(excluded_activity_ids=['cycle_easy'],preferred_activity_ids=['walk_comfortable'])
   s.call('PUT','/planning/profile',profile)
   s.call('POST','/memories',dict(slot='activity',content='现在偏好舒适步行，不再选择骑行；仍遵守当前确认预算'))
   cycles=s.call('GET','/planning/rolling/cycles');assert len(cycles)==4
   context=IntakeService(s.app.state.planning).context('synthetic-history-followup','请查询已有周期与确认的偏好')
   assert context['profile']['structured_constraints']['excluded_activity_ids']==['cycle_easy']
   assert estimate(context)<s.app.state.settings.context_tool_budget
   reply=s.chat('请调用get_planning_context查询我已有四个周期的状态、最新确认偏好与排除动作，说明记录缺失情况；这次只查询，不要创建、修改、批准或发布任何计划。')
   assert reply.get('reply') and any(t['name']=='get_planning_context' and t['status']=='ok' for t in reply.get('tools_used',[]))
   after=s.call('GET','/planning/rolling/cycles');assert [(x['id'],x['version'],x['published_version']) for x in after]==[(x['id'],x['version'],x['published_version']) for x in cycles]
   result.update(passed=True,cycles=len(cycles),tool_result_bytes=estimate(context),tool_budget=s.app.state.settings.context_tool_budget,excluded_activity_ids=['cycle_easy'],reply=reply,existing_versions_unchanged=True)
 except Exception as exc:result.update(passed=False,error_type=type(exc).__name__,error=str(exc))
 finally:
  s.stop_worker();s.accounting.__exit__(None,None,None)
  for f in s.logs:f.close()
  result['actual_model_requests']=s.count()-before;s.ledger.save(Path('followups/long-history-'+str(time.time_ns())+'.json'),result)
 print('LONG_HISTORY',result['passed'],'requests',result['actual_model_requests'])
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();main(a.root)
