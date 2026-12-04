"""Four-way LOCAL retrieval comparison on exposed development labels, never a holdout claim."""
import json
import math
import os
import shutil
import statistics
import sys
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    target=Path(sys.argv[1]).resolve()
    if target==ROOT/'data' or ROOT/'data' in target.parents:
        raise ValueError('Isolated output required')
    target.mkdir(parents=True,exist_ok=False)
    shutil.copytree(ROOT/'data/knowledge/health-v1-20261015',target/'knowledge')
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(target/'knowledge'),
                      HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
    from backend.rag.engine import Engine
    engine=Engine()
    cases=json.loads((ROOT/'evaluation/phase4_cases.json').read_text())['cases']
    output={'dataset':'exposed Phase4 development cases','human_review':'pending',
            'claim_support_rate':None,'real_llm_calls':0,'results':{},'bad_cases':[]}
    for method in ('vector','bm25','hybrid','hybrid_reranker'):
        rows=[]
        for case in cases:
            if case['kind'] not in ('retrieval','insufficient'):continue
            t=time.perf_counter();result=engine.search(case['question'],rerank='none',method=method)
            ids=[c['id'] for c in result['evidence']];grades=case['relevance']
            row={'case_id':case['id'],'selected':ids,'latency_ms':round((time.perf_counter()-t)*1000,3)}
            if grades:
                row['recall']=sum(i in grades for i in ids)/len(grades)
                row['mrr']=next((1/(j+1) for j,i in enumerate(ids) if grades.get(i,0)>0),0)
                dcg=sum((2**grades.get(i,0)-1)/math.log2(j+2) for j,i in enumerate(ids))
                ideal=sum((2**g-1)/math.log2(j+2) for j,g in enumerate(sorted(grades.values(),reverse=True)[:3]))
                row['ndcg']=dcg/ideal if ideal else 0
                if row['recall']<1:output['bad_cases'].append({'method':method,**row})
            else:row['abstained']=not ids
            rows.append(row)
        scored=[r for r in rows if 'recall' in r]
        output['results'][method]={'rows':rows,**{k:statistics.mean(r[k] for r in scored) for k in ('recall','mrr','ndcg','latency_ms')}}
    (target/'results.json').write_text(json.dumps(output,ensure_ascii=False,indent=2))
    print(json.dumps({k:{m:v for m,v in r.items() if m!='rows'} for k,r in output['results'].items()},indent=2))


if __name__=='__main__':main()
