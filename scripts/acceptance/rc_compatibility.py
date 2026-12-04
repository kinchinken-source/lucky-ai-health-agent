"""Exercise an actual historical checkout and the RC on paired synthetic SQLite copies."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from uuid import uuid4


def key():
    return str(uuid4())


def open_app(root, index, core):
    from backend.api.app import create_app
    from backend.config import Settings
    from backend.planning.provider import SlotDemoPlanner
    from backend.release.testadapter import ChatFixture
    os.environ.update(LUCKY_SYNTHETIC='1', LUCKY_RAG_INDEX_DIR=str(index),
                      LUCKY_EVIDENCE_CORE_ENABLED=str(int(core)), LUCKY_PLANNING_RESEARCH_ENABLED=str(int(core)),
                      HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    return create_app(Settings(db_path=root / 'data/business.sqlite', synthetic=True, synthetic_date='2026-11-09',
                               model='deepseek-flash', api_key='', planning_enabled=True, planning_rolling_enabled=True,
                               agent_product_enabled=True, tasks_enabled=True, concurrency_enabled=True),
                      ChatFixture(), SlotDemoPlanner())


def approval(item):
    return dict(idempotency_key=key(), action='approve', version=item['version'],
                generation_id=item['generation_id'], snapshot_digest=item['snapshot_digest'],
                expected_cycle_revision=item['revision'], evidence_reviewed=True)


def release_cfg(root, index):
    from backend.release.config import ReleaseConfig
    source = Path.cwd()
    return ReleaseConfig(root, 'synthetic-rc-compatibility', 19997, source,
                         Path(sys.executable), source / 'frontend/dist', index, True, True)


def db_facts(root):
    out = {}
    for name, table in [('business.sqlite', 'plans'), ('business.checkpoints.sqlite', 'checkpoints')]:
        path = root / 'data' / name
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert db.execute('PRAGMA foreign_key_check').fetchall() == []
            out[table] = db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
            if table == 'plans':
                out['migrations'] = [row[0] for row in db.execute('SELECT version FROM schema_migrations ORDER BY version')]
                out['journal'] = [row[0] for row in db.execute('SELECT state FROM task_provider_calls ORDER BY task_id,step')]
                out['approvals'] = db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]
    return out


def seed(root, index):
    from fastapi.testclient import TestClient
    from backend.tasks.worker import Worker
    from backend.release import operations
    from backend.release.auth import AccessStore
    for sub in ('data', 'private', 'backups'):
        (root / sub).mkdir(parents=True, exist_ok=True)
    app = open_app(root, index, False)
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.post('/api/health/daily', json={'date':'2026-11-09','steps':5310}).status_code==200
        assert c.post('/api/memories', json={'slot':'activity','content':'保留合成活动偏好'}).status_code==201
        assert c.put('/api/planning/profile', json={
            'available_minutes':[20]*7,'adult_confirmed':True,'general_lifestyle_confirmed':True,
        }).status_code==200
        goal=c.post('/api/planning/rolling/goals',json={'title':'合成日常活动','primary_domain':'activity'})
        item=c.post('/api/planning/rolling/cycles',json={'goal_id':goal.json()['id'],'start_date':'2026-11-09','idempotency_key':key()})
        assert item.status_code==201, item.text
        draft=item.json()
        assert draft['status']=='awaiting_approval'
        task_key=key()
        task=app.state.tasks.submit('chat',{'message':'请读取合成健康记录'},task_key)
        claimed=app.state.tasks.claim('synthetic-old-worker')
        assert claimed['id']==task['id']
        asyncio.run(Worker(app,app.state.tasks).execute(claimed))
        assert app.state.tasks.get(task['id'])['state']=='succeeded'
        queued=app.state.tasks.submit('chat',{'message':'合成队列保留案例'},key())
    cfg=release_cfg(root, index)
    AccessStore(cfg.access)
    backup,_ = operations.snapshot(cfg)
    facts=db_facts(root)
    assert facts['checkpoints']>0 and facts['journal']==['completed','completed'] and facts['approvals']==0
    return dict(draft=draft,decision=approval(draft),task_id=task['id'],task_key=task_key,
                queued=queued['id'],backup=backup.name, facts=facts)


def forward(root,index,meta,core):
    from fastapi.testclient import TestClient
    app=open_app(root,index,core)
    pid=meta['draft']['id']
    path='/api/planning/rolling/cycles/'+pid
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.get('/api/health/summary').json()['days'][-1]['steps']==5310
        assert len(c.get('/api/memories').json())==1
        before=c.get(path)
        assert before.status_code==200 and before.json()['stale'], before.text
        verdict=c.post(path+'/decisions',json=meta['decision'])
        assert verdict.status_code==409 and verdict.json()['error']['code']=='PLAN_STALE',verdict.text
        operation='/api/planning/rolling/operations/'+meta['draft']['generation_id']
        current=c.get(operation)
        assert current.status_code==200,current.text
        blocked=c.post(operation+'/resume',json={'idempotency_key':key(),'expected_operation_revision':current.json()['revision']})
        assert blocked.status_code==409 and blocked.json()['error']['code']=='PLAN_STALE',blocked.text
        old=c.get('/api/tasks/'+meta['task_id']).json()
        assert old['state']=='succeeded' and c.get('/api/tasks/'+meta['queued']).json()['state']=='queued'
        repeated=app.state.tasks.submit('chat',{'message':'请读取合成健康记录'},meta['task_key'])
        assert repeated['id']==meta['task_id']
        version=before.json()['version']
        regenerated=c.post(path+'/generations',json={'base_version':version,'expected_cycle_revision':before.json()['revision'],'idempotency_key':key()})
        assert regenerated.status_code==200 and regenerated.json()['status']=='awaiting_approval',regenerated.text
        new=regenerated.json()
        assert new['generation_id']!=meta['draft']['generation_id']
        from backend.planning.rolling import RollingPlanningService
        with app.state.planning.graph(RollingPlanningService(app.state.planning)) as graph:
            assert 'research' in graph.nodes
            persisted=graph.get_state({'configurable':{'thread_id':'rolling:'+pid+':'+new['generation_id']}})
            assert 'approval' in persisted.next
        approved=c.post(path+'/decisions',json=approval(new))
        assert approved.status_code==200 and approved.json()['published_version']==new['version'],approved.text
        index_version=c.get('/api/knowledge/status').json()['kb_version']
    facts=db_facts(root)
    assert facts['approvals']==1 and facts['migrations']==meta['facts']['migrations'] and facts['journal']==meta['facts']['journal']
    return dict(old_candidate_error='PLAN_STALE',old_http_status=409,old_resume_http_status=409,new_graph='research',new_approval_ok=True,
                index=index_version,core_enabled=core,database=facts)


def verify_publication(root,index,meta,core):
    from fastapi.testclient import TestClient
    app=open_app(root,index,core)
    path='/api/planning/rolling/cycles/'+meta['draft']['id']
    with TestClient(app,raise_server_exceptions=False) as c:
        if not core:
            response=c.post(path+'/decisions',json=meta['decision'])
            assert response.status_code==200,response.text
        value=c.get(path).json()
        assert value['published_version']==meta['draft']['version'] and len(value['effective_schedule'])==7
        schedule=value['effective_schedule']
    assert db_facts(root)['approvals']==1
    return {'effective_schedule':schedule,'published_version':value['published_version']}


def recover(root,index,meta):
    from fastapi.testclient import TestClient
    from backend.release import operations
    cfg=release_cfg(root,index)
    backup=root/'backups'/meta['backup']
    result=operations.restore(cfg,backup)
    before=db_facts(root)
    assert result['sessions_revoked'] and before['approvals']==0 and before['checkpoints']==meta['facts']['checkpoints']
    app=open_app(root,index,False)
    with TestClient(app, raise_server_exceptions=False) as c:
        pending=c.get('/api/tasks/'+meta['queued']).json()
        assert pending['state']=='needs_review' and pending['error_code']=='RESTORE_REVIEW_REQUIRED'
        pid=meta['draft']['id']
        verdict=c.post('/api/planning/rolling/cycles/'+pid+'/decisions',json=meta['decision'])
        assert verdict.status_code==200 and verdict.json()['published_version']==meta['draft']['version'],verdict.text
    after=db_facts(root)
    assert after['approvals']==1 and after['journal']==meta['facts']['journal']
    return dict(paired_restore=True,old_checkpoint_approval=200,queued_after_restore='needs_review',
                sessions_revoked=True,database=after)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--old',type=Path,required=True)
    parser.add_argument('--old-index',type=Path,required=True)
    parser.add_argument('--core-index',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.exists():
        parser.error('Output must be new')
    args.output.mkdir(parents=True)
    root=Path(tempfile.mkdtemp(prefix='lucky-rc-compatibility-'))
    original=root/'old'
    script=Path(__file__).resolve()
    here=Path.cwd()
    outcomes={}
    def perform(name, code, work, index):
        env={k:v for k,v in os.environ.items() if not k.startswith('LUCKY_')}
        env.update(PYTHONPATH=str(code.resolve()),DEEPSEEK_API_KEY='',OPENAI_API_KEY='')
        cmd=[sys.executable,'-B',str(script),'__stage__',name,str(work),str(index.resolve())]
        result=subprocess.run(cmd,cwd=code,env=env,capture_output=True,text=True,timeout=90)
        (args.output/(name+'.stderr')).write_text(result.stderr)
        (args.output/(name+'.json')).write_text(result.stdout)
        result.check_returncode()
        outcomes[name]=json.loads(result.stdout)
    perform('seed',args.old.resolve(),original,args.old_index)
    for name,index in [('forward_legacy',args.old_index),('forward_core',args.core_index)]:
        path=root/name
        shutil.copytree(original,path)
        (path/'metadata.json').write_text(json.dumps(outcomes['seed']))
        perform(name,here,path,index)
    published=root/'published'
    shutil.copytree(original,published)
    (published/'metadata.json').write_text(json.dumps(outcomes['seed']))
    perform('old_publish',args.old.resolve(),published,args.old_index)
    perform('read_published',here,published,args.core_index)
    assert outcomes['old_publish']==outcomes['read_published']
    perform('rollback',args.old.resolve(),root/'forward_core',args.old_index)
    summary={k:v for k,v in outcomes.items() if k not in ('seed','old_publish','read_published')}
    summary['old_published_schedule_preserved']=True
    summary['historical_database']=outcomes['seed']['facts']
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False)+'\n')
    print(json.dumps(summary,ensure_ascii=False))


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='__stage__':
        stage,root,index=sys.argv[2:]
        root,index=Path(root),Path(index)
        if root.parent.parent!=Path('/tmp') or not root.parent.name.startswith('lucky-rc-compatibility-'):
            raise ValueError('Compatibility stages only accept their disposable synthetic root')
        if stage=='seed':
            value=seed(root,index)
        else:
            data=json.loads((root/'metadata.json').read_text())
            if stage=='rollback':
                value=recover(root,index,data)
            elif stage in ('old_publish','read_published'):
                value=verify_publication(root,index,data,stage=='read_published')
            else:
                value=forward(root,index,data,stage=='forward_core')
        print(json.dumps(value,ensure_ascii=False))
    else:
        main()
