import os,sys,json,time,math,statistics
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',ANONYMIZED_TELEMETRY='False',TOKENIZERS_PARALLELISM='false')
from backend.rag.engine import Engine
from backend.config import ROOT

def metrics(ids,relevant,k):
    grades=[relevant.get(i,0) for i in ids[:k]]
    recall=sum(i in relevant for i in ids[:k])/len(relevant)
    mrr=next((1/(i+1) for i,g in enumerate(grades) if g>0),0)
    dcg=sum((2**g-1)/math.log2(i+2) for i,g in enumerate(grades))
    ideal=sum((2**g-1)/math.log2(i+2) for i,g in enumerate(sorted(relevant.values(),reverse=True)[:k]))
    return dict(recall=recall,mrr=mrr,ndcg=dcg/ideal if ideal else 0)

def main():
    started=time.perf_counter();engine=Engine();cold_ms=(time.perf_counter()-started)*1000
    cases=json.loads((ROOT/'evaluation/phase4_cases.json').read_text())['cases']
    output=dict(k=engine.cfg.top_k,candidate_k=engine.cfg.candidate_k,kb_version=engine.cfg.kb_version,
        embedding=engine.cfg.embedding.model_dump(),reranker=engine.cfg.reranker.model_dump(),cold_load_ms=cold_ms,
        human_review='pending',llm_calls=0,results={},bad_cases=[])
    for mode in ('none','cross_encoder'):
        # Warm each method once; record warm-up separately rather than hiding cold-start cost.
        warm=time.perf_counter();engine.search('一般成人睡眠习惯',mode);warm_ms=(time.perf_counter()-warm)*1000
        rows=[]
        for case in cases:
            if case['kind'] not in ('retrieval','insufficient'):continue
            result=engine.search(case['question'],mode)
            ids=[c['id'] for c in result['evidence']]
            row=dict(id=case['id'],question=case['question'],selected=ids,latency_ms=result['latency_ms'],status=result['status'])
            if case['relevance']:
                row['metrics']=metrics(ids,case['relevance'],engine.cfg.top_k)
                if row['metrics']['recall']<1:output['bad_cases'].append(dict(mode=mode,**row,expected=case['relevance']))
            else:row['correct_abstention']=not ids
            rows.append(row)
        measured=[r for r in rows if 'metrics' in r];latencies=sorted(r['latency_ms'] for r in measured)
        output['results'][mode]=dict(warmup_ms=warm_ms,queries=len(measured),
            **{key:statistics.mean(r['metrics'][key] for r in measured) for key in ('recall','mrr','ndcg')},
            latency_p50_ms=statistics.median(latencies),latency_p95_ms=latencies[math.ceil(len(latencies)*.95)-1],
            abstention_correct=sum(r.get('correct_abstention',False) for r in rows),abstention_count=sum('correct_abstention' in r for r in rows),rows=rows)
    path=ROOT/'artifacts/phase4/rag-evaluation.json';path.write_text(json.dumps(output,ensure_ascii=False,indent=2))
    print(json.dumps({m:{k:v for k,v in r.items() if k!='rows'} for m,r in output['results'].items()},indent=2))
if __name__=='__main__':main()
