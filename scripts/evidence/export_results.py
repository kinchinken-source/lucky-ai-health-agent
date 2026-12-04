"""Export public/synthetic evidence only. Never opens a user database or secrets."""
import argparse,csv,hashlib,json,platform,shutil,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--output',type=Path);a=p.parse_args();run=a.root.resolve()
    if not str(run).startswith('/tmp/lucky-evidence-v27-'):raise ValueError('Explicit synthetic run required')
    target=a.output.resolve() if a.output else ROOT/'evaluation/evidence_v27/results'
    prior=target/'run-manifest.json'
    if prior.exists() and json.loads(prior.read_text()).get('run_root')!=str(run):
        raise ValueError('Preserve the old run; choose a new --output directory')
    target.mkdir(parents=True,exist_ok=True)
    for phase in ('baseline-eval','expanded-eval','expanded-eval-2','expanded-eval-3','expanded-eval-4'):
        folder=target/phase;folder.mkdir(exist_ok=True)
        for name in ('summary.json','raw.jsonl','bad-cases.json'):shutil.copy2(run/phase/name,folder/name)
    for name in ('baseline-inspection.json','running-public-bibliography-metadata.json','backend-tests-final.xml',
                 'backend-tests-final.log','frontend-tests.json','typescript.log','frontend-build.log','browser-results.json',
                 'browser.log','first-browser-results.json','first-browser.log','frontend-tests-shell-failure.log','reranker-diagnostics.json',
                 'running-index-content-check.json','targeted-final.xml','targeted-final.log','safety-check.json'):
        if (run/name).exists():shutil.copy2(run/name,target/name)
    shutil.copy2(run/'live/results-excerpts.json',target/'live-public-retrieval-first.json')
    shutil.copy2(run/'live-final/results.json',target/'live-public-retrieval.json')
    shutil.copy2(run/'evidence-mobile.png',target/'evidence-mobile.png')
    first=run/'browser-first-artifacts'
    for path in first.rglob('error-context.md'):shutil.copy2(path,target/'browser-first-error-context.md')
    for path in first.rglob('test-failed-1.png'):shutil.copy2(path,target/'browser-first-failure.png')
    # Failed DOI lookup is retained, but no unlicensed full abstract is exported.
    lookups=json.loads((run/'public-paper-lookups.json').read_text())
    (target/'source-lookup-failures.json').write_text(json.dumps([r for r in lookups if r.get('error_class')],indent=2))
    docs=json.loads((ROOT/'knowledge/v27/core/documents.json').read_text())
    from backend.rag.corpus import RagConfig,load_chunks
    import yaml
    cfg=RagConfig(**yaml.safe_load((ROOT/'config/rag-core.yaml').read_text()));chunks,digest=load_chunks(cfg)
    inventory=[]
    for d in docs:
        ids=[c['id'] for c in chunks if c['document_id']==d['id']]
        inventory.append({k:d.get(k) for k in ('id','title','organization','url','published','source_updated_on','content_scope','review_status','source_check','human_health_review','planning_eligible','population','doi','pmid','license','limitations')}|dict(chunk_count=len(ids),chunk_ids=ids))
    (ROOT/'knowledge/v27/core/manifest.json').write_text(json.dumps(dict(kb_version=cfg.kb_version,documents=len(docs),chunks=len(chunks),corpus_sha256=digest,full_article_texts=0,sources=inventory),ensure_ascii=False,indent=2)+'\n')
    with (target/'comparison.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=['phase','group_method','cases','samples','recall_at_3','mrr','ndcg_at_3','abstention_rate','p50_ms','p95_ms','p99_ms','p99_stable']);writer.writeheader()
        for phase in ('baseline-eval','expanded-eval','expanded-eval-2','expanded-eval-3','expanded-eval-4'):
            data=json.loads((run/phase/'summary.json').read_text())
            for name,v in data['summary'].items():writer.writerow(dict(phase=phase,group_method=name,cases=v['unique_cases'],**{k:v[k] for k in writer.fieldnames if k in v}))
    paths=[p for folder in ('backend','scripts/evidence') for p in (ROOT/folder).rglob('*.py')]
    paths += [ROOT/f for f in ['config/rag-core.yaml','knowledge/v27/core/documents.json','evaluation/evidence_v27/cases.json','frontend/src/ChatEvidence.tsx','frontend/src/api.ts','frontend/src/RollingPlanCenter.tsx']]
    manifest=dict(date='2026-11-17',git_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),source_uncommitted=True,
        source_sha256={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        hardware=dict(host=platform.node(),machine=platform.machine(),cpu_model=next((l.split(':',1)[1].strip() for l in Path('/proc/cpuinfo').read_text().splitlines() if l.startswith('model name')),'')),
        scope='Public corpus and synthetic test evidence only; no private DB, credentials, full prompts or paid calls',run_root=str(run))
    (target/'run-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
    print('exported public/synthetic evidence to',target)
if __name__=='__main__':main()
