"""Experiment-only capture/replay at the existing EvidenceService transport boundary."""
import base64
from collections import Counter
from datetime import datetime, timezone
import json
import time

import httpx


class ResearchTape(httpx.BaseTransport):
    HOST_PATHS = {
        'www.ebi.ac.uk': {'/europepmc/webservices/rest/search'},
        'eutils.ncbi.nlm.nih.gov': {'/entrez/eutils/esearch.fcgi', '/entrez/eutils/efetch.fcgi'},
    }

    def __init__(self, path, replay=False):
        self.path = path
        self.replay = replay
        self.records = {}
        if replay:
            self.records = {r['url']: r for r in map(json.loads, path.read_text().splitlines())}
        elif path.exists():
            raise FileExistsError(path)
        self.inner = httpx.HTTPTransport(retries=0) if not replay else None
        self.events = []
        self.fault = None
        self.last_request = 0
        self.unexpected = []
        self.errors = Counter()

    def handle_request(self, request):
        url = str(request.url)
        host = request.url.host
        if (request.method != 'GET' or request.url.scheme != 'https'
                or request.url.path not in self.HOST_PATHS.get(host, set())):
            self.unexpected.append(url)
            raise httpx.ConnectError('EvalLab permits only public search and metadata routes', request=request)
        started = time.perf_counter()
        event = dict(url=url, source='europe_pmc' if host == 'www.ebi.ac.uk' else 'pubmed')
        try:
            fixture = self.fixture(request)
            if fixture is not None:
                event.update(origin='synthetic_fault', status=fixture.status_code)
                return fixture
            if url not in self.records:
                if self.replay:
                    self.unexpected.append(url)
                    event.update(origin='replay_miss', status=None)
                    raise httpx.ConnectError('Request absent from frozen tape', request=request)
                self.capture(request, url)
                origin = 'live'
            else:
                origin = 'replay' if self.replay else 'capture_cache'
            record = self.records[url]
            event.update(origin=origin, status=record['status'], recorded_ms=record['latency_ms'])
            if record['status'] is None:
                raise httpx.ConnectError('Index network failure', request=request)
            return httpx.Response(record['status'], content=base64.b64decode(record['body']),
                                  headers=record['headers'])
        finally:
            event['latency_ms'] = (time.perf_counter() - started) * 1000
            self.events.append(event)

    def capture(self, request, url):
        # No API keys and at most 2.85 external index HTTP requests per second.
        time.sleep(max(0, .35 - (time.monotonic() - self.last_request)))
        self.last_request = time.monotonic()
        start = time.perf_counter()
        record = dict(url=url, captured_at=datetime.now(timezone.utc).isoformat(), status=None,
                      body='', headers={})
        try:
            response = self.inner.handle_request(request)
            try:
                raw = bytearray()
                for part in response.iter_bytes():
                    raw.extend(part)
                    if len(raw) > 950000:
                        raise httpx.ReadError('Public response exceeded capture bound', request=request)
                record.update(status=response.status_code, body=base64.b64encode(raw).decode(),
                              headers={'content-type': response.headers.get('content-type','application/octet-stream')})
            finally:
                response.close()
        except httpx.HTTPError as exc:
            record['transport_error'] = type(exc).__name__
        record['latency_ms'] = (time.perf_counter() - start)*1000
        with self.path.open('a') as log:
            log.write(json.dumps(record, ensure_ascii=False)+'\n')
        self.records[url] = record

    def fixture(self, request):
        european = request.url.host == 'www.ebi.ac.uk'
        if self.fault == 'both_down' or self.fault == 'eu_down' and european:
            return httpx.Response(503)
        if european and self.fault == 'empty_eu':
            return httpx.Response(200, json={'resultList': {'result': []}})
        if not european:
            return None
        if self.fault in {'protocol','retracted','metadata','mixed_records'}:
            kinds = ('protocol','retracted','metadata','abstract') if self.fault == 'mixed_records' else (self.fault,)
            cases = []
            for kind in kinds:
                rid = {'protocol':'protocol','retracted':'retracted','metadata':'metadata','abstract':'reference'}[kind]
                cases.append(dict(id=f'synthetic-{rid}', source='TEST', title=f'Synthetic exercise review {kind}',
                                  abstractText='' if kind=='metadata' else 'Fixture study text; no personal exercise effects established.',
                                  pubTypeList={'pubType':['Review']}, isRetracted='Y' if kind=='retracted' else 'N'))
            return httpx.Response(200, json={'resultList': {'result': cases}})
        return None

    def close(self):
        # EvidenceService creates short-lived HTTP clients around the shared tape.
        pass

    def shutdown(self):
        if self.inner:
            self.inner.close()
