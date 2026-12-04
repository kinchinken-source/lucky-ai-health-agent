"""Reproducible one-host matrix; every cell starts from the same SQLite backup."""
from pathlib import Path
import argparse,os,json,tempfile,subprocess,sys,time,shutil,sqlite3,socket
import httpx
REPO=Path(__file__).resolve().parents[1];PY=REPO/'.venv-2/bin/python';TOOLS=Path('/tmp/lucky24-tools/venv/bin');BASE=Path(os.getenv('LUCKY24_RESULTS_DIR','/tmp/lucky24-results'))

def launch(cmd,root,env,log):
 full=['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--proc','/proc','--dev','/dev','--chdir',str(REPO),*cmd]
 return subprocess.Popen(full,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)

def ready(port,proc):
 for _ in range(100):
  if proc.poll() is not None:raise RuntimeError('Synthetic server exited')
  try:
   h=httpx.get(f'http://127.0.0.1:{port}/api/healthcheck',timeout=1)
   if h.status_code==200 and h.json()['synthetic']:return
  except httpx.HTTPError:pass
  time.sleep(.1)
 raise RuntimeError('Synthetic startup timed out')

def source_hashes():
 import hashlib
 return {str(p.relative_to(REPO)):hashlib.sha256(p.read_bytes()).hexdigest() for folder in ('backend','performance') for p in sorted((REPO/folder).rglob('*.py'))}

def main():
 p=argparse.ArgumentParser();p.add_argument('--phase',required=True);p.add_argument('--duration',type=int,default=12);p.add_argument('--workloads',default='ABCD');p.add_argument('--users',default='1,5,10,20');p.add_argument('--optimized',action='store_true');p.add_argument('--wal',action='store_true');p.add_argument('--durable',action='store_true');p.add_argument('--no-admission',action='store_true');p.add_argument('--repetitions',type=int,default=1);p.add_argument('--seed-dir',type=Path);p.add_argument('--rag-index',type=Path,default=Path(os.getenv('LUCKY24_PUBLIC_INDEX','/tmp/lucky-public-index')));p.add_argument('--tools-bin',type=Path,default=TOOLS);args=p.parse_args()
 master=Path(tempfile.mkdtemp(prefix='lucky24-'+args.phase+'-'));BASE.mkdir(exist_ok=True,parents=True);(BASE/(args.phase+'-root.txt')).write_text(str(master))
 env=os.environ|{'PYTHONPATH':str(REPO),'PYTHONDONTWRITEBYTECODE':'1','DEEPSEEK_API_KEY':'','OPENAI_API_KEY':'','LUCKY_SYNTHETIC':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','ANONYMIZED_TELEMETRY':'False','TOKENIZERS_PARALLELISM':'false'}
 if args.duration<1 or not 1<=args.repetitions<=10:raise ValueError('Invalid bounded experiment duration/repetitions')
 seed=args.seed_dir
 if seed is None:
  seed=Path(tempfile.mkdtemp(prefix='lucky24-seed-'));env['LUCKY24_ROOT']=str(seed)
  with (seed/'seed.log').open('w') as log:
   r=launch([str(PY),'-B','-m','performance.seed'],seed,env,log);r.wait();assert r.returncode==0,(seed/'seed.log').read_text()
 else:
  if not (seed/'seed.json').is_file() or not (seed/'synthetic.sqlite').is_file():raise ValueError('Synthetic seed input is incomplete')
 # Reuse only the previously built PUBLIC guideline index, never a health database.
 source=args.rag_index;public_index=master/'rag';shutil.copytree(source,public_index)
 results=[];frozen=source_hashes();(master/'source-sha256.json').write_text(json.dumps(frozen,indent=2))
 for repetition in range(1,args.repetitions+1):
  for workload in args.workloads:
   for users in map(int,args.users.split(',')):
    root=Path(tempfile.mkdtemp(prefix=f'lucky24-{args.phase}-{workload}-c{users}-'));env.update(LUCKY24_ROOT=str(root),LUCKY_PERFORMANCE_RUN_ID=f'{args.phase}-{workload}-{users}-r{repetition}',LUCKY_PERFORMANCE_WORKLOAD=workload,
     LUCKY_PUBLIC_CACHE_ENABLED='1' if args.optimized else '0',LUCKY_CONCURRENCY_ENABLED='1' if args.optimized and not args.no_admission else '0',LUCKY_DB_WAL='1' if args.wal else '0',LUCKY_DB_BATCH_READS='1' if args.optimized else '0')
    shutil.copy2(seed/'synthetic.sqlite',root/'synthetic.sqlite');shutil.copy2(seed/'synthetic.checkpoints.sqlite',root/'synthetic.checkpoints.sqlite');shutil.copy2(seed/'seed.json',root/'seed.json');shutil.copytree(public_index,root/'rag');env['LUCKY_RAG_INDEX_DIR']=str(root/'rag');env['TMPDIR']=str(root)
    with socket.socket() as s:
     s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    env.update(LUCKY_DB_PATH=str(root/'synthetic.sqlite'),LUCKY_SYNTHETIC_DATE='2026-11-12',LUCKY_PLANNING_ENABLED='1',LUCKY_PLANNING_ROLLING_ENABLED='1',LUCKY_AGENT_PRODUCT_ENABLED='1');env['LUCKY24_PORT']=str(port);env['LUCKY_TASKS_ENABLED']='1' if args.durable else '0';env['LUCKY24_DURABLE']='1' if args.durable else '0'
    with (root/'server.log').open('w') as log:
     server=launch([str(PY),'-B','-m','uvicorn','performance.fixture:app','--host','127.0.0.1','--port',str(port),'--no-access-log'],root,env,log)
     try:
      ready(port,server)
      worker=None
      if args.durable:
       worker=launch([str(PY),'-B','-m','backend.tasks.worker','--fake'],root,env,log)
      if workload=='C':
       r=httpx.post(f'http://127.0.0.1:{port}/api/performance/retrieval',json={'query':'一般成年人每周身体活动和肌肉强化活动指南'},timeout=60);assert r.status_code==200,r.text
      sampler=subprocess.Popen([str(args.tools_bin/'python'),str(REPO/'performance/sample_resources.py'),str(server.pid)+(','+str(worker.pid) if worker else ''),str(root/'resources.jsonl')],env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
      cmd=[str(args.tools_bin/'locust'),'-f',str(REPO/'performance/locustfile.py'),'--headless','--host',f'http://127.0.0.1:{port}','-u',str(users),'-r',str(users),'--run-time',str(args.duration)+'s','--stop-timeout','20' if args.durable else '5','--only-summary','--csv',str(root/'locust'),'--exit-code-on-error','0']
      started=time.time()
      with (root/'locust.log').open('w') as output:r=subprocess.run(cmd,env=env,stdout=output,stderr=subprocess.STDOUT)
      sampler.terminate();sampler.wait(timeout=5)
      metrics=httpx.get(f'http://127.0.0.1:{port}/api/performance/metrics').json();(root/'metrics-summary.json').write_text(json.dumps(metrics,indent=2))
      with sqlite3.connect(root/'synthetic.sqlite') as database:
       task_states=dict(database.execute('SELECT state,COUNT(*) FROM durable_tasks GROUP BY state').fetchall()) if database.execute("SELECT 1 FROM sqlite_master WHERE name='durable_tasks'").fetchone() else {}
      if source_hashes()!=frozen:raise RuntimeError('Source changed during load run; refuse a mixed-version comparison')
      cell=dict(repetition=repetition,connection_cache=env.get('LUCKY_DB_CONNECTION_CACHE','0')=='1',write_fairness=env.get('LUCKY_DB_WRITE_FAIRNESS','0')=='1',fake_llm_delay_seconds=float(env.get('LUCKY_FAKE_LLM_DELAY','.08')),seed_sha256=__import__('hashlib').sha256((seed/'synthetic.sqlite').read_bytes()).hexdigest(),task_states=task_states,phase=args.phase,workload=workload,users=users,root=str(root),duration=args.duration,started=started,locust_exit=r.returncode,data=seed.name,optimized=args.optimized,wal=args.wal,admission=not args.no_admission and args.optimized,durable=args.durable,source_sha256=source_hashes())
      results.append(cell);(master/'matrix.json').write_text(json.dumps(results,indent=2));print('CELL',args.phase,workload,users,r.returncode,root,flush=True)
     finally:
      import signal
      if locals().get('worker') and worker.poll() is None:
       os.killpg(worker.pid,signal.SIGINT);worker.wait(timeout=15)
      if server.poll() is None:os.killpg(server.pid,signal.SIGINT)
      try:server.wait(timeout=10)
      except subprocess.TimeoutExpired:os.killpg(server.pid,signal.SIGKILL);server.wait()
 print('MATRIX',master,flush=True)
if __name__=='__main__':main()
