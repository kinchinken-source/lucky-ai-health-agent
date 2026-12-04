"""Same CPU/models/queries, isolated public indices, no DB or paid provider.

One phase per process avoids cross-version Python imports. Use a committed old
source checkout or the immutable V2.7 release as --source for the baseline.
"""
import argparse,hashlib,json,math,os,platform,statistics,sys,time
from pathlib import Path

def percentile(values,p):
    return sorted(values)[max(0,math.ceil(len(values)*p)-1)]

def main():
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--index',type=Path,required=True)
    p.add_argument('--cases',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--expanded',action='store_true');p.add_argument('--build',action='store_true');p.add_argument('--rounds',type=int,default=3)
    a=p.parse_args();target=a.index.resolve();source=a.source.resolve();output=a.output.resolve()
    if not target.is_relative_to(Path('/tmp')) or not output.is_relative_to(Path('/tmp')):raise ValueError('Benchmarks must use isolated /tmp output and index')
    if a.rounds<1 or a.rounds>5:raise ValueError('Use 1–5 repeated rounds')
    output.mkdir(parents=True,exist_ok=False)
    os.environ.pop('DEEPSEEK_API_KEY',None);os.environ.pop('OPENAI_API_KEY',None);os.environ.pop('LUCKY_PROTECTED_ROOT',None)
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(target),LUCKY_EVIDENCE_CORE_ENABLED='1' if a.expanded else '0',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false',ANONYMIZED_TELEMETRY='False')
    sys.path.insert(0,str(source))
    from backend.rag.engine import Engine
    from backend.rag.corpus import config,load_chunks
    started=time.perf_counter();engine=Engine(build=a.build);cold=time.perf_counter()-started
    cases=json.loads(a.cases.read_text());rows=[]
    # Warm up once, outside timed samples; the local model remains loaded.
    engine.search('一般成人活动与饮食',method='hybrid_reranker')
    with (output/'raw.jsonl').open('w') as sink:
        for method in ('bm25','vector','hybrid','hybrid_reranker'):
            for repeat in range(a.rounds):
                for case in cases:
                    t=time.perf_counter();r=engine.search(case['query'],method=method,rerank='none');elapsed=(time.perf_counter()-t)*1000
                    ids=[c['id'] for c in r['evidence']];gold=set(case['relevant_ids'])
                    row=dict(case_id=case['id'],split=case['split'],group=case['group'],method=method,repeat=repeat,query=case['query'],selected=ids,status=r['status'],latency_ms=elapsed,timings_ms=r.get('timings_ms',{}))
                    row.update(top_rerank_score=r.get('top_rerank_score'),rejection_reason=r.get('rejection_reason'))
                    if gold:
                        row['recall_at_3']=len(set(ids)&gold)/len(gold)
                        row['mrr']=next((1/(i+1) for i,sid in enumerate(ids) if sid in gold),0)
                        dcg=sum(1/math.log2(i+2) for i,sid in enumerate(ids) if sid in gold)
                        ideal=sum(1/math.log2(i+2) for i in range(min(3,len(gold))))
                        row['ndcg_at_3']=dcg/ideal
                    else:row['abstained']=not ids
                    rows.append(row);sink.write(json.dumps(row,ensure_ascii=False)+'\n');sink.flush()
            print(method,'done',flush=True)
    summary={}
    for group in sorted({c['group'] for c in cases}):
        for method in ('bm25','vector','hybrid','hybrid_reranker'):
            values=[r for r in rows if r['group']==group and r['method']==method]
            positive=[r for r in values if 'recall_at_3' in r];negative=[r for r in values if 'abstained' in r]
            summary[group+'/'+method]=dict(unique_cases=len({r['case_id'] for r in values}),samples=len(values),
                recall_at_3=statistics.mean(r['recall_at_3'] for r in positive) if positive else None,
                mrr=statistics.mean(r['mrr'] for r in positive) if positive else None,
                ndcg_at_3=statistics.mean(r['ndcg_at_3'] for r in positive) if positive else None,
                abstention_rate=statistics.mean(r['abstained'] for r in negative) if negative else None,
                p50_ms=percentile([r['latency_ms'] for r in values],.5),p95_ms=percentile([r['latency_ms'] for r in values],.95),
                p99_ms=percentile([r['latency_ms'] for r in values],.99),p99_stable=len(values)>=1000)
    chunks,digest=load_chunks();cfg=config()
    (output/'summary.json').write_text(json.dumps(dict(summary=summary,document_count=len({r['document_id'] for r in chunks}),chunk_count=len(chunks),corpus_sha256=digest,cases_sha256=hashlib.sha256(a.cases.read_bytes()).hexdigest(),config=cfg.model_dump(),cold_initialization_seconds=cold,rounds=a.rounds,python=platform.python_version(),cpu=platform.processor(),human_labels='pending; authored cases, not independent expert judgement',paid_requests=0),ensure_ascii=False,indent=2))
    failures=[r for r in rows if r.get('recall_at_3',1)<1 or r.get('abstained',True) is False]
    (output/'bad-cases.json').write_text(json.dumps(failures,ensure_ascii=False,indent=2))
    print('finished',len(rows),'samples',flush=True)
if __name__=='__main__':main()
