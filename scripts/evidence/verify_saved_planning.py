"""Restart actual saved DeepSeek cases with all additional model calls forbidden."""
import argparse,json,os,sqlite3
from pathlib import Path
from backend.api.app import create_app
from backend.config import Settings
from backend.planning.rolling import RollingPlanningService
from fastapi.testclient import TestClient

class NoChat:
    async def complete(self,*a,**k):raise AssertionError('Recovery must not call a model')
    async def close(self):pass
class NoPlanner:
    synthetic=False
    def generate(self,*a,**k):raise AssertionError('Recovery must not generate again')

def main():
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--index',type=Path,required=True);a=p.parse_args()
    if not a.root.resolve().is_relative_to('/tmp') or not a.index.resolve().is_relative_to('/tmp'):raise ValueError('Synthetic cases only')
    os.environ.update(LUCKY_SYNTHETIC='1',LUCKY_EVIDENCE_CORE_ENABLED='1',LUCKY_PLANNING_RESEARCH_ENABLED='1',LUCKY_RAG_INDEX_DIR=str(a.index.resolve()))
    rows=[]
    selected=['accepted-'+n for n in ('A-core','B-frequency','C-concurrent','D-nutrition','E-population','F-outage','H-memory')]+['repaired-G-insufficient']
    for case in selected:
        data=json.loads((a.root/case/'result.json').read_text());cycle=data['cycle'];out=a.root/('recovery-'+case);out.mkdir(exist_ok=False)
        for suffix in ('.sqlite','.checkpoints.sqlite'):
            with sqlite3.connect('file:'+str(a.root/case/('synthetic'+suffix))+'?mode=ro',uri=True) as source,sqlite3.connect(out/('synthetic'+suffix)) as target:source.backup(target)
        settings=Settings(db_path=out/'synthetic.sqlite',synthetic=True,synthetic_date='2026-11-17',planning_enabled=True,planning_rolling_enabled=True,agent_product_enabled=True,planning_demo=False,context_budget=48000,context_tool_budget=16000)
        app=create_app(settings,NoChat(),NoPlanner())
        with TestClient(app) as c:
            current=c.get('/api/planning/rolling/cycles/'+cycle['id']).json()
            assert not current['stale'] and current['version']==cycle['version'] and current['published_version'] is None
            with app.state.planning.graph(RollingPlanningService(app.state.planning)) as graph:
                cfg={'configurable':{'thread_id':'rolling:'+cycle['id']+':'+cycle['operation']['id']}}
                state=graph.get_state(cfg);assert state.values['candidate_version']==cycle['version']
                if state.next:
                    value=graph.invoke(None,cfg);assert value.get('__interrupt__')
                again=graph.get_state(cfg)
                rows.append(dict(case=case,status=current['status'],next=list(again.next),candidate_version=again.values['candidate_version'],model_calls=0,approval_submissions=0,published=False))
    (a.root/'recovery-results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2));print('restored',len(rows),'model_calls',0)
if __name__=='__main__':main()
