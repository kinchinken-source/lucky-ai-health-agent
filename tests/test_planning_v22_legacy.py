import copy
from uuid import uuid4

from backend.planning.provider import DemoPlanner, SlotDemoPlanner
from test_planning_v22_api import client, create
from test_planning_v22_workflow import approve
from test_planning_workflow import prepare, start, approve as approve_legacy


def published(client):
    client.app.state.planning.provider = DemoPlanner()
    gid = prepare(client) if client.get('/api/planning/profile').json() is None else client.get('/api/planning/goals').json()[0]['id']
    plan = start(client, gid)
    response = approve_legacy(client, plan)
    assert response.status_code == 200, response.text
    return response.json()


def bridge_body(*plans):
    return dict(idempotency_key=str(uuid4()), selected_plan_id=plans[-1]['id'], confirmations=[dict(
        plan_id=p['id'], published_version=p['published_version'], last_effective_date='2026-11-08',
        timezone='Asia/Shanghai', confirmed_ended=True) for p in plans])


def confirm(client, body):
    return client.post('/api/planning/rolling/legacy-transition', json=body)


def bridged_cycle(client, bridge):
    client.app.state.planning.provider = SlotDemoPlanner()
    return create(client, previous_plan_id=bridge['previous_plan_id'], confirmed_review_id=bridge['confirmed_review_id'])


def test_multiple_publications_require_complete_explicit_confirmation(client):
    a, b = published(client), published(client)
    assert create(client).status_code == 409
    state = client.get('/api/planning/rolling/legacy-transition').json()
    assert {p['plan_id'] for p in state['plans']} == {a['id'], b['id']}
    assert state['bridge'] is None
    assert confirm(client, bridge_body(a)).status_code == 409
    body = bridge_body(a, b)
    result = confirm(client, body)
    assert result.status_code == 200, result.text
    assert confirm(client, body).json() == result.json()
    altered = copy.deepcopy(body);altered['confirmations'][0]['last_effective_date']='2026-11-07'
    assert confirm(client, altered).status_code == 409
    # The mode switch already prevents parallel legacy generation before a rolling cycle exists.
    goal_id = client.get('/api/planning/goals').json()[0]['id']
    assert client.post('/api/planning/plans', json=dict(goal_id=goal_id, idempotency_key=str(uuid4()))).status_code == 409
    assert client.post('/api/planning/plans/'+a['id']+'/review', json=dict(idempotency_key=str(uuid4()))).status_code == 409
    cycle = bridged_cycle(client, result.json())
    assert cycle.status_code == 201, cycle.text
    data = cycle.json()
    assert data['previous_plan_id'] == b['id']
    summary = data['latest_draft']['execution_summary']
    assert summary['source'] == 'legacy_day_observations' and 'status_counts' not in summary
    assert summary['legacy_day_observations'] == []
    assert approve(client, data).status_code == 422  # Explicitly acknowledge the different grain/data gap.
    assert approve(client, data, missing_data_acknowledged=True).status_code == 200
    for p in (a, b):
        old = client.get('/api/planning/plans/'+p['id']).json()
        assert old['goal']['weeks'] == 4 and old['versions'] == p['versions']


def test_unknown_end_dates_and_overlapping_timezones_are_rejected(client):
    a = published(client)
    body = bridge_body(a)
    body['confirmations'][0]['confirmed_ended'] = False
    assert confirm(client, body).status_code == 422
    body = bridge_body(a);body['confirmations'][0]['last_effective_date']='2026-11-10'
    assert confirm(client, body).status_code == 422
    body = bridge_body(a);body['confirmations'][0]['timezone']='America/Los_Angeles'
    bridge = confirm(client, body)
    assert bridge.status_code == 200, bridge.text
    # Nov 9 Shanghai begins before the declared Nov 8 Los Angeles date has ended.
    assert bridged_cycle(client, bridge.json()).status_code == 409


def test_legacy_late_entries_invalidate_bridge_and_candidate_until_reconfirmed(client):
    a = published(client)
    body = bridge_body(a);bridge = confirm(client, body).json()
    cycle = bridged_cycle(client, bridge).json()
    response = client.post('/api/planning/plans/'+a['id']+'/execution', json=dict(
        day=1, status='partial', actual_minutes=None, version=0))
    assert response.status_code == 200, response.text
    assert approve(client, cycle, missing_data_acknowledged=True).status_code == 409
    assert client.get('/api/planning/rolling/legacy-transition').json()['stale']
    body['idempotency_key']=str(uuid4())
    renewed = confirm(client, body)
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()['confirmed_review_id'] != bridge['confirmed_review_id']
    regenerated = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=cycle['version'], expected_cycle_revision=cycle['revision']))
    assert regenerated.status_code == 200, regenerated.text
    draft = regenerated.json()
    observation = draft['latest_draft']['execution_summary']['legacy_day_observations'][0]
    assert observation['body']['status'] == 'partial' and observation['body']['actual_minutes'] is None
    assert approve(client, draft, missing_data_acknowledged=True).status_code == 200


def test_existing_pending_legacy_draft_cannot_publish_after_bridge(client):
    a = published(client)
    pending = start(client, a['goal_id'])
    assert confirm(client, bridge_body(a)).status_code == 200
    assert approve_legacy(client, pending).status_code == 409
    assert client.get('/api/planning/plans/'+pending['id']).status_code == 200
