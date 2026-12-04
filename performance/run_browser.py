"""Formal mobile UI + durable real Worker on dedicated temporary ports.
Requires a previously preflighted live root; reuses its cumulative request ledger.
"""
from pathlib import Path
import os,json,sys,subprocess,signal,socket,time,shutil,argparse
from performance.faults import wait_for
import httpx
REPO=Path(__file__).resolve().parents[1];PY=REPO/'.venv-2/bin/python';NODE=REPO/'.tools/node-v22.23.3-linux-x64/bin/node'

def main():
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--frontend',type=Path,required=True);p.add_argument('--scenario',default='mobile-browser');p.add_argument('--recovery',action='store_true');args=p.parse_args();root=args.root.resolve();front=args.frontend.resolve()
 if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-live-') or not front.is_relative_to('/tmp'):raise ValueError('Dedicated temporary directories required')
 ledger=json.loads((root/'usage.json').read_text())
 if ledger['stop'] or any(r['status']=='reserved' for r in ledger['requests']):raise ValueError('Live ledger is stopped or unresolved')
 def port():
  with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
 api,web=port(),port();services=[];logs=[]
 env=os.environ|{'LUCKY24_LIVE_ROOT':str(root),'LUCKY24_SCENARIO':args.scenario,'LUCKY_SYNTHETIC':'1','LUCKY_RAG_INDEX_DIR':str(root/'rag'),'LUCKY_API_TARGET':f'http://127.0.0.1:{api}','LUCKY24_WEB_URL':f'http://127.0.0.1:{web}','PYTHONDONTWRITEBYTECODE':'1','HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1','TOKENIZERS_PARALLELISM':'false','TMPDIR':str(root),'PATH':str(NODE.parent)+':'+os.environ.get('PATH','')}
 run=root/('browser-attempt-'+str(int(time.time())));run.mkdir()
 for folder in ('browser-results','screenshots'):
  if (root/folder).exists():shutil.copytree(root/folder,run/('prior-'+folder))
 if args.recovery:env['LUCKY24_BROWSER_SPEC']='planning-v24-recovery.spec.ts'
 def launch(command,name,cwd):
  f=(run/(name+'.log')).open('w');logs.append(f)
  cmd=['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--bind',str(front.parent),str(front.parent),'--proc','/proc','--dev','/dev','--chdir',str(cwd),*command]
  pr=subprocess.Popen(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True);services.append(pr);return pr
 def available(url):
  try:return httpx.get(url,timeout=2).status_code==200
  except httpx.HTTPError:return False
 try:
  launch([str(PY),'-B','-m','uvicorn','performance.live_app:app','--host','127.0.0.1','--port',str(api),'--no-access-log'],'api',REPO);wait_for(lambda:available(f'http://127.0.0.1:{api}/api/healthcheck'),30)
  launch([str(PY),'-B','-m','performance.live_app'],'worker',REPO)
  launch([str(NODE),'node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',str(web),'--strictPort'],'web',front);wait_for(lambda:available(f'http://127.0.0.1:{web}'),30)
  browser=launch([str(NODE),'node_modules/@playwright/test/cli.js','test','--config','playwright.v24.config.ts'],'playwright',front);code=browser.wait(timeout=660)
  (run/'result.json').write_text(json.dumps(dict(exit=code,synthetic=True,api_port=api,web_port=web,scenario=args.scenario)))
  for name in ('browser-results.json','browser-product-result.json'):
   if (root/name).exists():shutil.copy2(root/name,run/name)
  print('BROWSER',code,run,flush=True)
 finally:
  for service in services:
   if service.poll() is None:os.killpg(service.pid,signal.SIGINT)
  for service in services:
   try:service.wait(timeout=25)
   except subprocess.TimeoutExpired:os.killpg(service.pid,signal.SIGKILL);service.wait()
if __name__=='__main__':main()
