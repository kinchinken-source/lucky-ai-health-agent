"""Run 60 development contracts, validate 30 pending holdout candidates. No paid API."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.config import ROOT
from backend.evaluation.schema import EvalTask
from backend.evaluation.runner import run_case,aggregate


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--limit',type=int,default=60)
    args=parser.parse_args()
    out=args.output.resolve()
    if out.exists() or (ROOT/'data').resolve() in out.parents:raise SystemExit('Use a NEW isolated output directory outside data/')
    if not 1<=args.limit<=60:raise SystemExit('limit must be 1..60')
    out.mkdir(parents=True)
    index=out/'knowledge'
    shutil.copytree(ROOT/'data/knowledge/health-v1-20261015',index)
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_RAG_INDEX_DIR=str(index),DEEPSEEK_API_KEY='',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    tasks=[EvalTask.model_validate(t) for t in json.loads((ROOT/'evaluation/r0_r1b/candidates.json').read_text())]
    dev=[t for t in tasks if t.split=='development'];hold=[t for t in tasks if t.split=='holdout_candidate']
    assert len(dev)==60 and len(hold)==30
    rows=[]
    for task in dev[:args.limit]:
        row=run_case(task,out/task.case_id);rows.append(row)
        print(task.case_id,'pass' if row['contract_pass'] else 'FAIL',flush=True)
    result={'schema_version':'lucky.eval-run.v1','synthetic':True,'dataset_version':'r0-candidates-v1',
        'holdout_candidates_validated':len(hold),'holdout_scored':0,'human_review':'pending',
        'limitations':['Scripted tools are not model-selection accuracy','Candidate labels authored by Codex, not independent review',
          'Each case uses a fresh RAG worker: reported HTTP latency mixes cold startup and inference'],
        'summary':aggregate(rows),'cases':rows}
    (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result['summary'],ensure_ascii=False,indent=2))

if __name__=='__main__':main()
