from pathlib import Path
import json,time,sqlite3,hashlib
from uuid import uuid4
import pytest
from test_release_v27_access import protected,setup
from backend.release import operations as op
from backend.tasks.repository import TaskRepository


def test_encrypted_backup_restore_preserves_business_and_checkpoint_and_revokes_sessions(protected):
 c,app,cfg=protected;setup(c,app);h={'Origin':'http://127.0.0.1:18227'}
 c.post('/api/pets',json={'name':'Synthetic-private','species':'cat'},headers=h)
 c.post('/api/health/daily',json={'date':'2026-11-14','steps':2345},headers=h)
 with sqlite3.connect(cfg.checkpoint) as db:db.execute('CREATE TABLE rehearsal(id PRIMARY KEY,value)');db.execute("INSERT INTO rehearsal VALUES(1,'synthetic checkpoint')")
 original=c.cookies.get(cfg.cookie)
 # TestClient holds the runtime lock: an online multi-database snapshot is refused.
 with pytest.raises(RuntimeError):
  with op.exclusive(cfg):pass
 backup,manifest=op.snapshot(cfg)
 assert b'Synthetic-private' not in backup.read_bytes()
 assert op.drill(cfg,backup)['passed']
 c.post('/api/health/daily',json={'date':'2026-11-14','steps':3456,'confirm_replace':True},headers=h)
 # No running Worker or HTTP requests in this fixture during direct recovery.
 # The operator's controller uses an exclusive process lock in real deployment.
 result=op.restore(cfg,backup);assert result['sessions_revoked'] and not app.access.session(original)
 with sqlite3.connect(cfg.db) as db:assert db.execute('SELECT steps FROM daily_health').fetchone()[0]==2345
 with sqlite3.connect(cfg.checkpoint) as db:assert db.execute('SELECT value FROM rehearsal').fetchone()[0]=='synthetic checkpoint'
 assert 'access.sqlite' in manifest['files']


def test_tampered_encrypted_backup_never_changes_current_database(protected):
 c,app,cfg=protected;setup(c,app)
 backup,_=op.snapshot(cfg);before=hashlib.sha256(cfg.db.read_bytes()).hexdigest()
 data=bytearray(backup.read_bytes());data[-20]^=1;bad=cfg.root/'backups/tampered.luckybackup';bad.write_bytes(data)
 with pytest.raises(ValueError,match='authentication'):op.restore(cfg,bad)
 assert hashlib.sha256(cfg.db.read_bytes()).hexdigest()==before
 assert not (cfg.root/'restore-transaction.json').exists()


def test_task_cleanup_preserves_idempotency_pending_approvals_and_unknown_provider_outcomes(protected):
 c,app,cfg=protected;repo=app.state.tasks
 task=repo.submit('chat',{'message':'synthetic archived'},str(uuid4()));approval=repo.submit('chat',{'message':'synthetic pending'},str(uuid4()));unknown=repo.submit('chat',{'message':'synthetic uncertain'},str(uuid4()))
 with repo.connect() as db:
  for item,state in ((task,'succeeded'),(approval,'awaiting_approval'),(unknown,'cancelled')):
   db.execute('UPDATE durable_tasks SET state=?,updated_at=? WHERE id=?',(state,time.time()-40*86400,item['id']))
  db.execute("INSERT INTO task_provider_calls VALUES(?,0,'hash','unknown',NULL,?)",(unknown['id'],time.time()-40*86400))
 result=op.cleanup(cfg);assert result['archived_tasks']==1
 archived=repo.get(task['id']);assert archived['error_code']=='TASK_ARCHIVED' and archived['result']['archived']
 assert repo.resume(task['id'])['state']=='succeeded'
 assert repo.get(approval['id'])['state']=='awaiting_approval'
 assert repo.get(unknown['id'])['error_code'] is None
 assert not repo.claim('synthetic-worker')
 with repo.connect() as db:assert db.execute("SELECT state FROM task_provider_calls WHERE task_id=?",(unknown['id'],)).fetchone()[0]=='unknown'


def test_restore_stops_unfinished_work_instead_of_repeating_old_requests(protected):
 c,app,cfg=protected;repo=app.state.tasks
 task=repo.submit('chat',{'message':'synthetic accepted before backup'},str(uuid4()))
 (cfg.root/'data/clock.json').write_text(json.dumps({'now':'2026-11-21T12:00:00+00:00'}))
 backup,_=op.snapshot(cfg)
 (cfg.root/'data/clock.json').write_text(json.dumps({'now':'2026-11-22T12:00:00+00:00'}))
 op.restore(cfg,backup)
 current=repo.get(task['id']);assert current['state']=='needs_review' and current['error_code']=='RESTORE_REVIEW_REQUIRED'
 with pytest.raises(Exception) as error:repo.resume(task['id'])
 assert getattr(error.value,'code',None)=='TASK_INPUT_CHANGED'
 assert not repo.claim('worker-after-restore')
 assert json.loads((cfg.root/'data/clock.json').read_text())['now'].startswith('2026-11-21')


def test_interrupted_restore_fails_closed_until_recovery_finishes(protected,monkeypatch):
 c,app,cfg=protected;backup,_=op.snapshot(cfg)
 original=op.os.replace;injected=[False]
 def fail_once(source,target):
  if Path(target)==cfg.access and not injected[0]:injected[0]=True;raise OSError('synthetic interrupted replacement')
  return original(source,target)
 monkeypatch.setattr(op.os,'replace',fail_once)
 with pytest.raises(OSError):op.restore(cfg,backup)
 assert (cfg.root/'restore-transaction.json').exists()
 from backend.release.controller import start
 with pytest.raises(ValueError,match='interrupted restore'):start(cfg)
 monkeypatch.setattr(op.os,'replace',original)
 assert op.restore(cfg,backup)['restored'] and not (cfg.root/'restore-transaction.json').exists()
