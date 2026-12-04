"""One ledger, signed movement; game_state.balance is its transactional cache."""
import json
from backend.errors import AppError


def transfer(db, game, scope, key, kind, reference, delta, evidence):
    if db.execute('SELECT 1 FROM coin_ledger WHERE scope=? AND event_key=?',(scope,key)).fetchone() or delta==0:
        return False
    changed=db.execute('UPDATE game_state SET balance=balance+? WHERE scope=? AND balance+?>=0',(delta,scope,delta)).rowcount
    if not changed:
        raise AppError(409,'INSUFFICIENT_COINS','金币不足，先完成日常任务或成就吧。')
    balance=db.execute('SELECT balance FROM game_state WHERE scope=?',(scope,)).fetchone()[0]
    db.execute('''INSERT INTO coin_ledger(scope,event_key,event_type,reference_id,period,amount,direction,
        balance_after,created_at,evidence_json) VALUES(?,?,?,?,?,?,?,?,?,?)''',
        (scope,key,kind,reference,str(game.today()),abs(delta),1 if delta>0 else -1,balance,game.stamp(),json.dumps(evidence,ensure_ascii=False)))
    return True
