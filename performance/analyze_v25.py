"""Per-run, per-endpoint analysis. Rejects truncated evidence and never counts
429/503 responses as successful throughput. Run after, not during, load tests.
Usage: python -m performance.analyze_v25 OUTPUT_DIR MATRIX_DIR [MATRIX_DIR ...]
"""
from pathlib import Path
from collections import defaultdict,Counter
import json,math,statistics,sys,sqlite3
from performance.summarize import summarize,pct

def distribution(values):
    return dict(samples=len(values),p50_ms=pct(values,.5),p95_ms=pct(values,.95),
                p99_ms=pct(values,.99),p99_stable=len(values)>=1000)

def analyze(master):
    cells=json.loads((master/'matrix.json').read_text());rows=summarize(master)
    for c in cells:
        root=Path(c['root']);groups=defaultdict(list);gauges=defaultdict(list)
        for line in (root/'metrics.jsonl').open():
            r=json.loads(line) # Truncation must be visible, not silently skipped.
            if r['run_id']!=f"{c['phase']}-{c['workload']}-{c['users']}-r{c['repetition']}":
                raise ValueError('Mixed run identities')
            groups[(r['role'],r['endpoint'],r['metric'],r['status'],r['detail'])].append(r['duration_ms'])
            for name in ('queue_length','active_tasks','active_agents','active_providers'):
                if name in r:gauges[name].append(r[name])
        stages=[dict(role=k[0],endpoint=k[1],metric=k[2],status=k[3],detail=k[4],**distribution(v)) for k,v in groups.items()]
        task_wait=[];tasks={}
        with sqlite3.connect(root/'synthetic.sqlite') as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='durable_tasks'").fetchone():
                tasks=dict(db.execute('SELECT state,COUNT(*) FROM durable_tasks GROUP BY state'))
                task_wait=[1000*r[0] for r in db.execute("SELECT MIN(e.at)-t.created_at FROM durable_tasks t JOIN task_events e ON t.id=e.task_id AND e.state='running' GROUP BY t.id")]
        for r in rows:
            if r['root']==str(root):r.update(repetition=c['repetition'])
        c=dict(c);c.pop('source_sha256',None)
        yield dict(cell=c,stages=stages,gauges={k:dict(max=max(v),mean=statistics.mean(v)) for k,v in gauges.items()},
                   task_states=tasks,task_first_claim_wait=distribution(task_wait),requests=[r for r in rows if r['root']==str(root)])

def main():
    out=Path(sys.argv[1]);out.mkdir(parents=True,exist_ok=True)
    results=[r for p in sys.argv[2:] for r in analyze(Path(p))]
    (out/'cells.json').write_text(json.dumps(results,indent=2))
    groups=defaultdict(list)
    for cell in results:
        for r in cell['requests']:groups[(r['phase'],r['workload'],r['users'],r['endpoint'],r['method'])].append(r)
    aggregate=[]
    for k,rs in groups.items():
        d=dict(phase=k[0],workload=k[1],users=k[2],endpoint=k[3],method=k[4],rounds=len(rs),
               samples=sum(r['samples'] for r in rs),success_samples=sum(r['success_samples'] for r in rs))
        for field in ('success_rps','error_rate','success_p50_ms','success_p95_ms','success_p99_ms','p95_ms','cpu_mean_percent','rss_max_bytes'):
            vs=[r[field] for r in rs if r[field] is not None]
            d[field]=dict(median=statistics.median(vs),min=min(vs),max=max(vs)) if vs else None
        d['p99_stable_in_every_round']=all(r['success_p99_stable'] for r in rs)
        n=d['samples'];bad=n-d['success_samples'];p=bad/n;z=1.96
        d['pooled_error_rate']=p
        d['pooled_error_wilson95_upper']=(p+z*z/(2*n)+z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)
        aggregate.append(d)
    (out/'comparison.json').write_text(json.dumps(aggregate,indent=2))
    print('Analyzed',len(results),'cells;',len(aggregate),'separate groups')
if __name__=='__main__':main()
