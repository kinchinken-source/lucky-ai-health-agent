from datetime import timedelta
from uuid import uuid4

from test_planning_v22_api import client
from test_planning_v22_workflow import ready, approve


def publish(client):
    draft = ready(client)
    response = approve(client, draft)
    assert response.status_code == 200, response.text
    return response.json()


def execute(client, cycle, **changes):
    data = dict(idempotency_key=str(uuid4()), slot_id='2026-11-09:main', assigned_plan_version=1,
                expected_revision=0, status='completed') | changes
    return client.post('/api/planning/rolling/cycles/'+cycle['id']+'/executions', json=data)


def review(client, cycle, mode='final'):
    response = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/reviews',
                           json=dict(idempotency_key=str(uuid4()), mode=mode))
    assert response.status_code == 200, response.text
    return response.json()


def close(client, cycle, report, **changes):
    return client.post('/api/planning/rolling/cycles/'+cycle['id']+'/close', json=dict(
        idempotency_key=str(uuid4()), final_review_id=report['review_id'],
        expected_cycle_revision=cycle['revision'], close_reason='window_ended',
        missing_data_acknowledged=True) | changes)


def later(client, days=7):
    store = client.app.state.store
    now = store.now()
    store.now = lambda: now + timedelta(days=days)


def next_cycle(client, previous, report, **changes):
    return client.post('/api/planning/rolling/cycles', json=dict(
        idempotency_key=str(uuid4()), goal_id=previous['latest_draft']['goal_id'],
        previous_plan_id=previous['id'], confirmed_review_id=report['review_id'], start_date='2026-11-16') | changes)


def test_execution_idempotency_audit_retract_and_no_invented_records(client):
    cycle = publish(client)
    assert all(r['status'] == 'not_recorded' and not r['has_record'] for r in cycle['execution'])
    key = str(uuid4())
    first = execute(client, cycle, idempotency_key=key)
    assert first.status_code == 200, first.text
    event = first.json()['execution_record']
    assert event['actual_minutes'] is None and event['revision'] == 1
    assert execute(client, cycle, idempotency_key=key).json()['execution_record'] == event
    assert execute(client, cycle, idempotency_key=key, actual_minutes=10).status_code == 409
    assert execute(client, cycle).status_code == 409
    result = execute(client, cycle, expected_revision=1, status='not_recorded')
    assert result.status_code == 200, result.text
    assert result.json()['execution_record']['record_id'] == event['record_id']
    with client.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM slot_execution_events').fetchone()[0] == 2
    summary = review(client, cycle, 'interim')['summary']
    assert summary['status_counts']['not_recorded'] == 1 and summary['observed_minutes_sum'] is None


def test_future_and_rest_cannot_be_filled_as_completed(client):
    cycle = publish(client)
    assert execute(client, cycle, slot_id='2026-11-10:main').status_code == 422
    later(client, 2)
    assert execute(client, cycle, slot_id='2026-11-11:main').status_code == 422


def test_interim_does_not_close_or_create_successor(client):
    cycle = publish(client)
    summary = review(client, cycle, 'interim')['summary']
    assert summary['elapsed_actionable_slots'] == 1 and summary['future_slots'] == 4
    assert summary['observed_minutes_sum'] is None and summary['coverage'] == 0
    assert client.get('/api/planning/rolling/cycles/'+cycle['id']).json()['effective_phase'] == 'active'
    assert len(client.get('/api/planning/rolling/cycles').json()) == 1


def test_early_close_requires_explicit_action_and_keeps_original_window(client):
    cycle = publish(client)
    report = review(client, cycle)
    assert close(client, cycle, report).status_code == 422
    result = close(client, cycle, report, close_reason='early_end')
    assert result.status_code == 200, result.text
    assert result.json()['end_date'] == '2026-11-15'
    assert next_cycle(client, cycle, report, start_date='2026-11-10').status_code == 409


def test_missing_data_close_then_explicit_next_cycle(client):
    cycle = publish(client)
    assert execute(client, cycle, status='skipped', actual_minutes=0, reason_code='time_shortage').status_code == 200
    later(client)
    report = review(client, cycle)
    summary = report['summary']
    assert summary['status_counts'] == {'completed': 0, 'partial': 0, 'skipped': 1, 'not_recorded': 4}
    assert summary['observed_minutes_sum'] == 0 and summary['minutes_observed_slots'] == 1
    assert close(client, cycle, report, missing_data_acknowledged=False).status_code == 422
    result = close(client, cycle, report)
    assert result.status_code == 200, result.text
    assert len(client.get('/api/planning/rolling/cycles').json()) == 1
    result = next_cycle(client, cycle, report)
    assert result.status_code == 201, result.text
    successor = result.json()
    assert successor['previous_plan_id'] == cycle['id'] and successor['end_date'] == '2026-11-22'
    assert successor['latest_draft']['execution_summary']['reason_counts']['time_shortage'] == 1
    assert successor['published_version'] is None
    assert approve(client, successor).status_code == 422
    assert approve(client, successor, missing_data_acknowledged=True).status_code == 200


def test_late_record_invalidates_review_and_old_successor_draft(client):
    cycle = publish(client)
    later(client)
    report = review(client, cycle)
    assert close(client, cycle, report).status_code == 200
    successor = next_cycle(client, cycle, report).json()
    assert execute(client, cycle, slot_id='2026-11-10:main', status='partial', actual_minutes=8,
                   difficulty='hard', reason_code='fatigue').status_code == 200
    assert approve(client, successor, missing_data_acknowledged=True).status_code == 409
    updated = review(client, cycle)
    closed = client.get('/api/planning/rolling/cycles/'+cycle['id']).json()
    assert close(client, closed, updated).status_code == 200
    result = client.post('/api/planning/rolling/cycles/'+successor['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=successor['version'], expected_cycle_revision=successor['revision']))
    assert result.status_code == 200, result.text
    assert result.json()['version'] == 2


def test_pain_is_not_offset_by_completion_or_checkbox(client):
    cycle = publish(client)
    assert execute(client, cycle, status='partial', actual_minutes=3, reason_code='pain_or_discomfort').status_code == 200
    later(client)
    report = review(client, cycle)
    assert report['summary']['safety_review_flags'] == ['pain_or_discomfort']
    assert close(client, cycle, report).status_code == 200
    successor = next_cycle(client, cycle, report).json()
    assert successor['status'] == 'needs_review'
    assert approve(client, successor, missing_data_acknowledged=True).status_code == 422


def test_current_cycle_pain_also_blocks_new_amendment(client):
    cycle = publish(client)
    assert execute(client, cycle, status='partial', actual_minutes=3, reason_code='pain_or_discomfort').status_code == 200
    result = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=cycle['version'], expected_cycle_revision=cycle['revision']))
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'needs_review'
    assert approve(client, result.json(), missing_data_acknowledged=True).status_code == 422


def test_outside_window_is_validation_error_not_internal_error(client):
    cycle = publish(client)
    later(client, 10)
    assert execute(client, cycle, slot_id='2026-11-17:main').status_code == 422


def test_unstructured_feedback_is_uncertainty_not_a_medical_diagnosis(client):
    cycle = publish(client)
    assert execute(client, cycle, feedback='需要人工理解的感受').status_code == 200
    report = review(client, cycle, 'interim')
    assert report['summary']['safety_review_flags'] == ['unstructured_feedback_requires_review']
    assert report['summary']['reason_counts']['pain_or_discomfort'] == 0


def test_observed_timestamp_cannot_predate_publication(client):
    cycle = publish(client)
    response = execute(client, cycle, observed_at='2026-11-09T08:00:00+08:00')
    assert response.status_code == 422
