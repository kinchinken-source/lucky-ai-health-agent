from datetime import timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.errors import AppError
from backend.planning.provider import SlotDemoPlanner
from test_backend import FakeProvider
from test_planning_v22_api import client, create
from test_planning_v22_workflow import ready, approve


def profile(client):
    client.put('/api/planning/profile', json={'available_minutes': [20]*7,
        'adult_confirmed': True, 'general_lifestyle_confirmed': True})


def test_checkpoint_reopen_does_not_generate_or_auto_approve(client):
    cycle = ready(client)
    with TestClient(create_app(client.app.state.settings, FakeProvider())) as reopened:
        current = reopened.get('/api/planning/rolling/cycles/'+cycle['id']).json()
        assert current['published_version'] is None
        result = approve(reopened, current)
        assert result.status_code == 200, result.text
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0] == 1


def test_publish_failure_rolls_back_then_same_authorized_request_recovers(client):
    cycle = ready(client)
    key = str(uuid4())
    with client.app.state.store.connect() as db:
        db.execute("CREATE TRIGGER stop_publish BEFORE UPDATE OF published_version ON plans BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    assert approve(client, cycle, idempotency_key=key).status_code == 503
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 0
        db.execute('DROP TRIGGER stop_publish')
    assert approve(client, cycle, idempotency_key=str(uuid4())).status_code == 409
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 0
    result = approve(client, cycle, idempotency_key=key)
    assert result.status_code == 200, result.text
    assert result.json()['published_version'] == 1
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 1


def test_same_inputs_cannot_reset_failed_generation_budget(client):
    class Bad(SlotDemoPlanner):
        def __init__(self):self.calls = 0
        def generate(self, context, correction=None):
            self.calls += 1
            output, usage = super().generate(context, correction)
            body = output.model_dump()
            body['selections'][0]['minutes'] = 500
            return body, usage
    provider = Bad()
    client.app.state.planning.provider = provider
    profile(client)
    assert create(client).status_code == 422
    cycle = client.get('/api/planning/rolling/cycles').json()[0]
    assert provider.calls == 2 and cycle['version'] == 0
    response = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=0, expected_cycle_revision=cycle['revision']))
    assert response.status_code == 200
    assert provider.calls == 2
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT calls_reserved FROM planning_operations WHERE kind='generation'").fetchone()[0] == 2


def test_unknown_network_result_is_not_automatically_retried(client):
    class Timeout(SlotDemoPlanner):
        def __init__(self):self.calls = 0
        def generate(self, *args):
            self.calls += 1
            raise AppError(504, 'MODEL_TIMEOUT', 'synthetic timeout')
    provider = Timeout()
    client.app.state.planning.provider = provider
    profile(client)
    assert create(client).status_code == 504
    cycle = client.get('/api/planning/rolling/cycles').json()[0]
    client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=0, expected_cycle_revision=cycle['revision']))
    assert provider.calls == 1
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT state FROM planning_operations WHERE kind='generation'").fetchone()[0] == 'unknown'


def test_delayed_first_publication_rebases_same_cycle(client):
    cycle = ready(client)
    store = client.app.state.store
    now = store.now()
    store.now = lambda: now + timedelta(days=2)
    assert approve(client, cycle).status_code == 409
    result = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=1, expected_cycle_revision=cycle['revision'], start_date='2026-11-11'))
    assert result.status_code == 200, result.text
    rebased = result.json()
    assert rebased['id'] == cycle['id'] and rebased['version'] == 2 and rebased['end_date'] == '2026-11-17'
    assert approve(client, rebased).status_code == 200


def test_rejection_allows_explicit_new_version_without_new_cycle(client):
    cycle = ready(client)
    response = approve(client, cycle, action='reject')
    assert response.status_code == 200
    rejected = response.json()
    result = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=cycle['version'], expected_cycle_revision=rejected['revision']))
    assert result.status_code == 200, result.text
    assert result.json()['id'] == cycle['id'] and result.json()['version'] == 2


def test_explicit_generation_resume_keeps_budget_and_still_waits_for_approval(client):
    class LocalBlocked(SlotDemoPlanner):
        def generate(self, *args):raise AppError(503, 'MODEL_NOT_CONFIGURED', 'synthetic local block')
    client.app.state.planning.provider = LocalBlocked()
    profile(client)
    assert create(client).status_code == 503
    cycle = client.get('/api/planning/rolling/cycles').json()[0]
    operation = cycle['operation']
    client.app.state.planning.provider = SlotDemoPlanner()
    data = dict(idempotency_key=str(uuid4()), expected_operation_revision=operation['revision'])
    path = '/api/planning/rolling/operations/'+operation['id']+'/resume'
    response = client.post(path, json=data)
    assert response.status_code == 200, response.text
    current = response.json()
    assert current['status'] == 'awaiting_approval' and current['published_version'] is None
    assert current['operation']['calls_reserved'] == 2
    assert client.post(path, json=data).status_code == 200
    assert approve(client, current).status_code == 200


def test_unknown_retry_needs_explicit_ack_and_remains_within_original_budget(client):
    class Timeout(SlotDemoPlanner):
        def __init__(self):self.calls = 0
        def generate(self, *args):
            self.calls += 1
            raise AppError(504, 'MODEL_TIMEOUT', 'synthetic timeout')
    provider = Timeout();client.app.state.planning.provider = provider
    profile(client);assert create(client).status_code == 504
    operation = client.get('/api/planning/rolling/cycles').json()[0]['operation']
    path = '/api/planning/rolling/operations/'+operation['id']+'/resume'
    data = dict(idempotency_key=str(uuid4()), expected_operation_revision=operation['revision'])
    assert client.post(path, json=data).status_code == 422
    assert provider.calls == 1
    assert client.post(path, json=data | {'retry_unknown': True}).status_code == 504
    assert provider.calls == 2
    operation = client.get('/api/planning/rolling/operations/'+operation['id']).json()
    assert client.post(path, json=dict(idempotency_key=str(uuid4()), expected_operation_revision=operation['revision'], retry_unknown=True)).status_code == 409
    assert provider.calls == 2
