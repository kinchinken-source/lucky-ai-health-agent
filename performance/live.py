"""Small paid concurrency/quality acceptance, strictly synthetic and budgeted.
Run once per new root. Browser follow-up reuses the same cumulative ledger.
"""
from pathlib import Path
import os,json,tempfile,subprocess,time,socket,signal,shutil,concurrent.futures,sys
from uuid import uuid4
from datetime import date,timedelta
import httpx
from performance.live_support import Ledger
from backend.config import Settings
from performance.faults import wait_for
REPO=Path(__file__).resolve().parents[1];PY=REPO/'.venv-2/bin/python';BASE=Path(os.getenv('LUCKY24_RESULTS_DIR','/tmp/lucky24-results'))
def main():
 BASE.mkdir(exist_ok=True,parents=True)
 root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(tempfile.mkdtemp(prefix='lucky24-live-'));
 if (root/'evaluation.json').exists() and not (root/'usage-before-reconciliation.json').exists():raise RuntimeError('Refuse an automatic billed rerun')
 (BASE/'live-root.txt').write_text(str(root));os.environ['LUCKY_DB_PATH']=str(root/'configuration-only.sqlite');secret=Settings.from_env().api_key;ledger=Ledger(root,secret)
 print('KEY_PRESENT',bool(secret),flush=True)
 if not secret:ledger.save(Path('preflight.json'),{'key_present':False});return
 with httpx.Client(timeout=30,follow_redirects=False) as c:
  r=c.get('https://api.deepseek.com/models',headers={'Authorization':'Bearer '+secret});models=[m['id'] for m in r.json().get('data',[])] if r.status_code==200 else []
  ledger.save(Path('preflight.json'),dict(key_present=True,status=r.status_code,models=models,model_available='deepseek-flash' in models,model='deepseek-flash',base_url='https://api.deepseek.com',sdk_retries=0,prices_cny_per_million={'offpeak':[.02,1,4],'peak':[.04,2,8]},budget_cny=15,request_limit=120,concurrency=3))
  if r.status_code!=200 or 'deepseek-flash' not in models:print('PREFLIGHT_STOP',r.status_code);return
 # Ensure the file exists without reserving a model call.
 with ledger.locked():pass
 
 if not (root/'rag').exists():shutil.copytree('/tmp/lucky23-live-88xg_5c4/rag',root/'rag')
 env=os.environ|{'LUCKY24_LIVE_ROOT':str(root),'LUCKY_SYNTHETIC':'1','LUCKY_RAG_INDEX_DIR':str(root/'rag'),'PYTHONDONTWRITEBYTECODE':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','TOKENIZERS_PARALLELISM':'false','TMPDIR':str(root)}
 handles=[];services=[];clients=[];results=[]
 def launch(args,name,scenario):
  f=(root/(name+'-'+str(int(time.time()))+'.log')).open('w');handles.append(f)
  p=subprocess.Popen(['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--proc','/proc','--dev','/dev','--chdir',str(REPO),str(PY),'-B',*args],env=env|{'LUCKY24_SCENARIO':scenario},stdout=f,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True);services.append(p);return p
 def call(c,method,path,body=None):
  r=c.request(method,'/api'+path,json=body) if body is not None else c.request(method,'/api'+path)
  if r.status_code not in (200,201,202):raise RuntimeError(path+': '+str(r.status_code)+' '+r.text[:400])
  return r.json()
 def task(c,kind,payload):
  key=str(uuid4());a=call(c,'POST','/tasks',dict(kind=kind,payload=payload,idempotency_key=key));duplicate=call(c,'POST','/tasks',dict(kind=kind,payload=payload,idempotency_key=key));assert duplicate['id']==a['id']
  def terminal():
   d=call(c,'GET','/tasks/'+a['id']);return d if d['state'] not in ('queued','running') else None
  return wait_for(terminal,240)
 def scenario(index):
  name=['activity-strength-live','nutrition-balanced-live','activity-mobility-live'][index];c=clients[index];out=dict(scenario=name,synthetic=True,scientific_suitability='pending');started=time.perf_counter()
  try:
   
   if not call(c,'GET','/pets/current')['pet']:call(c,'POST','/pets',{'name':'Synthetic '+str(index),'species':'cat'})
   call(c,'PUT','/planning/profile',dict(age_years=34,adult_confirmed=True,general_lifestyle_confirmed=True,suitability_confirmed=True,available_minutes=[25,0,25,0,20,20,0],training_days=[0,2,4,5],experience='beginner',structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,equipment_ids=['wall','chair','dumbbell'],experience_confirmed=True,allergy_status='known',allergen_ids=[])))
   for i in range(21):
    if i in (0,5):continue
    call(c,'POST','/health/daily',dict(date=str(date(2026,11,10)-timedelta(days=20-i)),steps=None if i%8==0 else 3000+index*1000+i*15,active_kcal=None if i%7==0 else 140+i,sleep_hours=None if i%9==0 else 7.1,confirm_replace=True))
   chat=task(c,'chat',dict(message='请查询今天的健康记录和宠物状态，只描述记录，明确缺失为未知，不给活动量建议。'))
   out['chat']=chat;assert chat['state']=='succeeded' and len(chat['result']['tools_used'])>=2,chat
   assert str(3000+index*1000+20*15) in chat['result']['reply'].replace(',',''),chat['result']['reply']
   # Separate explicit goals, same confirmed minutes and equipment; no automatic approval.
   domain='nutrition' if index==1 else 'activity';focus=['strength','balanced_foods','mobility'][index]
   g=call(c,'POST','/planning/rolling/goals',dict(contract_version='planning-v2.3',title=['初学者建立基础力量习惯','改善餐食组成和食物组多样性','建立日常活动度和恢复习惯'][index],primary_domain=domain,focus=focus))
   plan=task(c,'start_cycle',dict(idempotency_key=str(uuid4()),goal_id=g['id'],start_date='2026-11-10',timezone='Asia/Shanghai'));out['plan_task']=plan;cy=plan.get('result') or {};draft=cy.get('latest_draft');out['status']=cy.get('status');assert draft,plan
   from backend.planning.rich import CATALOG
   choices=draft['selections'];active=[x for day in draft['days'] for x in day['items'] if x['kind']!='rest'];out['quality']=dict(slot_coverage=len({x['slot_id'] for x in choices})/len(active),catalog_valid=all(x['catalog_id'] in CATALOG for x in choices),hard_errors=draft['review']['hard_errors'],review_issues=draft['review']['review_issues'],minutes=[sum(x['minutes'] for x in d['items']) for d in draft['days']],published_version=cy['published_version'],rest_evidence_empty=all(not x['evidence_ids'] for day in draft['days'] for x in day['items'] if x['kind']=='rest'))
   assert out['quality']['slot_coverage']==1 and not out['quality']['hard_errors'] and cy['published_version'] is None
   out['passed']=cy['status'] in ('awaiting_approval','needs_review')
  except Exception as e:out.update(passed=False,error_type=type(e).__name__,error=str(e)[:1500])
  out['latency_seconds']=time.perf_counter()-started;ledger.save(Path(name+'-result-verified.json'),out);print('LIVE_CASE',name,out['passed'],out.get('status'),flush=True);return out
 try:
  for name in ['activity-strength-live','nutrition-balanced-live','activity-mobility-live']:
   with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
   server=launch(['-m','uvicorn','performance.live_app:app','--host','127.0.0.1','--port',str(port),'--no-access-log'],name+'-api',name);c=httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=30);clients.append(c)
   def ready():
    try:return c.get('/api/healthcheck').status_code==200
    except httpx.HTTPError:return False
   wait_for(ready);launch(['-m','performance.live_app'],name+'-worker',name)
  with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(scenario,range(3)))
 finally:
  ledger.save(Path('evaluation-verified.json'),results)
  for p in services:
   if p.poll() is None:os.killpg(p.pid,signal.SIGINT)
  for p in services:
   try:p.wait(timeout=20)
   except subprocess.TimeoutExpired:os.killpg(p.pid,signal.SIGKILL);p.wait()
  for c in clients:c.close()
 print('LIVE_ROOT',root,flush=True)
if __name__=='__main__':main()
