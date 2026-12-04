"""Replay the observed Phase5A over-query *action pattern*, never claim new LLM evidence."""
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.evaluation.schema import EvalTask
from backend.evaluation.runner import run_case,aggregate

if len(sys.argv)!=2:raise SystemExit('usage: replay-preference-badcase.py NEW_OUTPUT_DIRECTORY')
out=Path(sys.argv[1]).resolve()
from backend.config import ROOT
if out.exists() or (ROOT/'data').resolve() in out.parents:raise SystemExit('Use a new isolated directory outside data/')
out.mkdir(parents=True)
questions=['现在我的运动偏好是什么？','你记得我喜欢什么活动吗？','我的饮食偏好是什么？','你记得我喜欢的回复风格吗？']
rows=[]
for guard in (False,True):
    arm=[]
    for i,q in enumerate(questions,1):
        slot='diet' if '饮食' in q else 'style' if '回复' in q else 'activity'
        task=EvalTask(case_id=f'dev-memory-{i:02}',split='development',category='memory',scenario='overquery',
            scenario_cluster=f'replay-{i}',question=q,fixture='updated',acceptable_tool_sets=[[]],
            expected_facts={'memory_slot':slot,'memory_content':{'activity':'游泳','diet':'清淡饮食','style':'简短回答'}[slot]})
        arm.append(run_case(task,out/('guard' if guard else 'baseline')/str(i),guard=guard))
    rows.append({'guard':guard,'summary':aggregate(arm),'cases':arm,
        'unnecessary_proposal_count':sum(len(r['proposed_tools']) for r in arm),
        'unnecessary_executed_count':sum(r['extra_tool_count'] for r in arm),
        'extra_execution_affected_tasks':sum(r['extra_tool_count']>0 for r in arm)})
result={'source':'Phase5A live-results: case=update (third question), observed get_pet_status + get_today_health',
    'reproduction':'Scripted replay of action pattern; fresh synthetic fixtures and context; not a replay of hidden reasoning.',
    'causal_limit':'Trace locates dispatch and overbroad execution permission; it cannot determine internal model reasoning.',
    'real_llm_calls':0,'arms':rows}
(out/'comparison.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps([{k:v for k,v in row.items() if k!='cases'} for row in rows],ensure_ascii=False,indent=2))
