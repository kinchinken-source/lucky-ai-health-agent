"""Versioned, reviewed source notes, never arbitrary URLs supplied by the model."""
import hashlib
import os
import html
import json
import re
from pathlib import Path
from urllib.parse import urlparse
import yaml
from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from backend.config import ROOT

class ModelSpec(BaseModel):
    model_config=ConfigDict(extra='forbid')
    model:str
    revision:str=Field(pattern=r'^[a-f0-9]{40}$')
    query_prefix:str=''
    mode:Literal['none','cross_encoder']='none'
class RagConfig(BaseModel):
    model_config=ConfigDict(extra='forbid')
    kb_version:str
    corpus:str
    index_dir:str
    collection:str
    embedding:ModelSpec
    reranker:ModelSpec
    candidate_k:int=Field(ge=1,le=20)
    top_k:int=Field(ge=1,le=5)
    min_similarity:float=Field(ge=0,le=1)
    min_top_rerank_score:float|None=Field(default=None,ge=0,le=1)
    chunk_chars:int=Field(ge=100,le=600)
    cpu_threads:int=Field(ge=1,le=4)

def core_enabled():
    """Opt-in upgrade; immutable V1 fixtures and existing releases keep their corpus."""
    return os.getenv('LUCKY_EVIDENCE_CORE_ENABLED','0')=='1'

def config():
    filename='rag-core.yaml' if core_enabled() else 'rag.yaml'
    data=yaml.safe_load((ROOT/'config'/filename).read_text())
    override=os.getenv('LUCKY_RAG_INDEX_DIR')
    if override:
        target=Path(override).resolve()
        protected=False
        if os.getenv('LUCKY_PROTECTED_ROOT'):
            from backend.release.config import ReleaseConfig
            cfg=ReleaseConfig.read(os.environ['LUCKY_PROTECTED_ROOT'])
            protected=target==cfg.rag and target.is_relative_to(cfg.root/'public')
        if (os.getenv('LUCKY_SYNTHETIC')!='1' and not protected) or (ROOT/'data').resolve() in target.parents:
            raise ValueError('Index override is restricted to isolated synthetic runs')
        data['index_dir']=str(target)
    return RagConfig(**data)

def clean(text):
    # Source notes are text. Strip incidental markup; it never becomes executable HTML.
    text=re.sub(r'<(script|style)\b[^>]*>.*?</\1>', '',text,flags=re.S|re.I)
    return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]+>','',text))).strip()

def load_chunks(cfg=None):
    cfg=cfg or config();raw=(ROOT/cfg.corpus).read_bytes()
    docs=json.loads(raw);chunks=[];ids=set()
    for d in docs:
        if urlparse(d['url']).scheme!='https' or urlparse(d['url']).hostname not in {
            'www.who.int','www.cdc.gov','dg.cnsoc.org','www.cnsoc.org','www.nhs.uk','pubmed.ncbi.nlm.nih.gov'}:
            raise ValueError('Corpus source must use an allowed primary host')
        for sec in d['sections']:
            text=clean(sec['text'])
            for offset in range(0,len(text),cfg.chunk_chars):
                cid=(sec.get('chunk_id') or f"{d['id']}-{sec['id']}-1") if offset==0 and len(text)<=cfg.chunk_chars else f"{d['id']}-{sec['id']}-{offset//cfg.chunk_chars+1}"
                assert cid not in ids;ids.add(cid)
                chunk=dict(id=cid,text=text[offset:offset+cfg.chunk_chars],document_id=d['id'],
                    title=d['title'],organization=d['organization'],url=d['url'],published=d['published'],
                    section=sec['locator'],topic=d['topic'],kb_version=cfg.kb_version,reviewed_on=d['reviewed_on'])
                # These are source annotations, never a fabricated clinical approval.
                for key in ('population','study_types','authors','content_scope','source_updated_on','doi','pmid','pmcid',
                            'full_text_obtained','full_text_read','license','source_check','human_health_review',
                            'planning_eligible','support_topics','limitations','review_status'):
                    if key in sec or key in d:chunk[key]=sec.get(key,d.get(key))
                chunks.append(chunk)
    return chunks,hashlib.sha256(raw).hexdigest()
