"""Build a NEW synthetic-only playground DB under artifacts; never accepts a product DB path."""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend.config import ROOT,Settings
from backend.database.store import Store
from backend.models.schemas import PetCreate,DailyInput
from backend.models.travel import StartTrip
from backend.services.game import GameService
from backend.services.travel import TravelService
from backend.memory.service import MemoryService


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--split',choices=['development','validation'],default='development')
    args=parser.parse_args()
    output=ROOT/'artifacts/phase5a'/('synthetic-'+args.split)
    output.mkdir(parents=True,exist_ok=True);path=output/'lucky-synthetic.db'
    if path.exists():raise SystemExit('Existing synthetic DB preserved; choose a fresh split/run directory in code explicitly.')
    data=json.loads((ROOT/f'datasets/synthetic/{args.split}.json').read_text());assert data['synthetic']
    settings=Settings(db_path=path,synthetic=True);store=Store(path,settings.timezone)
    store.now=lambda:datetime.fromisoformat(data['health'][0]['date']+'T12:00:00+00:00')
    store.initialize();store.create_pet(PetCreate(name='Synthetic Lucky',species='cat'));memory=MemoryService(store,True)
    for index,day in enumerate(data['health']):
        store.now=lambda d=day['date']:datetime.fromisoformat(d+'T12:00:00+00:00')
        fields={k:day[k] for k in ('date','steps','active_kcal','sleep_hours')}
        if any(fields[k] is not None for k in ('steps','active_kcal','sleep_hours')):
            store.save_health(DailyInput(**fields))
        for revision in data['revisions']:
            if revision['applied_on']==day['date']:
                old=store.day(revision['date']);old[revision['field']]=revision['after']
                store.save_health(DailyInput(**{k:old[k] for k in ('date','steps','active_kcal','sleep_hours')}))
        if index==75:
            TravelService(GameService(store)).start('real',StartTrip(route_id='zhengzhou_luoyang',request_id=uuid4()))
        for turn in data['turns'][index*5:index*5+5]:
            store.save_turn(turn['conversation_id'],turn['question'],turn['assistant'],synthetic=True)
            if turn['action']=='review_and_approve':
                pending=next(r for r in memory.list() if r['slot']==turn['expected_memory']['slot'] and r['status']=='pending')
                memory.change(pending['id'],approve=True,version=pending['version'])
            if turn['action']=='delete':
                active=next(r for r in memory.list() if r['slot']==turn['slot'] and r['status']=='active')
                memory.change(active['id'],delete=True,version=active['version'])
    with store.connect() as db:
        db.execute('CREATE TABLE synthetic_manifest(version TEXT,split TEXT,seed INTEGER,synthetic INTEGER CHECK(synthetic=1))')
        db.execute('INSERT INTO synthetic_manifest VALUES(?,?,?,1)',(data['version'],args.split,data['seed']))
        counts={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ('daily_health','messages','memories','travel_events')}
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    (output/'manifest.json').write_text(json.dumps(dict(synthetic=True,version=data['version'],split=args.split,seed=data['seed'],synthetic_date=data['health'][-1]['date'],counts=counts,db=str(path)),indent=2))
    print(json.dumps(dict(synthetic=True,counts=counts,db=str(path))))
if __name__=='__main__':main()
