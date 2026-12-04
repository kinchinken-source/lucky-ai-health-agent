"""Paid multi-round clarification, queue cancellation/resume, duplicate receipt.
Uses the same cumulative ledger and a real separate Worker. No approvals by LLM.
"""
from pathlib import Path
import os,json,sys,subprocess,signal,time
from uuid import uuid4
from performance.faults import wait_for

def main():
 root=Path(sys.argv[1]).resolve();os.environ.update(LUCKY24_LIVE_ROOT=str(root),LUCKY24_SCENARIO='followup',LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(root/'rag'),PYTHONDONTWRITEBYTECODE='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TMPDIR=str(root))
 from performance.live_app import app,ledger
 from fastapi.testclient import TestClient
 if (root/'followup-result.json').exists():raise RuntimeError('Refuse automatic paid follow-up rerun')
 repo=Path(__file__).resolve().parents[1];worker=None;result=dict(synthetic=True)
 def request(c,method,path,body=None):
  r=c.request(method,'/api'+path,json=body) if body is not None else c.request(method,'/api'+path)
  assert r.status_code in (200,201,202),(r.status_code,r.text[:300]);return r.json()
 def task(c,payload,key):return request(c,'POST','/tasks',dict(idempotency_key=key,kind='chat',payload=payload))
 def done(c,tid):
  d=request(c,'GET','/tasks/'+tid);return d if d['state'] not in ('queued','running') else None
 def count():return len(json.loads((root/'usage.json').read_text())['requests'])
 try:
  with TestClient(app) as c:
   before=count();key=str(uuid4());payload={'message':'我是初学者，想建立力量活动习惯，每周四天空闲。请先查看已有资料，信息不足时给我需求确认卡片并少量提问，不替我批准或生成计划。'}
   first=task(c,payload,key);cancel=request(c,'POST','/tasks/'+first['id']+'/cancel');assert cancel['state']=='cancelled' and count()==before
   resumed=request(c,'POST','/tasks/'+first['id']+'/resume');assert resumed['id']==first['id']
   log=(root/'followup-worker.log').open('w');worker=subprocess.Popen(['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--proc','/proc','--dev','/dev','--chdir',str(repo),str(repo/'.venv-2/bin/python'),'-B','-m','performance.live_app'],env=os.environ,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True)
   first=wait_for(lambda:done(c,first['id']),210);result['first']=first;assert first['state']=='succeeded',first
   actions=first['result']['actions'];intake_id=next(a['intake_id'] for a in actions if a.get('intake_id'));intake=request(c,'GET','/planning/product/intakes/'+intake_id);result['initial_questions']=intake['questions'];assert 0<len(intake['questions'])<=2 and intake['plan_id'] is None
   payload2=dict(conversation_id=first['result']['conversation_id'],message='补充本次需求：我34岁，初学者，从2026-11-17开始，周期第1、3、5、6日有空。七日可用分钟30、0、30、0、25、20、0。熟悉哑铃、墙和椅子，没有已知食物过敏；目标是基础力量习惯。请补充同一份需求卡片，仍由我勾选确认适用范围，不批准发布。')
   second=task(c,payload2,str(uuid4()));second=wait_for(lambda:done(c,second['id']),210);result['second']=second;assert second['state']=='succeeded',second
   updated=request(c,'GET','/planning/product/intakes/'+intake_id);result['updated_intake']=updated;assert updated['plan_id'] is None and updated['profile']['available_minutes']==[30,0,30,0,25,20,0]
   preduplicate=count();duplicate=task(c,payload,key);assert duplicate['id']==first['id'] and duplicate['state']=='succeeded' and count()==preduplicate
   assert not request(c,'GET','/planning/rolling/cycles')
   result.update(passed=True,queued_cancel_no_charge=True,same_task_resumed=True,same_intake_updated=True,duplicate_no_model_call=True,actual_requests=count()-before,approvals=0)
 except Exception as e:result.update(passed=False,error_type=type(e).__name__,error=str(e)[:1500]);raise
 finally:
  ledger.save(Path('followup-result.json'),result)
  if worker and worker.poll() is None:os.killpg(worker.pid,signal.SIGINT);worker.wait(timeout=25)
 print('FOLLOWUP',result['passed'],result.get('actual_requests'),flush=True)
if __name__=='__main__':main()
