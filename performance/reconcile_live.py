"""Offline, exact-hash reconciliation of captured SSE usage from the durable journal.
Refuses missing, ambiguous or changed requests. Never sends an HTTP request.
"""
from pathlib import Path
from datetime import datetime
import sys,json,sqlite3,hashlib
from performance.live_support import Ledger
from backend.observability.pricing import estimate_cost

def main(root):
 ledger=Ledger(root,'');backup=Path('usage-before-reconciliation.json')
 if (ledger.root/backup).exists():raise RuntimeError('Reconciliation is one-shot')
 with ledger.locked() as d:
  ledger.save(backup,d);matched=[]
  for row in d['requests']:
   if row['status']!='error':continue
   body=json.loads((ledger.root/f'requests/{row["sequence"]:03}-request.json').read_text());request={'messages':body['messages'],'allow_tools':body['tool_choice']=='auto'}
   requests=[request,request|{'model':body['model'],'provider':'backend.agent.runtime.DeepSeekProvider'}]
   digests=[hashlib.sha256(json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':'),default=str).encode()).hexdigest() for v in requests]
   with sqlite3.connect(ledger.root/row['case']/'synthetic.sqlite') as db:records=db.execute("SELECT task_id,step,response,request_hash FROM task_provider_calls WHERE request_hash IN (?,?) AND state='completed'",tuple(digests)).fetchall()
   if len(records)!=1:raise RuntimeError('Usage cannot be reconciled unambiguously')
   tid,step,response,digest=records[0];message,usage=json.loads(response)
   if usage.get('response_model')!='deepseek-flash' or any(type(usage.get(k)) is not int for k in ('prompt_tokens','completion_tokens')):raise RuntimeError('Usage not verified')
   row.update(original_status=row['status'],status='received_reconciled_from_durable_journal',usage=usage,response_model=usage['response_model'],cost_cny_estimate=estimate_cost(usage,datetime.fromisoformat(row['started_at'])),cost_cny_upper=(usage['prompt_tokens']*2+usage['completion_tokens']*8)/1e6,reconciled_from=dict(task_id=tid,step=step,request_hash=digest))
   ledger.save(Path(f'requests/{row["sequence"]:03}-recovered-response.json'),dict(message=message,usage=usage,provenance='Exact request hash and persisted real SDK response; original SSE capture was compressed'))
   matched.append(row['sequence'])
  if any(r['status'] in ('error','reserved') for r in d['requests']):raise RuntimeError('Unresolved request remains')
  d['stop_history']=[dict(reason=d['stop'],reconciled_sequences=matched,original_preserved=str(backup),root_cause='zstd raw transport bytes parsed as decoded SSE; SDK journal retained actual usage')];d['stop']=None
 print('RECONCILED',len(matched),'actual request usage records; no network calls')
if __name__=='__main__':main(sys.argv[1])
