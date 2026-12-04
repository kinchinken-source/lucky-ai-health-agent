import httpx
import pytest
from backend.database.store import Store
from backend.planning.repository import Repository
from backend.planning.models import Profile, ManualLog
from backend.planning.evidence import LiteratureClient, EvidenceService
from backend.rag.hybrid import bm25, rrf
from backend.errors import AppError


@pytest.fixture
def repo(tmp_path):
    store=Store(tmp_path/'synthetic.db','Asia/Shanghai');store.initialize()
    r=Repository(store);r.initialize();return r


def test_additive_migration_and_unknown_profile(repo):
    repo.initialize()
    assert repo.profile() is None
    p=repo.save_profile(Profile(available_minutes=[20]*7))
    assert p['baseline'] is None and p['allergies'] is None
    with pytest.raises(AppError):repo.save_profile(Profile(available_minutes=[20]*7))
    with repo.store.connect() as db:
        assert db.execute('SELECT MAX(version) FROM schema_migrations').fetchone()[0]==9


def test_manual_log_version_history(repo):
    data=ManualLog(date='2026-11-04',kind='training',content='synthetic walking')
    repo.log(data)
    with pytest.raises(AppError):repo.log(data)
    repo.log(data.model_copy(update={'version':1,'content':'synthetic correction'}))
    assert len(repo.logs())==2


def test_bm25_rrf_filters_and_deduplication():
    chunks=[{'id':'a','text':'活动 散步 休息'},{'id':'b','text':'全谷物 蔬菜'}]
    assert bm25('活动',chunks)[0]['id']=='a'
    assert bm25('absent',chunks)==[]
    assert len(rrf(chunks,list(reversed(chunks))))==2


def test_literature_is_actual_api_metadata_not_full_text():
    def handler(request):
        assert request.url.host=='www.ebi.ac.uk'
        assert request.url.params['resultType']=='core'
        return httpx.Response(200,json={'resultList':{'result':[{'id':'123','source':'MED','title':'Synthetic test title','abstractText':'<p>synthetic abstract</p>','pubYear':'2020'}]}})
    result=LiteratureClient(httpx.MockTransport(handler)).search('test')[0]
    assert result['pmid']=='123' and result['content_scope']=='abstract'
    assert result['review_status']=='pending' and not result['full_text_read']


def test_literature_failure_and_source_notes(repo):
    client=LiteratureClient(httpx.MockTransport(lambda r:httpx.Response(503)))
    with pytest.raises(AppError):client.search('test')
    service=EvidenceService(repo);service.initialize()
    assert service.list(True)
    assert all(c['review_status']=='source_note' for c in service.list(True))
