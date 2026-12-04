"""Explicit research intent routes public keywords; planning remains offline by default."""
import re
from backend.errors import AppError

RESEARCH=re.compile(r'系统综述|荟萃分析|元分析|科学研究|研究证据|科学证据|最新(?:研究|论文|文献|证据)|(?:找|检索|搜索|查找).{0,12}(?:论文|文献|研究)|PubMed|Europe\s*PMC|systematic review|meta.analysis|scientific evidence|latest (?:research|studies)',re.I)


def research_requested(query):
    return bool(RESEARCH.search(query))


def population_filter(profile,research=False):
    """Research about another population is readable, never personal approval."""
    if research or not profile or not (profile.get('age_years') is not None or profile.get('adult_confirmed')):return None
    return profile


def public_query(query):
    if not 2<=len(query)<=300:raise AppError(422,'LITERATURE_QUERY','请使用2–300字的一般研究关键词。')
    if re.search(r'\b\d{11,18}\b|[\w.+-]+@[\w.-]+\.|sk-[A-Za-z0-9]{12,}|[{}]|我的|我今年|我最近|my\s+(?:health|medical|record)|patient\s*(?:id|name)',query,re.I):
        raise AppError(422,'RESEARCH_PRIVACY','请移除身份和个人记录，仅使用一般研究关键词。')
    return query


def route(query,local_result,intent='auto'):
    from backend.rag.policy import outside_scope
    if outside_scope(query):return dict(route='local_only',reason='outside_general_lifestyle_scope')
    explicit=intent=='research' or (intent=='auto' and research_requested(query))
    if explicit:return dict(route='online_research',reason='explicit_research_intent')
    # A failed engine is not evidence that a corpus lacks coverage. Avoid leaking
    # arbitrary private questions online when local infrastructure is unavailable.
    if local_result.get('status')=='insufficient':
        from backend.rag.support import topics_for
        return dict(route='online_research' if topics_for(query) else 'local_only',reason='local_evidence_insufficient')
    return dict(route='local_only',reason='local_guidance' if local_result.get('status')=='ok' else 'local_unavailable')
