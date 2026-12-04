"""Supervise only this private instance's API and separate durable Worker."""
import os,sys,json,time,signal,subprocess,threading,logging,logging.handlers
from pathlib import Path
from backend.release.config import ReleaseConfig

def ticks(pid):
    try:return Path('/proc',str(pid),'stat').read_text().rsplit(')',1)[1].split()[19]
    except (OSError,IndexError):return None

def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();cfg=ReleaseConfig.read(a.root)
    stop=threading.Event();children={};restarts=[]
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,lambda *_:stop.set())
    os.umask(0o077)
    def logger(name):
        log=logging.getLogger('release.'+name);log.setLevel(logging.INFO)
        handler=logging.handlers.RotatingFileHandler(cfg.root/'logs'/(name+'.log'),maxBytes=5*1024*1024,backupCount=3,encoding='utf-8');log.addHandler(handler);return log
    log=logger('service')
    def save_pids():
        value=dict(pid=os.getpid(),start_ticks=ticks(os.getpid()),children={role:proc.pid for role,proc in children.items()},source=str(cfg.source))
        temp=cfg.root/'service.json.tmp';temp.write_text(json.dumps(value));temp.chmod(0o600);temp.replace(cfg.root/'service.json')
    def launch(role):
        cmd=[str(cfg.python),'-B','-m']+(['uvicorn','backend.release.serve:app','--host','127.0.0.1','--port',str(cfg.port),'--no-access-log','--no-proxy-headers','--log-level','warning'] if role=='api' else ['backend.release.worker'])
        env=os.environ|dict(LUCKY_INSTANCE_ROOT=str(cfg.root),LUCKY_PROCESS_ROLE=role,TMPDIR=str(cfg.root/'tmp'),PYTHONDONTWRITEBYTECODE='1')
        proc=subprocess.Popen(cmd,cwd=cfg.source,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
        target=logger(role)
        def capture():
            for line in iter(proc.stdout.readline,b''):
                # Never run SDK/debug logging or HTTP access logs. This captures
                # bounded process diagnostics, not request or model bodies.
                target.info(line.decode(errors='replace')[:16000].rstrip())
        threading.Thread(target=capture,daemon=True).start();children[role]=proc;save_pids();log.info('started role=%s',role)
    (cfg.root/'tmp').mkdir(exist_ok=True,mode=0o700)
    try:
        launch('api');launch('worker')
        while not stop.wait(1):
            for role,proc in list(children.items()):
                if proc.poll() is not None:
                    log.warning('exited role=%s code=%s',role,proc.returncode);restarts=[t for t in restarts if time.time()-t<300];restarts.append(time.time())
                    if len(restarts)>5:raise RuntimeError('Repeated startup failure; inspect private diagnostics')
                    if stop.wait(3):break
                    launch(role)
    finally:
        for proc in children.values():
            if proc.poll() is None:os.killpg(proc.pid,signal.SIGTERM)
        deadline=time.monotonic()+270
        while any(proc.poll() is None for proc in children.values()) and time.monotonic()<deadline:time.sleep(.2)
        for proc in children.values():
            if proc.poll() is None:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        (cfg.root/'service.json').unlink(missing_ok=True);log.info('stopped')
if __name__=='__main__':main()
