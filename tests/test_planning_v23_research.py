import httpx
from backend.planning.research import PubMedClient,open_text
from backend.agent.runtime import grounded_reply
from test_planning_v23_nutrition import product_client


def test_real_index_protocol_keeps_abstract_and_population_unknown(product_client):
    def handler(request):
        assert request.url.host=='www.ebi.ac.uk'
        return httpx.Response(200,json={'resultList':{'result':[dict(id='123456',source='MED',pmid='123456',pmcid='PMC123456',
            title='Training frequency systematic review',pubYear='2025',abstractText='Adults were studied; subgroup certainty remains limited.',
            pubTypeList={'pubType':['Systematic Review']},isOpenAccess='Y')]}})
    result=product_client.app.state.planning.evidence.research('training frequency',transport=httpx.MockTransport(handler))
    source=next(e for e in result['evidence'] if e['id']=='MED:123456')
    assert source['content_scope']=='abstract' and not source['full_text_read']
    assert source['review_status']=='pending' and source['population']['min_age'] is None
    assert source['pubmed_url']=='https://pubmed.ncbi.nlm.nih.gov/123456/'
    text,refs,status=grounded_reply('摘要结论需复核 [资料:MED:123456]',{'MED:123456':source},True,False)
    assert status=='cited' and refs[0]['id']=='MED:123456'


def test_open_text_requires_permission_and_does_not_claim_reading_an_excerpt():
    record=dict(id='MED:1',pmcid='PMC1234',open_access=True,text='abstract',full_text_read=False)
    xml='<article><front><license href="https://creativecommons.org/licenses/by/4.0/">CC BY</license></front><body><p>'+('text '*1600)+'</p></body></article>'
    result=open_text(record,httpx.MockTransport(lambda r:httpx.Response(200,text=xml)))
    assert result['full_text_obtained'] and not result['full_text_read']
    assert result['content_scope']=='licensed_full_text_excerpt' and result['text_truncated']
    no_license=open_text(record,httpx.MockTransport(lambda r:httpx.Response(200,text='<article><body>private text</body></article>')))
    assert no_license['license_status']=='reuse_permission_unknown' and no_license['text']=='abstract'


def test_pubmed_uses_bounded_primary_metadata_requests():
    calls=[]
    def handler(request):
        calls.append(request)
        if request.url.path.endswith('esearch.fcgi'):return httpx.Response(200,json={'esearchresult':{'idlist':['42']}})
        return httpx.Response(200,text='<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>42</PMID><Article><ArticleTitle>Strength frequency review</ArticleTitle><Abstract><AbstractText>Limited populations.</AbstractText></Abstract><Journal><JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal><PublicationTypeList><PublicationType>Meta-Analysis</PublicationType></PublicationTypeList></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>')
    result=PubMedClient(httpx.MockTransport(handler)).search('strength frequency')
    assert len(calls)==2 and result[0]['id']=='MED:42'
    assert result[0]['evidence_type']==['Meta-Analysis'] and not result[0]['full_text_read']


def test_citation_suffix_normalization_cannot_invent_or_disambiguate_sources():
    from backend.agent.runtime import canonical_citations
    sources={'PPR:PPR123':{},'MED:42':{}}
    assert canonical_citations('[资料:PPR123] [资料:42]',sources)=='[资料:PPR:PPR123] [资料:MED:42]'
    assert canonical_citations('[资料:made-up]',sources)=='[资料:made-up]'
    assert canonical_citations('[资料:42]',sources|{'OTHER:42':{}})=='[资料:42]'


def test_literal_older_population_and_protocol_are_visible_without_inventing_age_eligibility():
    from backend.planning.research import provenance
    record=provenance({'title':'Training in adults over 60 years of age: a protocol','id':'MED:1'})
    assert 'adults over 60' in record['population']['label']
    assert record['population']['min_age'] is None and not record['population']['verified']
    assert record['publication_stage']=='protocol'
    assert any('不提供' in line for line in record['limitations'])
