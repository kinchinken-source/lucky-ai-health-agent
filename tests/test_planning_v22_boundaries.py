"""Window expiry and the business-commit/checkpoint-write failure boundary."""
from datetime import datetime, timedelta, timezone
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.sqlite import SqliteSaver

from backend.api.app import create_app
from backend.errors import AppError
from backend.planning.provider import SlotDemoPlanner
from backend.planning.rolling import effective_phase, RollingPlanningService, window_bounds
from test_backend import FakeProvider
from test_planning_v22_api import client, create
from test_planning_v22_workflow import ready, approve


@pytest.mark.parametrize('zone,start,end', [
    ('Asia/Shanghai', '2026-11-09', '2026-11-15'),
    ('America/New_York', '2026-03-06', '2026-03-12'),
])
def test_unapproved_window_expires_at_next_local_midnight(zone, start, end):
    cycle = dict(phase='planning', start_date=start, end_date=end, timezone=zone)
    boundary = window_bounds(cycle)[1]
    assert effective_phase(cycle, boundary-timedelta(microseconds=1)) == 'planning'
    assert effective_phase(cycle, boundary) == 'awaiting_review'
    assert effective_phase(cycle, boundary+timedelta(days=2)) == 'awaiting_review'
    assert effective_phase(cycle | {'phase': 'closed'}, boundary) == 'closed'


@pytest.mark.parametrize('action', ['generate', 'edit', 'approve', 'resume'])
def test_expired_unapproved_cycle_cannot_create_or_save_a_candidate(client, action):
    cycle = ready(client)
    store = client.app.state.store
    store.now = lambda: datetime(2026, 11, 15, 16, tzinfo=timezone.utc)
    class NoCalls(SlotDemoPlanner):
        def generate(self, *args):pytest.fail('Expired cycle must not call a provider')
    client.app.state.planning.provider = NoCalls()
    base = '/api/planning/rolling'
    if action == 'generate':
        result = client.post(base+'/cycles/'+cycle['id']+'/generations', json=dict(
            idempotency_key=str(uuid4()), base_version=1, expected_cycle_revision=cycle['revision'], start_date='2026-11-16'))
    elif action == 'edit':
        result = client.put(base+'/cycles/'+cycle['id']+'/slots', json=dict(
            idempotency_key=str(uuid4()), version=1, expected_cycle_revision=cycle['revision'],
            output={'selections': cycle['latest_draft']['selections']}))
    elif action == 'approve':
        result = approve(client, cycle)
    else:
        result = client.post(base+'/operations/'+cycle['generation_id']+'/resume', json=dict(
            idempotency_key=str(uuid4()), expected_operation_revision=cycle['operation']['revision']))
    assert result.status_code == 409, result.text
    assert result.json()['error']['code'] == 'CYCLE_ENDED'
    with store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_versions').fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 0
        assert db.execute("SELECT calls_reserved FROM planning_operations WHERE kind='generation'").fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM planning_operations WHERE kind IN ('edit','decision','resume')").fetchone()[0] == 0


def test_expired_initial_cycle_without_a_draft_does_not_reserve_a_call(client):
    cycle = create(client).json()  # No profile: no provider operation was reserved.
    store = client.app.state.store
    now = store.now();store.now = lambda: now+timedelta(days=7)
    result = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=0, expected_cycle_revision=cycle['revision']))
    assert result.status_code == 409 and result.json()['error']['code'] == 'CYCLE_ENDED'
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM planning_operations WHERE kind='generation'").fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0] == 0


def test_expired_generation_resume_cannot_spend_remaining_budget(client):
    class LocalFailure(SlotDemoPlanner):
        def generate(self, *args):raise AppError(503, 'MODEL_NOT_CONFIGURED', 'synthetic local failure')
    client.app.state.planning.provider = LocalFailure()
    client.put('/api/planning/profile', json=dict(available_minutes=[20]*7,
        adult_confirmed=True, general_lifestyle_confirmed=True))
    assert create(client).status_code == 503
    cycle = client.get('/api/planning/rolling/cycles').json()[0]
    assert cycle['version'] == 0 and cycle['operation']['calls_reserved'] == 1
    now = client.app.state.store.now()
    client.app.state.store.now = lambda: now+timedelta(days=7)
    result = client.post('/api/planning/rolling/operations/'+cycle['operation']['id']+'/resume', json=dict(
        idempotency_key=str(uuid4()), expected_operation_revision=cycle['operation']['revision']))
    assert result.status_code == 409 and result.json()['error']['code'] == 'CYCLE_ENDED'
    current = client.get('/api/planning/rolling/operations/'+cycle['operation']['id']).json()
    assert current['calls_reserved'] == 1 and current['revision'] == cycle['operation']['revision']


@pytest.mark.parametrize('invalid_first_output', [False, True])
def test_generation_crossing_expiry_cannot_save_or_reserve_a_second_attempt(client, invalid_first_output):
    class CrossesMidnight(SlotDemoPlanner):
        calls = 0
        def generate(self, context, correction=None):
            self.calls += 1
            output, usage = super().generate(context, correction)
            client.app.state.store.now = lambda: datetime(2026, 11, 15, 16, tzinfo=timezone.utc)
            if invalid_first_output:
                output = output.model_dump();output['selections'][0]['minutes'] = 500
            return output, usage
    provider = CrossesMidnight();client.app.state.planning.provider = provider
    client.put('/api/planning/profile', json=dict(available_minutes=[20]*7,
        adult_confirmed=True, general_lifestyle_confirmed=True))
    result = create(client)
    assert result.status_code == 409 and result.json()['error']['code'] == 'CYCLE_ENDED'
    assert provider.calls == 1
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_versions').fetchone()[0] == 0
        assert db.execute("SELECT calls_reserved FROM planning_operations WHERE kind='generation'").fetchone()[0] == 1


def test_pending_publish_node_checks_expiry_before_resuming_approval(client):
    cycle = ready(client)
    key = str(uuid4());planning = client.app.state.planning
    with planning.store.connect() as db:
        db.execute("CREATE TRIGGER stop_publish BEFORE UPDATE OF published_version ON plans BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    assert approve(client, cycle, idempotency_key=key).status_code == 503
    with planning.store.connect() as db:
        db.execute('DROP TRIGGER stop_publish')
        intent = db.execute("SELECT id FROM planning_operations WHERE kind='decision' AND request_key=?", (key,)).fetchone()[0]
    now = planning.store.now();planning.store.now = lambda: now+timedelta(days=7)
    with planning.lease(cycle['id']) as owner, pytest.raises(AppError) as caught:
        RollingPlanningService(planning).run(cycle['id'], cycle['generation_id'], owner, intent=intent)
    assert caught.value.code == 'CYCLE_ENDED'
    with planning.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0] == 1


def test_edit_crossing_expiry_does_not_save_a_new_version(client, monkeypatch):
    cycle = ready(client)
    original = RollingPlanningService.assemble
    def crosses_midnight(service, *args, **kwargs):
        result = original(service, *args, **kwargs)
        service.store.now = lambda: datetime(2026, 11, 15, 16, tzinfo=timezone.utc)
        return result
    monkeypatch.setattr(RollingPlanningService, 'assemble', crosses_midnight)
    result = client.put('/api/planning/rolling/cycles/'+cycle['id']+'/slots', json=dict(
        idempotency_key=str(uuid4()), version=1, expected_cycle_revision=cycle['revision'],
        output={'selections': cycle['latest_draft']['selections']}))
    assert result.status_code == 409 and result.json()['error']['code'] == 'CYCLE_ENDED'
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM plan_versions').fetchone()[0] == 1
        assert db.execute("SELECT COUNT(*) FROM planning_operations WHERE kind='edit'").fetchone()[0] == 0


def test_publish_crossing_expiry_during_validation_does_not_commit(client, monkeypatch):
    cycle = ready(client)
    original = RollingPlanningService.check_intent
    def crosses_midnight(service, state, *args, **kwargs):
        result = original(service, state, *args, **kwargs)
        if state.get('approval_intent_id'):
            service.store.now = lambda: datetime(2026, 11, 15, 16, tzinfo=timezone.utc)
        return result
    monkeypatch.setattr(RollingPlanningService, 'check_intent', crosses_midnight)
    result = approve(client, cycle)
    assert result.status_code == 409 and result.json()['error']['code'] == 'CYCLE_ENDED'
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT published_version FROM plans WHERE id=?', (cycle['id'],)).fetchone()[0] is None
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 0


def test_old_publication_does_not_hide_failure_of_a_new_amendment(client):
    cycle = approve(client, ready(client)).json()
    result = client.put('/api/planning/rolling/cycles/'+cycle['id']+'/slots', json=dict(
        idempotency_key=str(uuid4()), version=1, expected_cycle_revision=cycle['revision'],
        output={'selections': cycle['latest_draft']['selections']}))
    assert result.status_code == 200, result.text
    candidate = result.json();key = str(uuid4());store = client.app.state.store
    with store.connect() as db:
        db.execute("CREATE TRIGGER stop_amendment BEFORE UPDATE OF published_version ON plans BEGIN SELECT RAISE(ABORT,'synthetic'); END")
    assert approve(client, candidate, idempotency_key=key).status_code == 503
    with store.connect() as db:
        assert db.execute('SELECT published_version FROM plans WHERE id=?', (cycle['id'],)).fetchone()[0] == 1
        assert db.execute('SELECT state FROM planning_operations WHERE id=?', (cycle['generation_id'],)).fetchone()[0] == 'succeeded'
        assert db.execute('SELECT state FROM planning_operations WHERE id=?', (candidate['generation_id'],)).fetchone()[0] == 'failed'
        db.execute('DROP TRIGGER stop_amendment')
    assert approve(client, candidate, idempotency_key=key).status_code == 200
    with store.connect() as db:
        assert db.execute('SELECT state FROM planning_operations WHERE id=?', (candidate['generation_id'],)).fetchone()[0] == 'succeeded'
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 2


@pytest.mark.parametrize('method', ['put', 'put_writes'])
def test_committed_publication_survives_checkpoint_failure_and_explicit_recovery(client, monkeypatch, method):
    cycle = ready(client)
    store = client.app.state.store
    original = getattr(SqliteSaver, method)
    failures = []
    def fail_after_publication(saver, *args, **kwargs):
        with store.connect() as db:
            published = db.execute('SELECT published_version FROM plans WHERE id=?', (cycle['id'],)).fetchone()[0]
        if published == 1 and not failures:
            failures.append(method)
            raise OSError('synthetic checkpoint disk failure after business commit')
        return original(saver, *args, **kwargs)
    key = str(uuid4())
    with monkeypatch.context() as fault:
        fault.setattr(SqliteSaver, method, fail_after_publication)
        response = approve(client, cycle, idempotency_key=key)
    assert failures == [method]
    assert response.status_code == 200, response.text
    with store.connect() as db:
        generation = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (cycle['generation_id'],)).fetchone())
        decision = dict(db.execute("SELECT * FROM planning_operations WHERE kind='decision' AND request_key=?", (key,)).fetchone())
        assert generation['state'] == decision['state'] == 'succeeded'
        assert generation['error_code'] is None
        assert json.loads(generation['audit_metadata'])['checkpoint_recovery_pending']
        assert db.execute('SELECT status,published_version FROM plans WHERE id=?', (cycle['id'],)).fetchone()[:] == ('published', 1)
    assert approve(client, cycle, idempotency_key=key).status_code == 200
    # Reopen the actual SQLite saver. Even expired inputs must not replay provider calls
    # or re-authorize a publication that the business transaction already committed.
    with TestClient(create_app(client.app.state.settings, FakeProvider())) as reopened:
        service = reopened.app.state.planning
        now = store.now();service.store.now = lambda: now+timedelta(days=8)
        class NoCalls(SlotDemoPlanner):
            def generate(self, *args):pytest.fail('Checkpoint recovery must reuse the saved candidate')
        service.provider = NoCalls()
        config = {'configurable': {'thread_id': 'rolling:'+cycle['id']+':'+cycle['generation_id']}}
        with service.graph(RollingPlanningService(service)) as graph:
            checkpoint = graph.get_state(config)
            if method == 'put':
                assert checkpoint.next or checkpoint.tasks  # Pending node writes may already describe the result.
        current = reopened.get('/api/planning/rolling/operations/'+cycle['generation_id']).json()
        result = reopened.post('/api/planning/rolling/operations/'+cycle['generation_id']+'/resume', json=dict(
            idempotency_key=str(uuid4()), expected_operation_revision=current['revision']))
        assert result.status_code == 200, result.text
        with service.graph(RollingPlanningService(service)) as graph:
            restored = graph.get_state(config)
            assert not restored.next and not restored.tasks
        assert approve(reopened, cycle, idempotency_key=key).status_code == 200
        with service.store.connect() as db:
            assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 1
            assert db.execute('SELECT COUNT(*) FROM plan_attempts').fetchone()[0] == 1
            row = db.execute('SELECT state,calls_reserved,audit_metadata FROM planning_operations WHERE id=?', (cycle['generation_id'],)).fetchone()
            assert row['state'] == 'succeeded' and row['calls_reserved'] == 1
            assert not json.loads(row['audit_metadata'])['checkpoint_recovery_pending']
