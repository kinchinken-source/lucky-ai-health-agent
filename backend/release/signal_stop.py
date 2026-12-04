"""Drain the exact supervised instance before systemd stops remaining processes."""
import argparse,json,os,signal,time
from pathlib import Path
from backend.release.config import ReleaseConfig
from backend.release.manager import ticks

def main():
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);cfg=ReleaseConfig.read(p.parse_args().root);file=cfg.root/'service.json'
 if not file.exists():return
 d=json.loads(file.read_text());pid=d['pid']
 try:command=Path('/proc',str(pid),'cmdline').read_bytes().replace(b'\0',b' ').decode()
 except OSError:return
 if ticks(pid)!=d['start_ticks'] or 'backend.release.manager' not in command or str(cfg.root) not in command:raise RuntimeError('Instance process identity changed; refusing to signal another process')
 os.kill(pid,signal.SIGTERM);deadline=time.monotonic()+285
 while ticks(pid)==d['start_ticks'] and time.monotonic()<deadline:time.sleep(.2)
if __name__=='__main__':main()
