"""Retrieval-only bilingual labels and population scope, never claim approval.

Embeddings keep the immutable corpus representation. Only reranking sees these
metadata labels; they name topics, not study conclusions or personal doses.
"""
import re
from backend.rag.support import topics_for

VERSION='scope-aware-shortlist-1'
LABELS={
 'training_frequency':'training frequency 训练频率 weekly training volume 周训练量',
 'hypertrophy':'muscle hypertrophy 肌肥大',
 'concurrent_training':'concurrent aerobic strength training 并行训练 力量与有氧',
 'protein':'dietary protein 蛋白质',
 'sleep':'sleep 睡眠 作息 睡前环境',
}

def rank_query(query):
    query=query.replace('六十五','65').replace('十八','18')
    # Normalize conversational framing without changing the requested topic.
    query=re.sub(r'^(?:帮我|请)(?:比较|查找|了解)?','',query)
    query=query.replace('65岁以上','65岁及以上老年人')
    return query


def rank_text(chunk, base):
    labels=' '.join(LABELS[t] for t in chunk.get('support_topics',[]) if t in LABELS)
    population=chunk.get('population') or {}
    scope=population.get('label','')
    if population.get('min_age') is not None:scope+=' min_age='+str(population['min_age'])
    return base+'\n检索主题（不是结论）：'+labels+'\n来源人群：'+scope


def shortlist(candidates, query="", limit=6):
    # A long guideline can otherwise crowd out independent documents. Retain
    # at most two chunks per parent before filling remaining capacity.
    if re.search(r'65岁|六十五|老年|older adults?',query,re.I):
        candidates=sorted(candidates,key=lambda c: (c.get('population') or {}).get('min_age')!=65)
    requested=set(topics_for(query))
    reserved=[];covered=set()
    for c in candidates:
        overlap=set(c.get('support_topics',[])) & requested
        if overlap-covered:
            reserved.append(c);covered.update(overlap)
    ordered=reserved+[c for c in candidates if c not in reserved]
    counts={};selected=[];deferred=[]
    for c in ordered:
        parent=c.get('document_id',c['id']);n=counts.get(parent,0)
        if n<2:selected.append(c);counts[parent]=n+1
        else:deferred.append(c)
    return (selected+deferred)[:limit]


def select(candidates, query, top_k):
    from backend.rag.routing import research_requested
    requested=set(topics_for(query))
    specialized={'training_frequency','hypertrophy','concurrent_training','protein','hydration'}
    ordered=list(candidates)
    if not research_requested(query) and not requested & specialized:
        # Routine guidance prefers curated notes over pending paper references.
        ordered.sort(key=lambda c:c.get('review_status')!='source_note')
    result=ordered[:top_k]
    covered={t for c in result for t in c.get('support_topics',[])}
    for topic in sorted(requested-covered):
        extra=next((c for c in ordered if topic in c.get('support_topics',[])),None)
        if not extra:continue
        # Replace a redundant source only: preserve every requested topic that
        # the result already covers, rather than matching just one clause.
        for i in range(len(result)-1,-1,-1):
            replacement=result[:i]+result[i+1:]+[extra]
            new_coverage={t for c in replacement for t in c.get('support_topics',[])}
            if covered & requested <= new_coverage:
                result=replacement;covered=new_coverage;break
    return result
