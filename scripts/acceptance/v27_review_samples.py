"""Extract representative, explicitly synthetic review samples from V2.6 evidence."""
import json,hashlib,argparse
from pathlib import Path

def extract(root):
    candidates={}
    for file in sorted(Path(root).glob('[DH]*/result.json')):
        outcome=json.loads(file.read_text())
        if not outcome.get('machine_contract_passed'):continue
        for cy in outcome['cycles']:
            draft=cy.get('latest_draft')
            if not draft:continue
            profile=draft['input_snapshot']['profile'];cs=profile['structured_constraints']
            items={i['slot_id']:i for day in draft['days'] for i in day['items']}
            for support in draft['recommendation_support']:
                item=items[support['slot_id']]
                context=dict(age_years=profile['age_years'],experience=profile['experience'],allergy_status=cs['allergy_status'],allergen_ids=cs['allergen_ids'],dietary_ids=cs['dietary_ids'],equipment_ids=cs['equipment_ids'],symptom_flags=profile['symptom_flags'],excluded_activity_ids=cs.get('excluded_activity_ids',[]),preferred_activity_ids=cs.get('preferred_activity_ids',[]),available_minutes=profile['available_minutes'][next(day['day'] for day in draft['days'] if any(i['slot_id']==item['slot_id'] for i in day['items']))-1],focus=draft['input_snapshot']['goal']['focus'])
                source_notes={e['id']:e for e in draft['input_snapshot']['evidence']}
                refs=[ref|dict(excerpt=source_notes.get(ref['id'],{}).get('text','未提供来源笔记原文')) for ref in support['sources']]
                issues=[{k:v for k,v in issue.items() if k in ('rule','layer','expected','actual')} for issue in draft['review']['review_issues'] if issue.get('slot_id') in (None,support['slot_id'])]
                key=(outcome['case_id'],support['catalog_id'])
                candidates.setdefault(key,dict(domain=draft['primary_domain'],case_id=outcome['case_id'],catalog_id=support['catalog_id'],suggestion=support['suggestion'],slot_id=support['slot_id'],minutes=item['minutes'],context=context,sources=refs,review_issues=issues,within_curated_task_scope=support['within_curated_task_scope'],provenance=dict(synthetic=True,plan_id=cy['id'],version=cy['version']),human_review='pending',professional_review='pending'))
    # Cover distinct catalog forms first, then spread contexts/cases per domain.
    selected=[]
    for domain in ('activity','nutrition'):
        pool=[c for c in candidates.values() if c['domain']==domain];seen=set();ordered=[]
        for c in pool:
            if c['catalog_id'] not in seen:ordered.append(c);seen.add(c['catalog_id'])
        priority=('D06','D13','H08','H09','D14') if domain=='activity' else ('D07','D08','D09','D10','H04','D15')
        for cid in priority:
            if not any(c['case_id']==cid for c in ordered):
                option=next((c for c in pool if c['case_id']==cid and c not in ordered),None)
                if option:ordered.append(option)
        ordered.extend(c for c in pool if c not in ordered)
        selected.extend(ordered[:18])
    assert len(selected)>=30 and {c['domain'] for c in selected}=={'activity','nutrition'}
    for c in selected:c['id']=c['domain'][0]+'-'+hashlib.sha256(json.dumps(c,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:12]
    return dict(version='v27-review-1',selection='18 activity + 18 nutrition; distinct controlled catalog forms first, then synthetic contexts; no new model request',review_status='pending',samples=selected)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--evidence',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();result=extract(a.evidence);a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2));print('EXTRACTED',len(result['samples']))
