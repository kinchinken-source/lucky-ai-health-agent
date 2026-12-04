"""Export public/synthetic experiment artifacts. Never export DBs or credentials."""
import argparse,csv,hashlib,json,os,shutil,sqlite3,subprocess
from pathlib import Path


def main():
    p=argparse.ArgumentParser();p.add_argument('--experiment',type=Path,required=True);p.add_argument('--live',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    if not a.experiment.resolve().is_relative_to('/tmp') or not a.live.resolve().is_relative_to('/tmp'):raise ValueError('Synthetic source roots required')
    a.output.mkdir(parents=True,exist_ok=False)
    secret=os.getenv('DEEPSEEK_API_KEY','').encode()
    def copy(source,target):
        if source.suffix in ('.sqlite','.db','.env'):raise ValueError('Database/secret export prohibited')
        value=source.read_bytes()
        if secret and secret in value:raise ValueError('Credential found; refusing export')
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(value)
    for folder in ('paired','before','after','dev-final'):
        for source in (a.experiment/folder).rglob('*'):
            if source.is_file():copy(source,a.output/('retrieval' if folder=='paired' else 'development/'+folder)/source.relative_to(a.experiment/folder))
    for source in a.experiment.glob('*.log'):copy(source,a.output/'logs'/source.name)
    for name in ('environment.json','pricing-verified.json','backend-delivery.xml','browser-results.json','browser-provenance.json','research-plan-mobile.png'):
        if (a.experiment/name).exists():copy(a.experiment/name,a.output/'verification'/name)
    for name in ('usage.json','recovery-results.json'):
        copy(a.live/name,a.output/'live'/name)
    for source in (a.live/'requests').glob('*.json'):copy(source,a.output/'live/requests'/source.name)
    for source in a.live.glob('results*.json'):copy(source,a.output/'live'/source.name)
    for folder in a.live.iterdir():
        if not folder.is_dir() or folder.name.startswith('recovery-'):continue
        for source in list(folder.glob('*trace.jsonl'))+list(folder.glob('result.json')):
            copy(source,a.output/'live/cases'/folder.name/source.name)
    usage=json.loads((a.live/'usage.json').read_text());requests=usage['requests'];rows=[]
    selected=['accepted-'+n for n in ('A-core','B-frequency','C-concurrent','D-nutrition','E-population','F-outage','H-memory')]+['repaired-G-insufficient']
    for case in selected:
        d=json.loads((a.live/case/'result.json').read_text());rs=[r for r in requests if r['case']==case];cycle=d['cycle'];draft=cycle['latest_draft']
        rows.append(dict(case=case,model_requests=len(rs),prompt_tokens=sum(r['usage']['prompt_tokens'] for r in rs),completion_tokens=sum(r['usage']['completion_tokens'] for r in rs),cache_hit_tokens=sum(r['usage'].get('prompt_cache_hit_tokens',0) for r in rs),reasoning_tokens='not_reported',api_latency_sum_ms=sum(r['latency_ms'] for r in rs),task_latency_seconds=d['latency_seconds'],cost_cny=sum(r['cost_cny_estimate'] for r in rs),status=cycle['status'],workflow_completed=d['agent_success'],constraints_respected=d['constraints_respected'],pending_used_as_action=d['pending_used_as_action'],chat_evidence_status=d['chat']['body'].get('evidence_status'),days=len(draft['days']),review_issues=len(draft['review']['review_issues']),hard_errors=len(draft['review']['hard_errors']),human_health_review='pending',model_calls_on_restart=d['restart_additional_model_calls'],published=cycle['published_version'] is not None))
    with (a.output/'live/case-metrics.csv').open('w') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    summary=dict(actual_requests=len(requests),sdk_retries=0,unknown_usage_requests=sum(not r.get('usage') for r in requests),prompt_tokens=sum(r['usage']['prompt_tokens'] for r in requests),completion_tokens=sum(r['usage']['completion_tokens'] for r in requests),cache_hit_tokens=sum(r['usage'].get('prompt_cache_hit_tokens',0) for r in requests),cost_cny=sum(r['cost_cny_estimate'] for r in requests),cost_peak_no_cache_upper=sum(r['cost_cny_upper'] for r in requests),frozen_batch_workflow_success='7/8',targeted_after_fix='1/1; G only, not a second independent eight-case run',combined_verified_workflows=len(rows),independent_human_scientific_review='pending',case_metrics=rows)
    (a.output/'live/summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
    paths=[Path(p) for p in subprocess.check_output(['git','ls-files'],text=True).splitlines() if p.startswith(('backend/','frontend/src/','config/','knowledge/','scripts/evidence/'))]
    paths+=list(Path('knowledge/v27/core').glob('*'))+list(Path('config').glob('rag*.yaml'))+[Path('frontend/playwright.research-planning.config.ts'),Path('frontend/e2e/research-planning.spec.ts'),Path('frontend/src/PlanResearch.test.tsx')]+list(Path('backend/rag').glob('*.py'))+list(Path('backend/planning').glob('*.py'))+list(Path('scripts/evidence').glob('*.py'))+[Path('tests/test_planning_research_step.py'),Path('frontend/src/PlanResearch.tsx')]
    manifest={str(path):hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(set(paths)) if path.is_file()}
    (a.output/'source-manifest.json').write_text(json.dumps(dict(head=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),branch=subprocess.check_output(['git','branch','--show-current'],text=True).strip(),worktree_uncommitted=True,files=manifest),indent=2))
    print('exported',len(list(a.output.rglob('*'))),'entries')
if __name__=='__main__':main()
