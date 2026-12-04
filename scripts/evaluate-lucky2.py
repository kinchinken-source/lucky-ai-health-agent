"""Offline integration comparison; fresh output DB, reused synthetic v1 records, no real LLM."""
import argparse
import asyncio
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from backend.config import Settings
from backend.database.store import Store
from backend.models.schemas import DailyInput
from backend.evaluation.planning_comparison import compare, ContractModel, SharedBudget, ExperimentAgent, LocalEvidence
from backend.evaluation.frameworks import langchain_agent


def main():
    parser=argparse.ArgumentParser();parser.add_argument('output');args=parser.parse_args()
    out=Path(args.output).resolve()
    if out==ROOT/'data' or ROOT/'data' in out.parents:raise ValueError('Isolated output required')
    out.mkdir(parents=True,exist_ok=False)
    data=json.loads((ROOT/'datasets/synthetic/development.json').read_text());assert data['synthetic']
    store=Store(out/'synthetic.db','Asia/Shanghai');store.initialize()
    last=data['health'][-1]['date'];store.now=lambda:datetime.fromisoformat(last+'T12:00:00+08:00')
    for row in data['health']:
        if any(row.get(k) is not None for k in ('steps','active_kcal','sleep_hours')):
            store.save_health(DailyInput(**{k:row[k] for k in ('date','steps','active_kcal','sleep_hours')}))
    for turn in data['turns']:
        store.save_turn(turn['conversation_id'],turn['question'],turn['assistant'],synthetic=True)
    rows=[asyncio.run(compare(store,arm,fail)) for fail in (False,True) for arm in ('A','B','C') for _ in range(3)]
    framework=[]
    for name in ('custom','langchain'):
        for _ in range(3):
            start=time.perf_counter()
            if name=='langchain':
                agent,model=langchain_agent(store)
                result=agent.invoke({'messages':[{'role':'user','content':'synthetic today steps'}]})
                ok=str(store.day(store.today())['steps']) in result['messages'][-1].content;calls=model.calls
            else:
                model=ContractModel(SharedBudget(4),['get_today_health'])
                agent=ExperimentAgent(store,Settings(db_path=store.path,synthetic=True,memory_enabled=False),model,LocalEvidence(),allowed=['get_today_health'])
                result=asyncio.run(agent.run('synthetic：查询今天步数',[]))
                ok=str(store.day(store.today())['steps']) in result.reply;calls=model.calls
            framework.append({'framework':name,'correct_synthetic_observation':ok,'model_requests':calls,'latency_ms':round((time.perf_counter()-start)*1000,3),'actual_tokens':None,'paid_requests':0})
    report={'version':'lucky2-contract-v1','dataset':data['version'],'synthetic':True,'health_days':len(data['health']),'dialogue_turns':len(data['turns']),
        'human_label_review':'pending','independent_quality_evidence':False,'real_llm_calls':0,
        'interpretation':'Scripted provider and shared 4-request cap. Latency includes CPU orchestration only, not model network. Preview review is a deterministic contract, not semantic medical validity.',
        'abc':rows,'framework':framework}
    (out/'comparison.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'abc_contracts':len(rows),'all_no_duplicate_tools':all(r['duplicate_tool_executions']==0 for r in rows),'framework_contracts':len(framework),'all_observations_correct':all(r['correct_synthetic_observation'] for r in framework)},indent=2))

if __name__=='__main__':main()
