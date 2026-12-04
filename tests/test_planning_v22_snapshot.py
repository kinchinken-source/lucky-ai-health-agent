from datetime import timedelta

import pytest

from backend.errors import AppError
from backend.planning.rolling import RollingPlanningService
from backend.planning.snapshot import capture_manifest, check_manifest
from test_planning_v22_api import client, create


def setup(client):
    assert client.put('/api/planning/profile', json={
        'available_minutes': [20]*7, 'adult_confirmed': True, 'general_lifestyle_confirmed': True,
    }).status_code == 200
    pid = create(client).json()['id']
    return RollingPlanningService(client.app.state.planning), pid


def test_same_snapshot_and_unknown_health(client):
    service, pid = setup(client)
    with service.store.connect() as db:
        db.execute('BEGIN')
        manifest, digest, context = capture_manifest(service, db, pid)
        assert capture_manifest(service, db, pid)[1] == digest
        assert manifest['health']['metrics']['steps']['mean'] is None
        assert manifest['health']['metrics']['steps']['observed_days'] == 0
        assert context['goal']['primary_domain'] == 'activity'
        assert manifest['memory_epoch'] == 0


@pytest.mark.parametrize('change', ['health', 'profile', 'memory', 'date'])
def test_dependency_or_freshness_change_invalidates_snapshot(client, change):
    service, pid = setup(client)
    with service.store.connect() as db:
        manifest, _, _ = capture_manifest(service, db, pid)
    if change == 'health':
        assert client.post('/api/health/daily', json={'date': '2026-11-08', 'steps': 42}).status_code == 200
    elif change == 'profile':
        profile = client.get('/api/planning/profile').json()
        profile['available_minutes'] = [10]*7
        assert client.put('/api/planning/profile', json=profile).status_code == 200
    elif change == 'memory':
        assert client.post('/api/memories', json={'slot': 'plan_preference', 'content': '喜欢散步'}).status_code == 201
    else:
        now = service.store.now()
        service.store.now = lambda: now + timedelta(days=1)
    with service.store.connect() as db, pytest.raises(AppError) as error:
        check_manifest(service, db, pid, manifest)
    assert error.value.code == 'PLAN_STALE'
