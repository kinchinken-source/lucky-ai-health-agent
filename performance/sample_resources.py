import psutil,sys,time,json
from pathlib import Path
roots=[psutil.Process(int(x)) for x in sys.argv[1].split(',')];path=Path(sys.argv[2]);known={}
while True:
 try:
  processes=list({p.pid:p for root in roots for p in [root]+root.children(recursive=True)}.values());rss=0;cpu=0;pids=[]
  for p in processes:
   if p.pid not in known:known[p.pid]=p;known[p.pid].cpu_percent(None)
   rss+=p.memory_info().rss;cpu+=known[p.pid].cpu_percent(None);pids.append(p.pid)
  with path.open('a') as f:f.write(json.dumps(dict(at=time.time(),cpu_percent=cpu,rss_bytes=rss,pids=pids))+'\n')
  time.sleep(.5)
 except psutil.NoSuchProcess:break
