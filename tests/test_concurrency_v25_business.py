"""Business invariants with reusable connections, not just handle mechanics."""
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
import pytest
from backend.database.connections import ConnectionCache
from test_planning_v22_api import client
from test_planning_v22_workflow import ready
from test_planning_v22_boundaries import test_committed_publication_survives_checkpoint_failure_and_explicit_recovery as checkpoint_scenario

@pytest.fixture
def cached_client(client):
 store=client.app.state.store
 if store.connection_cache is None:
  store.connection_cache=ConnectionCache(store.path,store.lock_timeout,fair_writes=True)
  store.read_cache=ConnectionCache(store.path,min(1,store.lock_timeout),readonly=True)
 store.batch_reads=True
 return client

def test_concurrent_identical_approval_publishes_once(cached_client):
 c=cached_client;cycle=ready(c);body=dict(idempotency_key=str(uuid4()),action='approve',version=cycle['version'],
  generation_id=cycle['generation_id'],snapshot_digest=cycle['snapshot_digest'],expected_cycle_revision=cycle['revision'],evidence_reviewed=True)
 path='/api/planning/rolling/cycles/'+cycle['id']+'/decisions'
 with ThreadPoolExecutor(2) as pool:rs=list(pool.map(lambda _:c.post(path,json=body),range(2)))
 assert any(r.status_code==200 for r in rs)
 assert all(r.status_code==200 or (r.status_code==409 and r.json()['error']['code']=='PLAN_BUSY') for r in rs)
 # A concurrent request may meet the existing workflow lease. Retrying the
 # same approval after completion must return its one committed receipt.
 assert c.post(path,json=body).status_code==200
 with c.app.state.store.connect() as db:
  assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]==1
 assert c.get('/api/planning/rolling/cycles/'+cycle['id']).json()['published_version']==1

@pytest.mark.parametrize('method',['put','put_writes'])
def test_published_result_survives_checkpoint_failure_with_cached_connections(cached_client,monkeypatch,method):
 checkpoint_scenario(cached_client,monkeypatch,method)
