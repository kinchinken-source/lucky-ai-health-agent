"""Offline replay, no provider calls. Keep retrieval/contract scores separate from answer quality."""
import json
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.config import Settings, ROOT
from backend.database.store import Store
from backend.memory.service import MemoryService, extract_candidates
from backend.context.builder import ContextBuilder, estimate
from backend.agent.runtime import SYSTEM, TOOLS


def evaluate(split):
    data=json.loads((ROOT/f'datasets/synthetic/{split}.json').read_text())
    assert data['synthetic'] is True
    with tempfile.TemporaryDirectory(prefix='lucky-synthetic-eval-') as tmp:
        settings=Settings(db_path=Path(tmp)/'synthetic.db',synthetic=True)
        store=Store(settings.db_path,settings.timezone);store.initialize();mem=MemoryService(store,True)
        expected={};past={};checks=[];checkpoints=[];latencies=[];bad=[]
        for turn in data['turns']:
            store.now=lambda d=turn['date']:datetime.fromisoformat(d+'T12:00:00+00:00')
            store.save_turn(turn['conversation_id'],turn['question'],turn['assistant'],synthetic=True)
            if turn['action']=='review_and_approve':
                label=turn['expected_memory']
                if label['slot'] in expected:past[label['slot']]=expected[label['slot']]
                expected[label['slot']]=label['content']
                pending=[r for r in mem.list() if r['status']=='pending' and r['slot']==label['slot']]
                if pending:mem.change(pending[0]['id'],approve=True,version=pending[0]['version'])
                else:bad.append({'turn':turn['turn'],'failure':'expected candidate missing'})
            if turn['action']=='delete':
                target=next(r for r in mem.list() if r['slot']==turn['slot'] and r['status']=='active')
                mem.change(target['id'],delete=True,version=target['version']);expected.pop(turn['slot'],None);past.pop(turn['slot'],None)
            if turn['turn'] in (50,100,181,261,500):
                probes={'diet':'饮食偏好','activity':'运动偏好','style':'回复风格','routine':'作息','pet_event':'宠物故事','travel_event':'旅行故事'}
                for enabled in (False,True):
                    settings.memory_enabled=enabled
                    for slot,question in probes.items():
                        start=time.perf_counter()
                        messages,stats=ContextBuilder(store,settings).build(SYSTEM,question,[],TOOLS)
                        latencies.append((time.perf_counter()-start)*1000)
                        selected=[]
                        for message in messages:
                            if message.get('content','').startswith('[MEMORY_DATA'):
                                selected=json.loads(message['content'].split('\n',1)[1])
                        values=[r['content'] for r in selected if r['slot']==slot]
                        wanted=expected.get(slot)
                        checks.append(dict(turn=turn['turn'],memory=enabled,slot=slot,expected=wanted,selected=values,
                            correct=values==([wanted] if wanted else []),input_estimate=stats['initial_input_estimate']))
                for slot in ('diet','activity'):
                    old=mem.select('以前的'+('饮食偏好' if slot=='diet' else '运动偏好'))
                    actual=[r['content'] for r in old]
                    assert actual==([past[slot]] if slot in past else [])
                irrelevant=mem.select('讲解快速排序算法')
                assert not irrelevant
                checkpoints.append(dict(turn=turn['turn'],active=len(expected),irrelevant_selected=len(irrelevant)))
        # Health fixtures are validated separately, never silently imported into real game scope.
        assert all(d['synthetic'] for d in data['health'])
        rows=[]
        for enabled in (False,True):
            subset=[r for r in checks if r['memory']==enabled]
            positive=[r for r in subset if r['expected'] is not None]
            negative=[r for r in subset if r['expected'] is None]
            rows.append(dict(memory=enabled,probes=len(subset),correct=sum(r['correct'] for r in subset),
                positive_recall=sum(r['correct'] for r in positive)/len(positive),
                absence_accuracy=sum(r['correct'] for r in negative)/len(negative),
                mean_input_estimate=statistics.mean(r['input_estimate'] for r in subset)))
        # Dedicated 500-turn single-session compression stress test, distinct from 25-session replay.
        cid=str(uuid4())
        for i in range(500):store.save_turn(cid,'睡眠和旅行问题'+str(i)+'测试文本'*20,'合成回答'*30,synthetic=True)
        _,compression=ContextBuilder(store,settings).build(SYSTEM,'现在聊聊旅行',[],TOOLS,cid)
        with store.connect() as db:
            summary=json.loads(db.execute('SELECT summary_json FROM context_summaries WHERE conversation_id=?',(cid,)).fetchone()[0])
        assert summary['topics']['travel_event']==summary['messages']//2
        return dict(split=split,synthetic=True,seed=data['seed'],checkpoints=checkpoints,comparison=rows,probes=checks,
            context_latency_p50_ms=statistics.median(latencies),compression=compression,
            summary_quality='Topic counts checked against known input; no factual-detail retention claimed',bad_cases=bad)


def main():
    out=ROOT/'artifacts/phase5a';out.mkdir(parents=True,exist_ok=True)
    held=json.loads((ROOT/'evaluation/phase5a/heldout_cases.json').read_text())
    extraction=[]
    for case in held['cases']:
        got=extract_candidates(case['text']);expected=[] if case['expected_slot'] is None else [dict(slot=case['expected_slot'],content=case['expected_content'])]
        extraction.append(dict(**case,got=got,correct=got==expected))
    positives=[r for r in extraction if r['expected_slot'] is not None]
    retrieved=[r for r in extraction if r['got']]
    extraction_metrics=dict(exact_accuracy=sum(r['correct'] for r in extraction)/len(extraction),
        precision=sum(r['correct'] for r in retrieved)/len(retrieved),
        recall=sum(r['correct'] for r in positives)/len(positives),
        false_positive_count=sum(bool(r['got']) for r in extraction if r['expected_slot'] is None))
    report=dict(extraction_metrics=extraction_metrics,version='memory-eval-v1',synthetic=True,llm_calls=0,human_review='pending',
        interpretation='Deterministic extraction/retrieval/context contract scores, NOT independent generated-answer success',
        splits=[evaluate(s) for s in ('development','validation')],heldout_extraction=extraction)
    (out/'memory-evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({'splits':[{k:v for k,v in s.items() if k in ('split','comparison','compression','context_latency_p50_ms')} for s in report['splits']],
                      'heldout_extraction_correct':sum(r['correct'] for r in extraction),'heldout_total':len(extraction)},ensure_ascii=False,indent=2))
if __name__=='__main__':main()
