from pathlib import Path
import json,statistics,math,sys,collections

def pct(v,p):return sorted(v)[max(0,math.ceil(len(v)*p)-1)] if v else None

def summarize(master):
 cells=json.loads((master/'matrix.json').read_text());out=[]
 for cell in cells:
  root=Path(cell['root']);requests=[json.loads(x) for x in (root/'requests.jsonl').read_text().splitlines()];resources=[json.loads(x) for x in (root/'resources.jsonl').read_text().splitlines()]
  groups=collections.defaultdict(list)
  for row in requests:groups[(row['endpoint'],row['method'])].append(row)
  for (ep,method),rows in groups.items():
   lat=[r['latency_ms'] for r in rows];success=[r for r in rows if not r['error'] and r['http_status'] and r['http_status']<400];elapsed=max(.001,max(r['at'] for r in requests)-min(r['at']-r['latency_ms']/1000 for r in requests))
   out.append(dict(phase=cell['phase'],workload=cell['workload'],users=cell['users'],endpoint=ep,method=method,samples=len(rows),duration_seconds=elapsed,configured_load_seconds=cell['duration'],
    rps=len(rows)/elapsed,success_rps=len(success)/elapsed,success_samples=len(success),
    success_p50_ms=pct([r['latency_ms'] for r in success],.5),success_p95_ms=pct([r['latency_ms'] for r in success],.95),success_p99_ms=pct([r['latency_ms'] for r in success],.99),success_p99_stable=len(success)>=1000,tasks_per_minute=len(success)*60/elapsed if cell['workload']=='D' and (method=='TASK' or ep=='/api/chat') else None,
    p50_ms=pct(lat,.5),p95_ms=pct(lat,.95),p99_ms=pct(lat,.99),p99_stable=len(rows)>=1000,error_rate=1-len(success)/len(rows),
    statuses=dict(collections.Counter(str(r['http_status']) for r in rows)),cpu_mean_percent=statistics.mean(r['cpu_percent'] for r in resources) if resources else None,
    rss_max_bytes=max((r['rss_bytes'] for r in resources),default=None),root=str(root)))
 (master/'summary.json').write_text(json.dumps(out,indent=2));return out
if __name__=='__main__':
 for row in summarize(Path(sys.argv[1])):print(row['workload'],row['users'],row['endpoint'],round(row['rps'],1),round(row['p95_ms'],2),round(row['error_rate'],3))
