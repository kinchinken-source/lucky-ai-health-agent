"""Opt-in research node. References inform candidates, never grant action eligibility.

Only operation/receipt IDs enter Checkpoint. Network and inference run outside a
business transaction; receipt and snapshot commit together under lease/fence.
"""
import asyncio
import json
import os
from backend.errors import AppError
from backend.planning.repository import encode
from backend.planning.population import applicability
from backend.rag.routing import research_requested
from backend.rag.support import topics_for


def enabled():
    from backend.rag.corpus import core_enabled
    return core_enabled() and os.getenv('LUCKY_PLANNING_RESEARCH_ENABLED') == '1'


# Public topic vocabulary, not patient data or medical eligibility decisions.
QUERIES = {
    'training_frequency': 'resistance training frequency hypertrophy systematic review',
    'hypertrophy': 'resistance training hypertrophy systematic review',
    'concurrent_training': 'concurrent aerobic strength training systematic review',
    'protein': 'dietary protein resistance training systematic review',
    'hydration': 'adult physical activity hydration guideline',
    'strength': 'adult resistance training systematic review',
    'aerobic': 'adult aerobic physical activity systematic review',
    'diet_diversity': 'adult healthy dietary patterns systematic review',
}


def decision(context):
    title = context['goal'].get('research_question') or context['goal']['title']
    missing = context.get('coverage', {}).get('missing_topics', [])
    explicit = context['goal'].get('evidence_requirement')=='research' or research_requested(title)
    topics = topics_for(title)
    needed = explicit or bool(missing) or not context['evidence']
    key = next((t for t in ('training_frequency','concurrent_training','hypertrophy','protein','hydration') if t in topics), None)
    key = key or next((t for t in topics if t in QUERIES), None)
    key = key or ('aerobic' if context['rolling_cycle']['primary_domain']=='activity' else 'diet_diversity')
    return dict(needed=needed, reason='explicit_research_intent' if explicit else 'reviewed_evidence_insufficient' if missing or not context['evidence'] else 'core_guidance_sufficient',
                public_query=QUERIES[key]+(' older adults' if __import__('re').search(r'65岁|六十五|老年|older adults?',title,__import__('re').I) else ''), topics=topics, missing_topics=missing)


def local_search(query, timeout):
    # Own worker/loop lifetime: this synchronous graph node also runs in Worker
    # threads without an AnyIO portal. Reuse existing RAG protocol and bounds.
    from backend.rag.service import KnowledgeService
    async def run():
        knowledge = KnowledgeService(timeout=timeout)
        try:return await knowledge.search(query, 'hybrid_reranker')
        finally:await knowledge.close()
    return asyncio.run(run())


def qualify(source, profile):
    reasons=[]
    issue=applicability(source,profile)
    if issue:reasons.append(issue)
    if source.get('retracted'):reasons.append('source_retracted')
    if source.get('publication_stage')=='protocol':reasons.append('protocol_not_completed_results')
    if not source.get('text') or source.get('content_scope')=='metadata_only':reasons.append('no_supporting_text')
    if source.get('review_status')!='source_note' or not source.get('planning_eligible',False):reasons.append('research_reference_pending')
    blocked=any(r in reasons for r in ('population_mismatch','source_retracted','protocol_not_completed_results','no_supporting_text'))
    return dict(disposition='excluded_from_action' if blocked else 'research_reference' if reasons else 'reviewed_source_note',
                reasons=reasons, individual_suitability='pending', semantic_support='not_established')


def source_digest(service, source):
    volatile={'retrieved_at','retrieved_on','bm25_score','rrf_score','rerank_score','similarity'}
    return service.repo.digest({k:v for k,v in source.items() if k not in volatile})


def validate_receipt(service, db, receipt):
    # Changing/removing any persisted source invalidates a draft, including a
    # later review decision. Restarts never refresh a reference silently.
    for sid, digest in receipt.get('source_digests', {}).items():
        row=db.execute('SELECT body FROM evidence_references WHERE id=?',(sid,)).fetchone()
        if not row or source_digest(service,json.loads(row[0]))!=digest:
            raise AppError(409,'PLAN_STALE','研究来源或审核状态已改变，请重新生成并审核。')


def research_node(service, state):
    if not enabled():return {}
    pid,oid=state['plan_id'],state['operation_id']
    with service.store.connect() as db:
        op=dict(db.execute('SELECT * FROM planning_operations WHERE id=?',(oid,)).fetchone())
        service.owned(db,op)
        meta=json.loads(op['audit_metadata'])
        context=__import__('backend.planning.snapshot',fromlist=['check_manifest']).check_manifest(service,db,pid,meta['manifest'])
        if meta.get('research_done'):return {}
        context['coverage']=meta['manifest'].get('evidence_coverage',{})
        route=decision(context)
    receipt=dict(version='planning-research-1',routing=route,online_attempts=[],references=[],source_digests={},review_reasons=[],
                 action_evidence_ids=[e['id'] for e in context['evidence']],human_health_review='pending',
                 scope_limit='仅生成现有目录与已核对一般指南支持的习惯候选；研究参考不证明个人剂量、频率或效果。')
    if route['needed']:
        local=local_search(route['public_query'],service.planning.settings.rag_timeout)
        receipt['local']= {k:local.get(k) for k in ('status','kb_version','collection_digest','latency_ms','timings_ms','rejection_reason')}
        found={e['id']:e for e in local.get('evidence',[])}
        # At most two bounded public index calls. Fall back only on explicit
        # infrastructure failure or empty results, not until a desired answer.
        for source in ('europe_pmc','pubmed'):
            try:
                result=service.planning.evidence.research(route['public_query'],source,False,local)
                receipt['online_attempts'].append(dict(source=source,status='ok',external_results=result.get('external_results',0)))
                found.update({e['id']:e for e in result.get('evidence',[])})
                if result.get('external_results'):break
            except AppError as exc:
                receipt['online_attempts'].append(dict(source=source,status='unavailable',error_code=exc.code))
        for source in list(found.values())[:12]:
            assessment=qualify(source,context['profile'])
            receipt['references'].append({k:source[k] for k in ('id','title','url','doi','pmid','pmcid','population','study_types','evidence_type','content_scope','full_text_read','source_updated_on','review_status','planning_eligible','limitations') if k in source}
                |dict(summary=source.get('text','')[:1800],assessment=assessment))
        receipt['review_reasons']=['research_scope_pending']
        if route['missing_topics']:receipt['review_reasons'].append('specific_action_evidence_insufficient')
        if not any(a.get('external_results') for a in receipt['online_attempts']):receipt['review_reasons'].append('online_evidence_unavailable_or_empty')
    with service.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        current=dict(db.execute('SELECT * FROM planning_operations WHERE id=?',(oid,)).fetchone())
        service.owned(db,current)
        service.check_cycle_window(service.repo.cycle_row(db,pid))
        from backend.planning.snapshot import check_manifest
        check_manifest(service,db,pid,meta['manifest'])
        for ref in receipt['references']:
            row=db.execute('SELECT body FROM evidence_references WHERE id=?',(ref['id'],)).fetchone()
            if row:receipt['source_digests'][ref['id']]=source_digest(service,json.loads(row[0]))
        # Store only when research is needed: ordinary drafts remain compact.
        if route['needed']:meta['manifest']['research']=receipt
        meta['research_done']=True
        meta['research_routing']=route
        db.execute('UPDATE planning_operations SET audit_metadata=? WHERE id=?',(encode(meta),oid))
    from backend.observability.trace import CURRENT
    if CURRENT.get():
        with __import__('backend.observability.trace',fromlist=['span']).span('research_routing'):
            pass  # Full synthetic research receipt is retained in business snapshot.
    return {}
