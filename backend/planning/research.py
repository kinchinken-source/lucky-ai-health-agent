"""Bounded primary-index research and license-gated open text, not medical review."""
import json
import re
import hashlib
from datetime import date,datetime,timezone
import xml.etree.ElementTree as ET
import httpx
from backend.errors import AppError
from backend.planning.evidence import LiteratureClient
from backend.planning.repository import encode
from backend.rag.corpus import clean
from backend.rag.hybrid import bm25,rrf

def valid_date(value):
    if not isinstance(value,str):return None
    try:return date.fromisoformat(value[:10]).isoformat()
    except ValueError:return None


def provenance(record):
    types=record.get('study_types') or record.get('evidence_type',[])
    if isinstance(types,str):types=[types]
    title=record.get('title','')
    # Literal metadata clues are not verified inclusion criteria. Keep numeric
    # eligibility unknown until the source has been reviewed; surface the clue
    # so an older-only study or protocol cannot look like a generic adult trial.
    clues=re.findall(r'\b(?:adults?|women|men|people|patients|participants)\s+(?:(?:aged|of)\s+)?(?:over|older than|aged)\s+\d{2}(?:\s*[-–]\s*\d{2})?(?:\s+years(?:\s+of\s+age)?)?',title,re.I)
    population=record.get('population') or {'min_age':None,'max_age':None,
        'label':('标题人群线索：'+ '；'.join(clues)+'；实际纳入标准需核对全文。') if clues else '未从索引确认，需人工核对',
        'metadata_clues':clues,'verified':False}
    protocol=bool(re.search(r'\bprotocol\b',title,re.I))
    limits=record.get('limitations',['索引或摘要不是全文审阅','人群、干预、剂量和结论需核对','尚未完成科学适宜性审核'])
    if protocol:limits=limits+['研究方案不提供已经完成的干预效果结论。']
    if record.get('retracted'):limits=limits+['索引标为撤稿，不作为健康建议的有效支持。']
    return record|dict(organization=record.get('organization','PubMed / Europe PMC indexing'),
        published=str(record.get('year') or 'unknown'),kb_version=record.get('version','literature-v2'),
        evidence_type=types or ['unclassified'],population=population,publication_stage='protocol' if protocol else 'preprint' if any('preprint' in str(t).lower() for t in types) else 'indexed_publication',
        supported_claims=record.get('supported_claims',['仅可讨论实际提供的摘要或授权文本，不据ID判定个体适用']),
        limitations=limits,human_health_review='pending',
        content_sha256=hashlib.sha256(record.get('text','').encode()).hexdigest(),
        metadata_checks=dict(identifier_present=bool(record.get('id')),study_type_known=bool(types),
            population_verified=bool(population.get('verified')),retracted=bool(record.get('retracted')),
            update_date_known=valid_date(record.get('source_updated_on')) is not None,
            reading_scope=record.get('content_scope','metadata_only')),
        pubmed_url='https://pubmed.ncbi.nlm.nih.gov/'+str(record['pmid'])+'/' if record.get('pmid') else None)


class PubMedClient:
    endpoint='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'
    def __init__(self,transport=None):self.transport=transport

    def search(self,query,limit=6):
        if not 2<=len(query)<=300 or not 1<=limit<=8:raise ValueError('Bounded PubMed query required')
        with httpx.Client(timeout=12,transport=self.transport,follow_redirects=False) as c:
            r=c.get(self.endpoint+'esearch.fcgi',params=dict(db='pubmed',term=query,retmode='json',retmax=limit,tool='LuckyHealth'))
            r.raise_for_status();ids=r.json()['esearchresult']['idlist']
            if not ids:return []
            r=c.get(self.endpoint+'efetch.fcgi',params=dict(db='pubmed',id=','.join(ids[:limit]),retmode='xml',tool='LuckyHealth'))
            r.raise_for_status()
            if len(r.content)>700000 or b'<!ENTITY' in r.content:raise ValueError('Unbounded PubMed response')
            tree=ET.fromstring(r.content)
        records=[]
        for a in tree.findall('.//PubmedArticle')[:limit]:
            pmid=a.findtext('.//MedlineCitation/PMID')
            if not pmid or not pmid.isdigit():continue
            text=clean(' '.join(' '.join(x.itertext()) for x in a.findall('.//Abstract/AbstractText')))
            title=a.find('.//ArticleTitle')
            revised=a.find('.//MedlineCitation/DateRevised')
            updated='-'.join(revised.findtext(k,'').zfill(2) for k in ('Year','Month','Day')) if revised is not None else None
            updated=valid_date(updated)
            publication_types=[x.text for x in a.findall('.//PublicationType') if x.text]
            identifiers={n.get('IdType'):n.text for n in a.findall('.//PubmedData/ArticleIdList/ArticleId') if n.text}
            authors=[' '.join(filter(None,(n.findtext('ForeName'),n.findtext('LastName'))))
                     or n.findtext('CollectiveName','') for n in a.findall('.//AuthorList/Author')]
            records.append(provenance(dict(id='MED:'+pmid,pmid=pmid,title=clean(' '.join(title.itertext())) if title is not None else '标题未提供',
                text=text,year=a.findtext('.//PubDate/Year'),study_types=publication_types,
                doi=identifiers.get('doi'),pmcid=identifiers.get('pmc'),authors=[x for x in authors if x],
                source='PubMed E-utilities',url='https://pubmed.ncbi.nlm.nih.gov/'+pmid+'/',
                section='Abstract',content_scope='abstract' if text else 'metadata_only',full_text_read=False,
                review_status='pending',version='pubmed-v23',source_updated_on=updated,
                retrieved_at=datetime.now(timezone.utc).isoformat(),full_text_obtained=False,
                retracted='Retracted Publication' in publication_types or bool(a.findall('.//CommentsCorrections[@RefType="RetractionIn"]')))))
        return records


def open_text(record,transport=None):
    pmcid=record.get('pmcid')
    if not pmcid or not re.fullmatch(r'PMC\d+',pmcid) or not record.get('open_access'):
        return record|{'full_text_obtained':False,'license_status':'not_verified'}
    try:
        with httpx.Client(timeout=12,transport=transport,follow_redirects=False) as c:
            with c.stream('GET','https://www.ebi.ac.uk/europepmc/webservices/rest/'+pmcid+'/fullTextXML') as r:
                r.raise_for_status();parts=[];size=0
                for part in r.iter_bytes():
                    size+=len(part)
                    if size>700000:raise ValueError('Full text too large')
                    parts.append(part)
        raw=b''.join(parts)
        if b'<!ENTITY' in raw:raise ValueError('Unsupported XML entities')
        tree=ET.fromstring(raw)
        licenses=[' '.join(x.itertext())+' '+str(x.attrib) for x in tree.findall('.//license')]
        allowed=next((s for s in licenses if 'creativecommons.org/licenses/by/' in s or 'creativecommons.org/publicdomain/zero/' in s),None)
        if not allowed:return record|{'full_text_obtained':True,'full_text_read':False,'license_status':'reuse_permission_unknown'}
        body=tree.find('.//body')
        text=clean(' '.join(body.itertext())) if body is not None else ''
        return record|dict(full_text_obtained=True,full_text_read=bool(text) and len(text)<=6000,
            human_reading_status='pending',
            license_status='CC-BY_or_CC0_verified',license_note=allowed[:500],
            content_scope='licensed_full_text' if len(text)<=6000 else 'licensed_full_text_excerpt',
            text=text[:6000],text_truncated=len(text)>6000)
    except (httpx.HTTPError,ValueError,ET.ParseError):
        return record|dict(full_text_obtained=False,full_text_read=False,license_status='full_text_unavailable')


def research(service,query,source='europe_pmc',fulltext=False,hybrid=None,transport=None):
    from backend.rag.routing import public_query
    public_query(query)
    try:
        if source=='pubmed':records=PubMedClient(transport).search(query)
        else:records=[provenance(r) for r in LiteratureClient(transport).search(query,6)]
    except (httpx.HTTPError,ValueError,KeyError,ET.ParseError):
        raise AppError(503,'LITERATURE_UNAVAILABLE','公开文献索引暂不可用，请检查来源后显式重试。') from None
    if fulltext and records:records[0]=open_text(records[0],transport)
    with service.repo.store.connect() as db:
        for r in records:
            db.execute('''INSERT INTO evidence_references VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                body=excluded.body,version=excluded.version,retrieved_at=excluded.retrieved_at
                WHERE json_extract(evidence_references.body,'$.review_status')='pending' ''',
                (r['id'],r['version'],encode(r),service.repo.stamp()))
    from backend.planning.population import source_scope
    from backend.rag.corpus import core_enabled,load_chunks
    # In expanded mode all local lexical/vector/fusion stages share the exact
    # same versioned corpus. Business evidence is a separate approval snapshot.
    local=[source_scope(s) for s in (load_chunks()[0] if core_enabled() else service.list(reviewed_only=True))]
    vector=(hybrid or {}).get('evidence',[])
    # The local BGE worker returns canonical versioned guideline chunks; add scope metadata.
    vector=[source_scope(v|dict(review_status=v.get('review_status','source_note'),
        content_scope=v.get('content_scope','curated_guideline_note'),
        full_text_read=False,version=v.get('kb_version','unknown'))) for v in vector]
    lexical=bm25(query,[{**r,'text':r.get('text','')+' '+r['title']} for r in local],4)
    combined=rrf(records,lexical,vector)[:6]
    evidence=[]
    for r in combined:
        r=provenance(r)
        from backend.planning.population import applicability
        r['population_assessment']=applicability(r,service.repo.profile() or {}) or 'within_broad_population_scope'
        r['planning_eligible']=r.get('planning_eligible',False) if r.get('review_status')=='source_note' else False
        evidence.append(r|{'text':r.get('text','')[:6000]})
    return dict(evidence=evidence,source_data_origin='real_public_primary_indexes_and_versioned_guideline_notes',external_source=source,external_results=len(records),
        retrieval_methods=['index_rank','bm25','rrf']+(['bge_hybrid'] if vector else []),
        local_rag_status=(hybrid or {}).get('status','not_requested'),retrieval_route='online_research',
        index_ingestion='not_performed',planning_promotion='not_performed',
        scientific_review='pending',notice='摘要、来源笔记与授权文本分开标记；结论的人群与干预适用性需要人工审阅。')
