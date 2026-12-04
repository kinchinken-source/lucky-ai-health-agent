"""Reproduce the V2.5 B/D stability comparison without touching a live service.

python -m performance.run_v25 --baseline-ref lucky-v24-baseline-20261113
Requires the existing isolated Locust environment (see performance/README.md).
All servers are loopback-only, synthetic and write-restricted by bubblewrap.
"""
from pathlib import Path
import argparse,io,json,os,subprocess,sys,tarfile,tempfile
from performance.run_matrix import REPO,PY,launch

def main():
    p=argparse.ArgumentParser();p.add_argument('--baseline-ref',default='lucky-v24-baseline-20261113')
    p.add_argument('--baseline-archive',type=Path,help='Audited public source-only V2.4 baseline')
    p.add_argument('--duration',type=int,default=60);p.add_argument('--repetitions',type=int,default=3)
    p.add_argument('--tools-bin',default='/tmp/lucky24-tools/venv/bin');p.add_argument('--workloads',default='BD')
    p.add_argument('--prepare-only',action='store_true');args=p.parse_args()
    if args.duration<60 or args.repetitions<3:raise ValueError('Stability acceptance requires >=60 seconds and >=3 rounds')
    if not args.workloads or set(args.workloads)-set('BD'):raise ValueError('Separate B/D stability workloads required')
    root=Path(tempfile.mkdtemp(prefix='lucky24-v25-reproduce-'));source=root/'baseline';source.mkdir()
    if args.baseline_archive:
        import hashlib
        archive=args.baseline_archive.read_bytes()
        revision='public-source-sha256:'+hashlib.sha256(archive).hexdigest()
    else:
        revision=subprocess.check_output(['git','rev-parse',args.baseline_ref],cwd=REPO,text=True).strip()
        archive=subprocess.check_output(['git','archive',revision],cwd=REPO)
    with tarfile.open(fileobj=io.BytesIO(archive),mode='r:*') as tar:
        tar.extractall(source,filter='data')
    patch=REPO/'performance/v25_baseline_probes.patch'
    subprocess.run(['git','apply','--check',str(patch)],cwd=source,check=True)
    subprocess.run(['git','apply',str(patch)],cwd=source,check=True)
    (source/'.venv-2').symlink_to(REPO/'.venv-2',target_is_directory=True)
    seed=Path(tempfile.mkdtemp(prefix='lucky24-v25-reproduce-seed-'))
    env=os.environ|{'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(REPO),'LUCKY24_ROOT':str(seed),
        'DEEPSEEK_API_KEY':'','OPENAI_API_KEY':'','LUCKY_SYNTHETIC':'1','LUCKY24_RESULTS_DIR':str(root),
        'LUCKY_FAKE_LLM_DELAY':'.75'}
    with (root/'seed.log').open('w') as log:
        proc=launch([str(PY),'-B','-m','performance.seed'],seed,env,log)
        if proc.wait()!=0:raise RuntimeError('Synthetic seed failed; see seed.log')
    if args.prepare_only:
        print('V25_PREPARED',root,'SEED',seed,flush=True);return
    commands=[];matrices=[]
    for phase,checkout,cache in [('before',source,'0'),('after',REPO,'1')]:
        for workload in args.workloads:
            name='v25-'+phase+'-'+workload.lower()
            cmd=[str(PY),'-B','-m','performance.run_matrix','--phase',name,'--optimized','--workloads',workload,
                 '--users','1,5,10,20','--duration',str(args.duration),'--repetitions',str(args.repetitions),
                 '--seed-dir',str(seed),'--tools-bin',args.tools_bin]
            cmd+=['--no-admission'] if workload=='B' else ['--durable']
            commands.append(dict(cwd=str(checkout),command=cmd,connection_cache=cache))
            with (root/(name+'.log')).open('w') as log:
                subprocess.run(cmd,cwd=checkout,env=env|{'PYTHONPATH':str(checkout),'LUCKY_DB_CONNECTION_CACHE':cache,'LUCKY_DB_WRITE_FAIRNESS':cache},stdout=log,stderr=subprocess.STDOUT,check=True)
            matrices.append(Path((root/(name+'-root.txt')).read_text()))
            print('Finished',name,flush=True)
    (root/'reproduction.json').write_text(json.dumps(dict(baseline=revision,commands=commands,matrices=list(map(str,matrices))),indent=2))
    subprocess.run([str(PY),'-B','-m','performance.analyze_v25',str(root/'analysis'),*map(str,matrices)],cwd=REPO,check=True)
    print('V25_RESULTS',root,flush=True)
if __name__=='__main__':main()
