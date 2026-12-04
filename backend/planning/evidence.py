"""Official Europe PMC API, bounded retrieval, explicit content and review provenance."""
import json
from datetime import datetime,timezone
from pathlib import Path
import httpx
from backend.config import ROOT
from backend.errors import AppError
from backend.rag.corpus import clean, load_chunks
from backend.rag.hybrid import bm25
from backend.planning.repository import encode


class LiteratureClient:
    endpoint = 'https://www.ebi.ac.uk/europepmc/webservices/rest/search'

    def __init__(self, transport=None):
        self.transport = transport

    def search(self, query, limit=8):
        # Fixed host and bounded page size; no user-supplied URLs or full-text fetching.
        if not 2 <= len(query) <= 300 or not 1 <= limit <= 10:
            raise AppError(422, 'LITERATURE_QUERY', '检索词需为 2–300 字，最多 10 条。')
        try:
            with httpx.Client(timeout=12, transport=self.transport, follow_redirects=False) as client:
                response = client.get(self.endpoint, params={'query': query, 'format': 'json', 'resultType': 'core', 'pageSize': limit})
                response.raise_for_status()
                records = response.json()['resultList']['result']
        except (httpx.HTTPError, ValueError, KeyError):
            raise AppError(503, 'LITERATURE_UNAVAILABLE', 'Europe PMC 暂不可用；未生成或替换文献。') from None
        return [self.normalize(r) for r in records]

    @staticmethod
    def normalize(r):
        source, rid = r.get('source', 'MED'), r['id']
        abstract = clean(r.get('abstractText', ''))
        return dict(id=f'{source}:{rid}', pmid=r.get('pmid') or (rid if source=='MED' else None),
                    pmcid=r.get('pmcid'),open_access=r.get('isOpenAccess')=='Y',
                    doi=r.get('doi'), title=clean(r.get('title', '')), authors=r.get('authorString', ''),
                    year=r.get('pubYear'), source='Europe PMC', study_types=r.get('pubTypeList', {}).get('pubType', []),
                    url=f'https://europepmc.org/article/{source}/{rid}', text=abstract,
                    content_scope='abstract' if abstract else 'metadata_only', full_text_read=False,
                    review_status='pending', version='literature-v2', section='Abstract',
                    publication_date=r.get('firstPublicationDate'),source_updated_on=r.get('dateOfRevision'),
                    retrieved_at=datetime.now(timezone.utc).isoformat(),license_metadata=r.get('license'),
                    retracted=r.get('isRetracted')=='Y' or 'Retracted Publication' in r.get('pubTypeList',{}).get('pubType',[]),
                    full_text_obtained=False,human_health_review='pending')


class EvidenceService:
    def __init__(self, repository):
        self.repo = repository
        from backend.rag.public_cache import PublicMetadataCache
        self.metadata_cache=PublicMetadataCache()

    def initialize(self):
        # Existing versioned guideline notes; do not silently treat API abstracts as reviewed evidence.
        chunks, _ = load_chunks()
        with self.repo.store.connect() as db:
            for c in chunks:
                # Only committed, source-checked notes qualify. Online imports
                # remain pending and are never promoted by initialization.
                body = {**c, 'content_scope': c.get('content_scope','curated_guideline_note'),
                        'review_status': c.get('review_status','source_note'),
                        'full_text_read': False, 'version': c['kb_version']}
                db.execute('INSERT OR IGNORE INTO evidence_references VALUES(?,?,?,?)',
                           (c['id'], c['kb_version'], encode(body), self.repo.stamp()))
            for c in json.loads((ROOT/'knowledge/v23/guidelines.json').read_text()):
                body = c | dict(content_scope='curated_guideline_note', review_status='source_note',
                    full_text_read=False, version='guidelines-v23-20261110', kb_version='guidelines-v23-20261110',
                    published='unknown', reviewed_on='2026-11-10', evidence_type='guideline_note',
                    review_scope='source and scope checked; individual health suitability pending')
                db.execute('INSERT OR IGNORE INTO evidence_references VALUES(?,?,?,?)',
                    (body['id'], body['version'], encode(body), self.repo.stamp()))
            catalog = ROOT/'knowledge/v2/literature.json'
            if catalog.exists():
                for c in json.loads(catalog.read_text()):
                    db.execute('INSERT OR IGNORE INTO evidence_references VALUES(?,?,?,?)',
                               (c['id'], c['version'], encode(c), self.repo.stamp()))

    def list(self, reviewed_only=False):
        with self.repo.store.connect() as db:
            items = [json.loads(r[0]) for r in db.execute('SELECT body FROM evidence_references ORDER BY id')]
        from backend.planning.population import source_scope
        from backend.planning.quality import source_audit,scope_snapshot
        registry=scope_snapshot()[0]
        return [source_scope(i)|{'scope_assessment':source_audit(source_scope(i),registry)} for i in items if not reviewed_only or i['review_status']=='source_note']

    def search(self, query, study_type=None, year=None):
        items = self.list()
        if study_type:
            items = [i for i in items if study_type in i.get('study_types', [])]
        if year:
            items = [i for i in items if str(i.get('year'))==str(year)]
        return bm25(query, [{**i, 'text': i.get('text', '')+' '+i['title']} for i in items], 10)

    def import_search(self, query):
        items = LiteratureClient().search(query)
        with self.repo.store.connect() as db:
            for c in items:
                db.execute("INSERT INTO evidence_references VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET body=excluded.body,retrieved_at=excluded.retrieved_at WHERE json_extract(evidence_references.body,'$.review_status')='pending'",
                           (c['id'], c['version'], encode(c), self.repo.stamp()))
        return items

    def research(self,query,source='europe_pmc',fulltext=False,hybrid=None,transport=None):
        from backend.planning.research import research
        from backend.rag.public_cache import cacheable_query
        enabled=getattr(self.repo.store,'public_cache_enabled',False)
        if enabled and cacheable_query(query) and hybrid is None and transport is None:
            import hashlib
            # Source-note versions/statuses and content are public and invalidate local merges.
            with self.repo.store.connect() as db:
                refs=[tuple(r) for r in db.execute("SELECT id,version,body FROM evidence_references WHERE json_extract(body,'$.review_status')='source_note' ORDER BY id")]
            from backend.planning.quality import scope_snapshot
            key=hashlib.sha256(encode({'source':source,'query':query,'fulltext':fulltext,'references':refs,'scope_version':scope_snapshot()[1]}).encode()).hexdigest()
            return self.metadata_cache.get(key,lambda:research(self,query,source,fulltext,hybrid,transport))
        return research(self,query,source,fulltext,hybrid,transport)
