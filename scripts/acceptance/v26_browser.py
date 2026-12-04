"""Run the formal mobile UI, real API and separate durable Worker in isolation."""
from pathlib import Path
import argparse,json,os,signal,socket,subprocess,time
import httpx
from performance.faults import wait_for
REPO=Path(__file__).resolve().parents[2]
def main():
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--frontend',type=Path,required=True);a=p.parse_args()
 root=a.root.resolve();front=a.frontend.resolve()
 if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-live-v26-') or not front.is_relative_to('/tmp'):raise ValueError('Dedicated temporary roots required')
 u=json.loads((root/'usage.json').read_text())
 if u['stop'] or any(r['status']=='reserved' for r in u['requests']):raise ValueError('Unresolved ledger; no new model calls allowed')
 def port():
  with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
 api,web=port(),port();case='mobile-'+str(time.time_ns())[-8:];run=root/case;run.mkdir();logs=[];services=[]
 node=REPO/'.tools/node-v22.23.3-linux-x64/bin/node';py=REPO/'.venv-2/bin/python'
 env=os.environ|dict(LUCKY26_ROOT=str(root),LUCKY26_CASE=case,LUCKY26_WEB_URL=f'http://127.0.0.1:{web}',LUCKY_API_TARGET=f'http://127.0.0.1:{api}',PYTHONPATH=str(REPO),PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(root),PATH=str(node.parent)+':'+os.environ.get('PATH',''))
 def launch(cmd,name,cwd):
  f=(run/(name+'.log')).open('w');logs.append(f)
  proc=subprocess.Popen(['bwrap','--ro-bind','/','/','--bind',str(root),str(root),'--bind',str(front.parent),str(front.parent),'--proc','/proc','--dev','/dev','--chdir',str(cwd),*map(str,cmd)],env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True,stdin=subprocess.DEVNULL);services.append(proc);return proc
 def ready(url):
  try:return httpx.get(url,timeout=2).status_code==200
  except httpx.HTTPError:return False
 try:
  launch([py,'-B','-m','uvicorn','scripts.acceptance.v26_browser_app:app','--host','127.0.0.1','--port',api,'--no-access-log'],'api',REPO);wait_for(lambda:ready(f'http://127.0.0.1:{api}/api/healthcheck'),40)
  launch([py,'-B','-m','scripts.acceptance.v26_live_support'],'worker',REPO)
  launch([node,'node_modules/vite/bin/vite.js','--host','127.0.0.1','--port',web,'--strictPort'],'web',front);wait_for(lambda:ready(f'http://127.0.0.1:{web}'),30)
  proc=launch([node,'node_modules/@playwright/test/cli.js','test','--config','playwright.v26.config.ts'],'playwright',front);code=proc.wait(timeout=700)
  (run/'runner-result.json').write_text(json.dumps(dict(exit=code,api_port=api,web_port=web,case=case,synthetic=True)))
  print('V26_BROWSER',code,run,flush=True)
 finally:
  for pr in services:
   if pr.poll() is None:os.killpg(pr.pid,signal.SIGINT)
  for pr in services:
   try:pr.wait(timeout=25)
   except subprocess.TimeoutExpired:os.killpg(pr.pid,signal.SIGKILL);pr.wait()
  for f in logs:f.close()
if __name__=='__main__':main()
