"""Bounded research excerpts. Full records remain in the evidence repository."""
FIELDS=('id','title','organization','section','published','kb_version','url','topic','population','study_types','evidence_type','year','doi','pmid','pmcid','source_updated_on','review_status','planning_eligible','content_scope','full_text_obtained','full_text_read','retracted','publication_stage','support_topics','assessment')


def reference(source, text_key='text', text_limit=700):
    data={k:source[k] for k in FIELDS if k in source}
    text=source.get(text_key,'')
    data[text_key]=text[:text_limit]
    data['limitations']=[str(v)[:180] for v in source.get('limitations',[])[:3]]
    if len(text)>text_limit:
        data['source_content_scope']=source.get('content_scope','unknown')
        data['content_scope']='research_excerpt'
        data['text_truncated']=True
        data['full_text_read']=False
    return data


def tool_result(result):
    if not result.get('retrieval_route')=='online_research':return result
    data={k:v for k,v in result.items() if k!='evidence'}
    data['evidence']=[reference(s) for s in result.get('evidence',[])[:4]]
    data['context_scope']='bounded_excerpts; full records stored separately; no eligibility promotion'
    return data


def planner_receipt(receipt):
    return {k:receipt[k] for k in ('version','routing','online_attempts','review_reasons','scope_limit','action_evidence_ids','human_health_review') if k in receipt} | {
        'references':[reference(s,'summary',600) for s in receipt.get('references',[])[:5]],
        'omitted_reference_count':max(0,len(receipt.get('references',[]))-5),
        'context_scope':'bounded excerpts; full research receipt retained in input_snapshot',
    }
