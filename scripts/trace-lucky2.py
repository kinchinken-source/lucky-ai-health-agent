"""Reproducible plan traces, synthetic data and injected transaction failure only."""
import json
import sys
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.config import Settings
from backend.database.store import Store
from backend.planning.models import Profile,Goal,StartPlan,Decision
from backend.planning.provider import DemoPlanner
from backend.planning.service import PlanningService
from backend.errors import AppError


def main():
    out=Path(sys.argv[1]).resolve()
    if out==ROOT/'data' or ROOT/'data' in out.parents:raise ValueError('Isolated output required')
    out.mkdir(parents=True,exist_ok=False)
    settings=Settings(db_path=out/'trace-demo.db',synthetic=True)
    store=Store(settings.db_path,settings.timezone);store.initialize()
    svc=PlanningService(store,settings,DemoPlanner());svc.initialize()
    svc.repo.save_profile(Profile(available_minutes=[20]*7,adult_confirmed=True,general_lifestyle_confirmed=True))
    goal=svc.repo.create_goal(Goal(title='synthetic trace example',start_date='2026-11-04',weeks=4))
    p=svc.start(StartPlan(goal_id=goal['id'],idempotency_key=uuid4()))
    with store.connect() as db:
        db.execute("CREATE TRIGGER fail_publish BEFORE UPDATE OF published_version ON plans BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    try:svc.decide(p['id'],Decision(version=1,action='approve',idempotency_key=uuid4(),evidence_reviewed=True))
    except AppError as e:assert e.code=='PLAN_FAILED'
    with store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_approvals').fetchone()[0]==0
        db.execute('DROP TRIGGER fail_publish')
    final=svc.decide(p['id'],Decision(version=1,action='resume',idempotency_key=uuid4()))
    assert final['status']=='published'
    (out/'runs.json').write_text(json.dumps(final['runs'],indent=2))
    claims=[{'day':d['day'],'claim':i['title']+' '+i['instruction'],'minutes':i['minutes'],'evidence_ids':i['evidence_ids'],
             'source_membership':'passed','semantic_support':'pending','human_reviewer':None,'review_note':'Verify general principle separately from personal timing; source ID alone is not support.'}
            for d in p['draft']['days'] for i in d['items']]
    (out/'claim-review.json').write_text(json.dumps({'synthetic':True,'model':'offline_demo','claim_support_rate':None,'claims':claims},ensure_ascii=False,indent=2))
    print(json.dumps({'plan_status':final['status'],'runs':len(final['runs']),'claim_review_rows':len(claims),'real_llm_calls':0}))

if __name__=='__main__':main()
