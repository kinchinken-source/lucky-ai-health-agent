"""Conservative, structured evidence checks. No keyword-based medical verdicts.

Topic terms are a retrieval coverage heuristic only. Passing them never proves
semantic entailment, personal suitability, or independent human review.
"""
import re
from typing import Literal
from pydantic import Field
from backend.models.schemas import Schema
from backend.planning.population import applicability

TOPICS={
 'training_frequency':('训练频率','每周练几次','每周训练几次','training frequency','times per week'),
 'hypertrophy':('肌肥大','增肌','hypertrophy','muscle mass'),
 'concurrent_training':('并行训练','干扰效应','力量与耐力','力量和有氧','concurrent','interference'),
 'protein':('蛋白质','蛋白补充','protein'),
 'warmup':('热身','warm-up','warm up'),
 'cooldown':('放松伸展','运动后拉伸','运动后伸展','cool down','cooldown'),
 'strength':('力量','抗阻','strength','resistance'),
 'aerobic':('有氧','骑行','步行','aerobic','walking','cycling'),
 'fiber':('膳食纤维','纤维','fibre','fiber'),
 'whole_grains':('全谷','糙米','whole grain','wholegrain'),
 'sugars':('游离糖','果汁','free sugar','fruit juice'),
 'sodium':('钠','食盐','salt','sodium'),
 'diet_diversity':('均衡饮食','饮食多样','饮食均衡','balanced diet','food variety'),
 'sleep':('睡眠','sleep'),
 'hydration':('补水','饮水','hydration'),
}

def topics_for(query):
    query=query.lower()
    return sorted(k for k,terms in TOPICS.items() if any(t in query for t in terms))


def coverage_check(query,sources):
    requested=topics_for(query)
    covered={t for s in sources for t in s.get('support_topics',[])}
    # Broad words (e.g. "activity and sleep") are context, not a requirement that
    # every retrieved chunk prove all domains. Specialized requests need coverage.
    specific={'training_frequency','hypertrophy','concurrent_training','protein','hydration'}
    missing=sorted((set(requested)&specific)-covered)
    return dict(covered=bool(sources) and not missing,requested_topics=requested,missing_topics=missing,
        assessment='retrieval_topic_coverage_only',semantic_entailment='pending')


class EvidenceClaim(Schema):
    text:str=Field(min_length=1,max_length=1000)
    source_ids:list[str]=Field(min_length=1,max_length=6)
    topic:Literal['activity','nutrition','sleep']
    support_topics:list[str]=Field(default_factory=list,max_length=8)
    support_quote:str=Field(default='',max_length=1500)
    claim_type:Literal['source_excerpt','general_interpretation','individual_recommendation']='general_interpretation'


def evaluate_claim(claim,sources,profile=None):
    """Check declared scope and actual quotations; never infer free-prose entailment."""
    known={s['id']:s for s in sources};hard=[];review=[]
    if len(set(claim.source_ids))!=len(claim.source_ids):hard.append('duplicate_source_id')
    for sid in claim.source_ids:
        source=known.get(sid)
        if source is None:hard.append('unknown_source_id');continue
        if source.get('retracted'):hard.append('source_retracted')
        if source.get('topic') and source['topic']!=claim.topic:hard.append('claim_topic_mismatch')
        if profile is not None:
            issue=applicability(source,profile)
            if issue=='population_mismatch':hard.append(issue)
            elif issue:review.append(issue)
        if set(claim.support_topics)-set(source.get('support_topics',[])):review.append('claim_scope_not_supported')
        if source.get('review_status') not in ('source_note',):review.append('source_not_curated')
        if source.get('content_scope')=='metadata_only' or not source.get('text'):review.append('no_supporting_text')
        if source.get('publication_stage')=='protocol':review.append('protocol_not_completed_results')
        if source.get('scope_conflicts'):review.append('evidence_conflict_pending')
        if not claim.support_quote or claim.support_quote not in source.get('text',''):review.append('support_quote_missing')
    extractive=claim.claim_type=='source_excerpt' and claim.text==claim.support_quote
    if not extractive:review.append('claim_entailment_unverified')
    if claim.claim_type=='individual_recommendation':review.append('individual_suitability_pending')
    return dict(status='rejected' if hard else 'needs_review' if review else 'source_excerpt_only',
        hard_errors=sorted(set(hard)),review_issues=sorted(set(review)),source_ids=claim.source_ids,
        human_health_review='pending',semantic_support='extractive_only' if extractive and not hard and not review else 'not_established')


def review_citations(query,sources,profile=None):
    issues=[]
    for source in sources:
        if source.get('retracted'):issues.append('source_retracted')
        if profile is not None:
            issue=applicability(source,profile)
            if issue:issues.append(issue)
        if not source.get('text'):issues.append('no_supporting_text')
    coverage=coverage_check(query,sources)
    if not coverage['covered']:issues.append('claim_scope_not_supported')
    # A source ID/lexical match is never an independent semantic review.
    issues.append('claim_entailment_unverified')
    return dict(issues=sorted(set(issues)),coverage=coverage,human_health_review='pending')
