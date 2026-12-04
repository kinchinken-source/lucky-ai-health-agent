"""Destructive recovery rehearsal ONLY on an explicitly synthetic QA instance.

Reuses the real release CLI, systemd API/Worker processes and encrypted backup.
Never accepts the personal root or a public service.
"""
from pathlib import Path
import argparse,json,subprocess,sqlite3,time
from contextlib import contextmanager
import httpx
from backend.release.config import ReleaseConfig

REPO=Path(__file__).resolve().parents[2]
def main():
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();cfg=ReleaseConfig.read(a.root)
 if cfg.root.parent!=Path('/tmp') or not cfg.root.name.startswith('lucky27-protected-qa-') or not cfg.synthetic or not cfg.fake:raise ValueError('Disposable synthetic fixture instance required')
 result={'synthetic':True,'instance_id':cfg.instance_id,'provider':'declared fixture; not quality evaluation','steps':[]}
 def command(*args):
  at=time.monotonic();r=subprocess.run([str(REPO/'scripts/lucky-release'),'--root',str(cfg.root),*args],cwd=REPO,capture_output=True,text=True)
  if r.returncode:
   (cfg.root/'operations-command-failure.json').write_text(json.dumps({'command':args[0],'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr},indent=2))
   raise RuntimeError('Release command failed: '+args[0]+' '+r.stderr[-1000:])
  result['steps'].append({'command':args[0],'seconds':round(time.monotonic()-at,3),'result':json.loads(r.stdout) if r.stdout.startswith('{') else r.stdout.strip()})
  return json.loads(r.stdout) if r.stdout.startswith('{') else r.stdout.strip()
 @contextmanager
 def client():
  with httpx.Client(base_url=f'http://127.0.0.1:{cfg.port}',headers={'Origin':f'http://127.0.0.1:{cfg.port}'},timeout=60) as c:
   assert c.post('/access/login',json={'password':'fictional-test-password-v27'}).status_code==200
   yield c
 with client() as c:
  assert c.get('/api/healthcheck').json()['synthetic'];cycles=c.get('/api/planning/rolling/cycles').json();assert len(cycles)>=2
  today=c.get('/api/healthcheck').json()['today'];assert c.post('/api/health/daily',json={'date':today,'steps':4321}).is_success
  before=[(x['id'],x['version'],x['published_version']) for x in cycles]
  with sqlite3.connect(cfg.checkpoint) as db:cp_before=db.execute('SELECT COUNT(*) FROM checkpoints').fetchone()[0]
  assert cp_before>0
  backup=command('backup')['backup'];drill=command('drill','--backup',backup);assert drill['passed']
  assert c.get('/api/healthcheck').status_code==200,'ordinary backup must preserve login'
  assert c.post('/api/health/daily',json={'date':today,'steps':9999}).is_success
  command('restore','--backup',backup,'--confirm-instance',cfg.instance_id)
  assert c.get('/api/healthcheck').status_code==401,'restoration must revoke sessions'
 with client() as c:
  assert c.get('/api/health/summary').json()['days'][-1]['steps']==4321
  restored=c.get('/api/planning/rolling/cycles').json();assert [(x['id'],x['version'],x['published_version']) for x in restored]==before
  with sqlite3.connect(cfg.checkpoint) as db:assert db.execute('SELECT COUNT(*) FROM checkpoints').fetchone()[0]==cp_before
  assert restored[0]['previous_plan_id'] or restored[1]['previous_plan_id']
 old=json.loads((cfg.root/'instance.json').read_text())['release_id'];staged=command('build','--ref','HEAD','--label','same-code-operational-rollback-rehearsal')['release_id']
 command('deploy','--release',staged);assert json.loads((cfg.root/'instance.json').read_text())['release_id']==staged
 command('rollback','--confirm-instance',cfg.instance_id);assert json.loads((cfg.root/'instance.json').read_text())['release_id']==old
 with client() as c:
  assert c.get('/api/health/summary').json()['days'][-1]['steps']==4321
  restored=c.get('/api/planning/rolling/cycles').json();assert [(x['id'],x['version'],x['published_version']) for x in restored]==before
 command('cleanup');status=command('check');assert status['active'] and status['synthetic']
 result.update(passed=True,checkpoints=cp_before,plan_versions_preserved=True,sessions_revoked_on_restore=True,old_release=old,rehearsed_release=staged,rollback_scope='paired snapshot + immutable build of same code; incompatible-schema downgrade not claimed')
 (cfg.root/'operations-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));print(json.dumps({'passed':True,'evidence':str(cfg.root/'operations-result.json')}))
if __name__=='__main__':main()
