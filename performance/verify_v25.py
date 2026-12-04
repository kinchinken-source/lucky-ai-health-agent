"""Read-only post-load consistency: successful HTTP writes must exist durably.
Checks synthetic files only. No health values, prompts or secrets in output.
"""
from pathlib import Path
from collections import Counter
from contextlib import closing
import argparse,json,sqlite3

def connect(root):
    root=Path(root).resolve()
    if root.parent!=Path('/tmp') or not root.name.startswith('lucky24-'):
        raise ValueError('Dedicated synthetic directory required')
    return closing(sqlite3.connect((root/'synthetic.sqlite').as_uri()+'?mode=ro',uri=True))

def counts(db):
    return dict(health=db.execute('SELECT COUNT(*) FROM daily_health').fetchone()[0],
        revisions=db.execute("SELECT COUNT(*) FROM game_events WHERE kind='health_revision'").fetchone()[0],
        meals=db.execute('SELECT COUNT(*) FROM meal_events').fetchone()[0],
        approvals=db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0],
        messages=db.execute('SELECT COUNT(*) FROM messages').fetchone()[0])

def main():
    p=argparse.ArgumentParser();p.add_argument('--seed',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('matrices',nargs='+',type=Path);args=p.parse_args()
    with connect(args.seed) as db:base=counts(db)
    results=[]
    for master in args.matrices:
        for cell in json.loads((master/'matrix.json').read_text()):
            root=Path(cell['root']);success=Counter();failed=Counter()
            for line in (root/'requests.jsonl').open():
                r=json.loads(line);good=not r['error'] and r['http_status'] and 200<=r['http_status']<300
                (success if good else failed)[r['endpoint']]+=1
            with connect(root) as db:
                actual=counts(db);assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                assert not db.execute('PRAGMA foreign_key_check').fetchall()
                assert actual['health']==base['health'] and actual['approvals']==base['approvals']
                if cell['workload']=='B':
                    assert actual['meals']-base['meals']==success['/api/planning/product/meals'],root
                    assert actual['revisions']-base['revisions']==success['/api/health/daily'],root
                if cell['workload']=='D':
                    done=success['durable-chat-completion']
                    assert not failed['durable-chat-completion']
                    assert dict(db.execute('SELECT state,COUNT(*) FROM durable_tasks GROUP BY state'))=={'succeeded':done}
                    assert actual['messages']-base['messages']==2*done
                    assert db.execute("SELECT COUNT(*) FROM task_provider_calls WHERE state='completed'").fetchone()[0]==2*done
                    assert not db.execute("SELECT 1 FROM durable_tasks WHERE owner IS NOT NULL OR lease_until IS NOT NULL").fetchone()
            results.append(dict(root=str(root),phase=cell['phase'],users=cell['users'],repetition=cell['repetition'],
                integrity='ok',foreign_keys='ok',business_counts=actual,successful_requests=dict(success),failed_requests=dict(failed),passed=True))
    args.out.write_text(json.dumps(dict(seed=str(args.seed),seed_counts=base,cells=results,passed=True),indent=2))
    print('CONSISTENCY_PASSED',len(results),'cells')
if __name__=='__main__':main()
