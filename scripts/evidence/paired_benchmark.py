"""Serialize before/after and sealed holdout on the same CPU affinity."""
import argparse,hashlib,json,os,subprocess,sys
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--index',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--cpus',default='2,3');a=p.parse_args()
    root=Path(__file__).resolve().parents[2]
    if not a.output.resolve().is_relative_to('/tmp') or not a.index.resolve().is_relative_to('/tmp'):raise ValueError('Isolated /tmp experiment required')
    frozen=json.loads((root/'evaluation/evidence_planning/frozen-retrieval.json').read_text())
    assert all(hashlib.sha256((root/k).read_bytes()).hexdigest()==v for k,v in frozen.items()),'Frozen retrieval or holdout changed'
    a.output.mkdir(exist_ok=False,parents=True)
    for name,old,holdout in [('before',True,False),('after',False,False),('holdout-before',True,True),('holdout-after',False,True)]:
        cmd=['taskset','-c',a.cpus,sys.executable,'-B',str(root/'scripts/evidence/planning_benchmark.py'),'--index',str(a.index.resolve()),'--output',str((a.output/name).resolve()),'--rounds','3']
        if old:cmd+=['--engine',str(root/'evaluation/evidence_planning/baseline_engine.py')]
        if holdout:cmd+=['--holdout']
        print('starting',name,flush=True)
        with (a.output/(name+'.log')).open('w') as log:subprocess.run(cmd,cwd=root,env=os.environ|{'PYTHONPATH':str(root),'OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'2'},stdout=log,stderr=subprocess.STDOUT,check=True)
        print('completed',name,flush=True)
    (a.output/'experiment.json').write_text(json.dumps(dict(cpu_affinity=a.cpus,serial=True,rounds=3,frozen=frozen,public_only=True,paid_requests=0),indent=2))
if __name__=='__main__':main()
