"""Paired frozen-corpus retrieval experiment; raw candidates retain failures."""
import argparse,hashlib,importlib.util,json,math,os,platform,statistics,time
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--index',type=Path,required=True);p.add_argument('--engine',type=Path);p.add_argument('--holdout',action='store_true');p.add_argument('--rounds',type=int,default=3);a=p.parse_args()
    if not a.index.resolve().is_relative_to('/tmp') or not a.output.resolve().is_relative_to('/tmp'):raise ValueError('Isolated /tmp required')
    a.output.mkdir(exist_ok=False,parents=True)
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_EVIDENCE_CORE_ENABLED='1',LUCKY_RAG_INDEX_DIR=str(a.index.resolve()),HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',ANONYMIZED_TELEMETRY='False')
    if a.engine:
        spec=importlib.util.spec_from_file_location('paired_engine',a.engine);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);Engine=mod.Engine
    else:from backend.rag.engine import Engine
    cases_path=Path('evaluation/evidence_planning/holdout.json' if a.holdout else 'evaluation/evidence_v27/cases.json')
    cases=json.loads(cases_path.read_text());cases=cases['cases'] if isinstance(cases,dict) else cases
    started=time.perf_counter();engine=Engine();engine.search('一般成年人日常步行活动',method='hybrid_reranker');cold=time.perf_counter()-started
    rows=[]
    with (a.output/'raw.jsonl').open('w') as out:
        for repeat in range(a.rounds):
            for c in cases:
                r=engine.search(c['query'],method='hybrid_reranker');ids=[e['id'] for e in r['evidence']]
                gold=c.get('relevant_ids', [c['expected_source']] if c.get('expected_source') else [])
                row=dict(case_id=c['id'],query=c['query'],group=c.get('group','holdout'),repeat=repeat,status=r['status'],selected=ids,latency_ms=r['latency_ms'],timings_ms=r.get('timings_ms'),candidates=[{k:e[k] for k in ('id','similarity','bm25_score','rerank_score') if k in e} for e in r.get('candidates',[])],rejection_reason=r.get('rejection_reason'))
                row.update(recall_at_3=len(set(ids)&set(gold))/len(gold) if gold else None,abstained=not ids if not gold else None)
                rows.append(row);out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
            print('round',repeat+1,flush=True)
    summary={}
    for group in {r['group'] for r in rows}:
        rs=[r for r in rows if r['group']==group];pos=[r['recall_at_3'] for r in rs if r['recall_at_3'] is not None];neg=[r['abstained'] for r in rs if r['abstained'] is not None];lat=sorted(r['latency_ms'] for r in rs)
        summary[group]=dict(unique_cases=len(rs)//a.rounds,samples=len(rs),recall_at_3=statistics.mean(pos) if pos else None,abstention_rate=statistics.mean(neg) if neg else None,false_answer_rate=1-statistics.mean(neg) if neg else None,**{f'p{q}_ms':lat[math.ceil(q/100*len(lat))-1] for q in (50,95,99)},p99_stable=False)
    (a.output/'summary.json').write_text(json.dumps(dict(summary=summary,cold_seconds=cold,cases_sha256=hashlib.sha256(cases_path.read_bytes()).hexdigest(),engine_sha256=hashlib.sha256((a.engine or Path('backend/rag/engine.py')).read_bytes()).hexdigest(),rounds=a.rounds,python=platform.python_version(),cpu_threads=engine.cfg.cpu_threads,human_gold_review='pending'),ensure_ascii=False,indent=2))
    (a.output/'bad-cases.json').write_text(json.dumps([r for r in rows if r['recall_at_3'] is not None and r['recall_at_3']<1 or r['abstained'] is False],ensure_ascii=False,indent=2))
if __name__=='__main__':main()
