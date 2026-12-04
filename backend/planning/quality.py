"""Auditable recommendation-to-source scope checks, never medical approval."""
import hashlib,json
from backend.config import ROOT
from backend.planning.population import applicability

def scope_snapshot():
    raw=(ROOT/'knowledge/v26/evidence_scopes.json').read_bytes()
    return json.loads(raw),hashlib.sha256(raw).hexdigest()

def note_digest(source):
    return hashlib.sha256(json.dumps({k:source.get(k) for k in ('id','url','text','topic')},
        sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def source_audit(source,registry=None):
    registry=registry or scope_snapshot()[0]
    entry=registry['sources'].get(source['id']);issues=[]
    if not entry:issues.append('scope_mapping_missing')
    else:
        if entry['note_digest']!=note_digest(source):issues.append('source_content_changed')
        actual=source.get('population',{})
        if any(actual.get(k)!=entry['population'][k] for k in ('min_age','max_age')):issues.append('population_scope_changed')
        if source.get('review_status')!='source_note':issues.append('source_not_curated')
        from backend.planning.research import valid_date
        if not valid_date(entry.get('source_updated_on')) or not valid_date(entry.get('checked_on')):issues.append('source_date_unknown')
    if source.get('retracted'):issues.append('source_retracted')
    if source.get('scope_conflicts'):issues.append('evidence_conflict_pending')
    return dict(mapping_version=registry['version'],checks_passed=not issues,issues=issues,
        source_updated_on=entry['source_updated_on'] if entry else source.get('source_updated_on'),
        checked_on=entry['checked_on'] if entry else None,
        scope_level=entry['scope_level'] if entry else 'unverified',
        supporting_scope=entry['supports'] if entry else '未建立具体建议支持关系',
        unsupported_dimensions=entry['unsupported_dimensions'] if entry else ['all_unverified'],
        human_health_review='pending')

def basis_ids(ctx):
    p=ctx.get('personalization') or {};ids=set()
    for r in p.get('training_records',[]):ids.add('training:'+str(r['event_id']))
    for r in p.get('meal_records',{}).get('records',[]):ids.add('meal:'+r['record_id'])
    for m in p.get('confirmed_memories',[]):ids.add('memory:'+m['id'])
    for d in p.get('health_30d',{}).get('days',[]):
        if d.get('source'):ids.add('health:'+d['date'])
    for r in ctx.get('execution_records',[]):ids.add('execution:'+r['slot_id'])
    previous=ctx.get('previous_review') or {}
    if previous.get('review_id'):ids.add('review:'+previous['review_id'])
    return ids

def recommendation_records(output,ctx,days):
    from backend.planning.rich import CATALOG
    from backend.planning.structured import layout
    active={s['slot_id'] for s in layout(ctx) if s['minutes']}
    registry=ctx.get('evidence_scope_registry') or scope_snapshot()[0]
    sources={s['id']:s for s in ctx['evidence']}
    rendered={i['slot_id']:i for d in days for i in d['items']}
    result=[]
    for choice in output.selections:
        if choice.slot_id not in active:continue
        entry=CATALOG.get(choice.catalog_id);item=rendered.get(choice.slot_id)
        if not entry or not item:continue
        refs=[]
        for eid in choice.evidence_ids:
            source=sources.get(eid)
            if source is None:continue
            audit=source_audit(source,registry);mapping=registry['sources'].get(eid,{})
            matches=choice.catalog_id in mapping.get('catalog_ids',[]) and applicability(source,ctx['profile']) is None and audit['checks_passed']
            refs.append(dict(id=eid,title=source.get('title'),url=source.get('url'),population=source.get('population'),evidence_type=source.get('evidence_type'),
                source_note_version=source.get('version',source.get('kb_version')),
                content_scope=source.get('content_scope'),source_updated_on=audit['source_updated_on'],
                checked_on=audit['checked_on'],supporting_scope=audit['supporting_scope'],
                supports_controlled_task=matches,scope_issues=audit['issues'],
                unsupported_dimensions=audit['unsupported_dimensions']))
        result.append(dict(slot_id=choice.slot_id,catalog_id=choice.catalog_id,suggestion=item['instruction'],
            source_ids=list(choice.evidence_ids),sources=refs,
            within_curated_task_scope=bool(refs) and all(r['supports_controlled_task'] for r in refs),
            beyond_evidence=True if refs and not all(r['supports_controlled_task'] for r in refs) else None,
            assessment_scope='controlled_task_form_only',
            individual_dose_support='not_established',individual_suitability='pending',human_review_status='pending',
            basis_record_ids=choice.basis_record_ids,model_rationale=choice.rationale or None,
            model_rationale_status='pending' if choice.rationale else 'not_provided'))
    return result
