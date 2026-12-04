import httpx
from backend.planning.research import PubMedClient,provenance
from backend.planning.evidence import LiteratureClient

def test_index_dates_retractions_and_missing_fields_do_not_become_verified_population():
 def handler(r):
  if r.url.path.endswith('esearch.fcgi'):return httpx.Response(200,json={'esearchresult':{'idlist':['42']}})
  return httpx.Response(200,text='<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>42</PMID><DateRevised><Year>2026</Year><Month>13</Month><Day>40</Day></DateRevised><Article><PublicationTypeList><PublicationType>Retracted Publication</PublicationType></PublicationTypeList></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>')
 record=PubMedClient(httpx.MockTransport(handler)).search('synthetic test')[0]
 assert record['source_updated_on'] is None and record['title']=='标题未提供'
 assert record['retracted'] and not record['metadata_checks']['update_date_known']
 assert record['population']['min_age'] is None and record['human_health_review']=='pending'

def test_primary_index_metadata_keeps_date_scope_and_license_distinct():
 raw=LiteratureClient.normalize(dict(source='MED',id='7',title='A review',pubYear='2025',abstractText='Abstract only.',
  firstPublicationDate='2025-12-10',dateOfRevision='2026-03-10',pubTypeList={'pubType':['Systematic Review']},isOpenAccess='Y',license='CC BY'))
 record=provenance(raw)
 assert record['metadata_checks']['update_date_known'] and record['content_scope']=='abstract'
 assert not record['full_text_obtained'] and not record['full_text_read']
 assert record['license_metadata']=='CC BY' and not record['metadata_checks']['population_verified']
