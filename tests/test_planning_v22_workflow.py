import copy
import json
from uuid import uuid4

import pytest

from backend.planning.provider import SlotDemoPlanner
from test_planning_v22_api import client, create


def ready(client):
    assert client.put('/api/planning/profile', json={
        'available_minutes': [20]*7, 'adult_confirmed': True, 'general_lifestyle_confirmed': True,
    }).status_code == 200
    result = create(client)
    assert result.status_code == 201, result.text
    return result.json()


def approve(client, cycle, **changes):
    return client.post('/api/planning/rolling/cycles/'+cycle['id']+'/decisions', json=dict(
        idempotency_key=str(uuid4()), action='approve', version=cycle['version'],
        generation_id=cycle['generation_id'], snapshot_digest=cycle['snapshot_digest'],
        expected_cycle_revision=cycle['revision'], evidence_reviewed=True) | changes)


def test_initial_draft_is_single_week_and_requires_explicit_approval(client):
    cycle = ready(client)
    draft = cycle['latest_draft']
    assert cycle['status'] == 'awaiting_approval' and cycle['published_version'] is None
    assert len(draft['days']) == 7 and draft['end_date'] == '2026-11-15'
    assert isinstance(draft['weekly_summary'], dict) and 'weekly_outline' not in draft
    assert draft['execution_summary'] is None
    assert all(d['items'][0]['kind'] != 'diet' for d in draft['days'])  # Explicit activity wins over title.
    assert approve(client, cycle, evidence_reviewed=False).status_code == 422
    key = str(uuid4())
    result = approve(client, cycle, idempotency_key=key)
    assert result.status_code == 200, result.text
    assert result.json()['published_version'] == 1
    assert approve(client, cycle, idempotency_key=key).status_code == 200
    with client.app.state.store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0] == 1


def test_profile_change_hides_and_blocks_old_candidate(client):
    cycle = ready(client)
    profile = client.get('/api/planning/profile').json()
    profile['available_minutes'] = [10]*7
    client.put('/api/planning/profile', json=profile)
    assert approve(client, cycle).status_code == 409
    current = client.get('/api/planning/rolling/cycles/'+cycle['id']).json()
    assert current['stale'] and current['latest_draft'] is None
    result = client.post('/api/planning/rolling/cycles/'+cycle['id']+'/generations', json=dict(
        idempotency_key=str(uuid4()), base_version=1, expected_cycle_revision=cycle['revision']))
    assert result.status_code == 200, result.text
    assert result.json()['version'] == 2
    assert result.json()['latest_draft']['weekly_summary']['planned_minutes'] == 50


def test_review_cannot_be_bypassed_and_edit_uses_new_checkpoint(client):
    class Prose(SlotDemoPlanner):
        def generate(self, context, correction=None):
            output, usage = super().generate(context, correction)
            output.selections[0].rationale = '未经证实的断言'
            return output, usage
    client.app.state.planning.provider = Prose()
    cycle = ready(client)
    assert cycle['status'] == 'needs_review'
    assert approve(client, cycle).status_code == 422
    choices = cycle['latest_draft']['selections']
    choices[0]['rationale'] = ''
    result = client.put('/api/planning/rolling/cycles/'+cycle['id']+'/slots', json=dict(
        idempotency_key=str(uuid4()), version=1, expected_cycle_revision=1, output={'selections': choices}))
    assert result.status_code == 200, result.text
    new = result.json()
    assert new['version'] == 2 and new['generation_id'] != cycle['generation_id']
    assert approve(client, cycle).status_code == 409
    assert approve(client, new).status_code == 200


def test_same_cycle_amendment_keeps_today_and_old_publication(client):
    original = ready(client)
    published = approve(client, original).json()
    choices = copy.deepcopy(published['latest_draft']['selections'])
    choices[1]['catalog_id'] = 'mobility'
    edited = client.put('/api/planning/rolling/cycles/'+published['id']+'/slots', json=dict(
        idempotency_key=str(uuid4()), version=1, expected_cycle_revision=published['revision'],
        output={'selections': choices}))
    assert edited.status_code == 200, edited.text
    candidate = edited.json()
    assert candidate['published_version'] == 1 and candidate['effective_schedule'][1]['items'][0]['catalog_id'] == 'easy_walk'
    result = approve(client, candidate)
    assert result.status_code == 200, result.text
    new = result.json()
    assert new['id'] == original['id'] and new['published_version'] == 2
    assert new['effective_schedule'][0]['assigned_plan_version'] == 1
    assert new['effective_schedule'][1]['assigned_plan_version'] == 2
    assert new['effective_schedule'][1]['items'][0]['catalog_id'] == 'mobility'
    assert new['latest_draft']['days'][0] == original['latest_draft']['days'][0]


def test_model_output_cannot_save_after_inputs_change(client):
    class Mutating(SlotDemoPlanner):
        def generate(self, context, correction=None):
            profile = client.get('/api/planning/profile').json()
            profile['available_minutes'] = [10]*7
            client.put('/api/planning/profile', json=profile)
            return super().generate(context, correction)
    client.app.state.planning.provider = Mutating()
    client.put('/api/planning/profile', json={'available_minutes': [20]*7, 'adult_confirmed': True, 'general_lifestyle_confirmed': True})
    result = create(client)
    assert result.status_code == 409, result.text
    assert client.get('/api/planning/rolling/cycles').json()[0]['version'] == 0


def test_saved_render_tampering_is_rejected(client):
    cycle = ready(client)
    with client.app.state.store.connect() as db:
        body = cycle['latest_draft'] | {'title': '伪造标题'}
        db.execute('UPDATE plan_versions SET body=? WHERE plan_id=? AND version=1', (json.dumps(body), cycle['id']))
    assert approve(client, cycle).status_code == 422


def test_nutrition_domain_ignores_activity_title_and_keeps_allergies_unknown(client):
    client.put('/api/planning/profile', json={'available_minutes': [20]*7,
        'adult_confirmed': True, 'general_lifestyle_confirmed': True})
    goal = client.post('/api/planning/rolling/goals', json={'title': '活动与走路习惯', 'primary_domain': 'nutrition'}).json()
    response = client.post('/api/planning/rolling/cycles', json=dict(goal_id=goal['id'],
        idempotency_key=str(uuid4()), start_date='2026-11-09'))
    assert response.status_code == 201, response.text
    draft = response.json()['latest_draft']
    assert draft['primary_domain'] == 'nutrition'
    assert all(d['items'][0]['kind'] in ('diet', 'rest') for d in draft['days'])
    assert all(c['catalog_id'] == 'inspect_label' for c in draft['selections'])
    assert draft['input_snapshot']['profile']['structured_constraints']['allergy_status'] == 'unknown'


def test_multiple_amendments_with_same_effective_date_use_latest_approval(client):
    current = approve(client, ready(client)).json()
    for catalog in ('mobility', 'easy_walk'):
        choices = copy.deepcopy(current['latest_draft']['selections'])
        choices[1]['catalog_id'] = catalog
        response = client.put('/api/planning/rolling/cycles/'+current['id']+'/slots', json=dict(
            idempotency_key=str(uuid4()), version=current['version'], expected_cycle_revision=current['revision'],
            output={'selections': choices}))
        assert response.status_code == 200, response.text
        response = approve(client, response.json())
        assert response.status_code == 200, response.text
        current = response.json()
    assert current['published_version'] == 3
    assert current['effective_schedule'][1]['assigned_plan_version'] == 3
    assert current['effective_schedule'][1]['items'][0]['catalog_id'] == 'easy_walk'
