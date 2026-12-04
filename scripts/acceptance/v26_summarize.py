"""Recompute machine acceptance metrics; independent health review stays pending."""
from pathlib import Path
from collections import Counter
import argparse,csv,json,statistics

def percentile(values,p):
 if not values:return None
 s=sorted(values);pos=(len(s)-1)*p;i=int(pos)
 return round(s[i]+(s[min(i+1,len(s)-1)]-s[i])*(pos-i),3)

def summarize(root):
 root=Path(root);usage=json.loads((root/'usage.json').read_text());attempts=[];phase={}
 for f in sorted((root/'runs').glob('*-manifest.json')):
  manifest=json.loads(f.read_text());results=f.with_name(f.name.replace('-manifest.json','-results.json'))
  if not results.exists():continue
  for r in json.loads(results.read_text()):
   phase[r['run_id']]=dict(split=manifest['split'],purpose=manifest.get('purpose','primary'))
   attempts.append(r|phase[r['run_id']])
 first={};latest={};primary={}
 for a in attempts:
  first.setdefault(a['case_id'],a);latest[a['case_id']]=a
  if a['purpose']=='primary':primary.setdefault(a['case_id'],a)
 def passed(a):return a.get('machine_contract_passed') is True and not a.get('quality_issues')
 def score(rows):return dict(tasks=len(rows),passed=sum(passed(a) for a in rows),rate=sum(passed(a) for a in rows)/len(rows) if rows else None)
 rates={split:dict(first_primary=score([a for a in primary.values() if a['split']==split]),latest_after_repairs=score([a for a in latest.values() if a['split']==split])) for split in ('development','holdout')}
 drafts={};reviews={};tools=Counter();latencies=[];rows=[]
 for cid,a in sorted(latest.items()):
  rows.append(dict(case_id=cid,split=a['split'],first_pass=passed(first[cid]),latest_pass=passed(a),latest_purpose=a['purpose'],model_requests=a['actual_model_requests'],latency_seconds=round(a['latency_seconds'],3),final_states='|'.join(c['status'] for c in a['cycles'][-1:]),human_reference='pending'))
  for cy in a.get('cycles',[]):
   if cy.get('latest_draft'):drafts[(cy['id'],cy['version'])]=cy
  for rev in a.get('reviews',[]):reviews[rev['review_id']]=rev
 for a in attempts:
  for t in a.get('task_results',[]):
   if t['kind']=='chat':
    for tool in (t.get('result') or {}).get('tools_used',[]):tools[tool['status']]+=1
 checks=Counter();support=Counter();states=Counter();basis=Counter()
 for cy in drafts.values():
  draft=cy['latest_draft'];p=draft['input_snapshot']['profile'];cs=p['structured_constraints'];states[cy['status']]+=1
  expected={item['slot_id'] for day in draft['days'] for item in day['items'] if item['kind']!='rest'}
  actual={s['slot_id'] for s in draft['selections']}
  checks['expected_slots']+=len(expected);checks['covered_slots']+=len(expected&actual)
  checks['candidate_versions']+=1;checks['no_hard_errors']+=not draft['review']['hard_errors']
  for day in draft['days']:
   checks['days']+=1;checks['budget_compliant_days']+=sum(i['minutes'] for i in day['items'])<=p['available_minutes'][day['day']-1]
  for row in draft.get('recommendation_support',[]):
   support['recommendations']+=1;support['curated_task_scope_matched']+=row['within_curated_task_scope'];support['human_pending']+=row['human_review_status']=='pending'
   support['citations']+=len(row['sources']);support['controlled_source_support']+=sum(s['supports_controlled_task'] for s in row['sources'])
  for s in draft['selections']:
   from backend.planning.rich import CATALOG
   e=CATALOG[s['catalog_id']];checks['choices']+=1
   checks['confirmed_constraint_compliant_choices']+=s['catalog_id'] not in cs.get('excluded_activity_ids',[]) and not set(e['equipment'])-set(cs['equipment_ids'])
   basis['choices_with_record_references']+=bool(s.get('basis_record_ids'));basis['choices']+=1
 requests=usage['requests'];known=[r for r in requests if r.get('usage')];latencies=[r['latency_ms'] for r in known]
 tokens={k:sum(r['usage'].get(k,0) for r in known) for k in ('prompt_tokens','completion_tokens','prompt_cache_hit_tokens','prompt_cache_miss_tokens')}
 recovery=[dict(case_id=a['case_id'],seconds=a['worker_recovery_seconds'],no_duplicate_model_request=a.get('recovery_no_duplicate_model_request')) for a in latest.values() if 'worker_recovery_seconds' in a]
 summary=dict(version='v26-machine-eval-1',reference_answer_status='pending',independent_health_task_success_rate=None,
  rates=rates,case_attempts=len(attempts),unique_bank_tasks=len(latest),constraints=checks,citation_scope=support,basis_references=basis,
  candidate_states=states,reviews=dict(total=len(reviews),pending_human_review=sum(r.get('narrative_status')=='pending_human_review' for r in reviews.values())),
  tools=dict(executions=sum(tools.values()),states=dict(tools),oversized_batches_rejected=sum(a.get('error')=='Task failed: TOOL_LIMIT' for a in attempts)),
  cycles_per_task={cid:len({cy['id'] for cy in a['cycles'] if cy.get('latest_draft')}) for cid,a in latest.items()},
  requests=dict(total=len(requests),states=dict(Counter(r['status'] for r in requests)),http=dict(Counter(str(r.get('http_status')) for r in requests)),models=dict(Counter(r.get('response_model') for r in requests)),tokens=tokens,
    estimate_cny=sum(r.get('cost_cny_estimate',0) for r in requests),conservative_upper_cny=sum(r.get('cost_cny_upper',0) for r in requests),budget_cny=usage['budget_cny'],request_limit=usage['request_limit'],stop=usage['stop'],
    latency_ms={str(p):percentile(latencies,p/100) for p in (50,95,99)},p99_stable=False,price_source=usage['price_source'],price_checked=usage['price_checked']),
  recovery=recovery,failures=[{k:a.get(k) for k in ('case_id','run_id','split','purpose','error_type','error','quality_issues')} for a in attempts if not passed(a)])
 for file,key in [('restore-results.json','restore'),('followups/long-history.json','long_history')]:
  if (root/file).exists():summary[key]=json.loads((root/file).read_text())
 followups=sorted((root/'followups').glob('long-history*.json'),key=lambda p:p.stat().st_mtime)
 if followups:summary['long_history']=json.loads(followups[-1].read_text())
 restores=sorted(root.glob('restore-results*.json'),key=lambda p:p.stat().st_mtime)
 if restores:summary['restore']=json.loads(restores[-1].read_text())
 summary['browser']=[json.loads(p.read_text())|dict(folder=p.parent.name,
    metered_requests=sum(r['case']==p.parent.name for r in requests)) for p in root.glob('mobile-*/browser-product-result.json')]
 (root/'quality-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
 with (root/'case-metrics.csv').open('w') as f:
  writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
 return summary
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);a=p.parse_args();r=summarize(a.root);print(json.dumps({k:r[k] for k in ('rates','requests','constraints','citation_scope','reviews')},ensure_ascii=False,indent=2))
