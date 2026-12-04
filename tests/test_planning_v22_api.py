from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.config import Settings
from backend.planning.provider import DemoPlanner
from test_backend import FakeProvider


@pytest.fixture
def client(tmp_path):
    settings = Settings(db_path=tmp_path/'rolling.db', synthetic=True, synthetic_date='2026-11-09',
                        planning_enabled=True, planning_demo=True, planning_rolling_enabled=True)
    with TestClient(create_app(settings, FakeProvider()), raise_server_exceptions=False) as client:
        yield client


def create(client, **changes):
    goal = client.post('/api/planning/rolling/goals', json={'title': '饮食与活动', 'primary_domain': 'activity'}).json()
    data = dict(goal_id=goal['id'], start_date='2026-11-09', idempotency_key=str(uuid4())) | changes
    return client.post('/api/planning/rolling/cycles', json=data)


def test_new_api_and_old_lists_do_not_mix_contracts(client):
    result = create(client)
    assert result.status_code == 201, result.text
    cycle = result.json()
    assert cycle['start_date'] == '2026-11-09' and cycle['end_date'] == '2026-11-15'
    assert client.get('/api/planning/rolling/cycles').json()[0]['id'] == cycle['id']
    assert client.get('/api/planning/plans').json() == []
    assert client.get('/api/planning/goals').json() == []
    assert client.get('/api/planning/plans/' + cycle['id']).status_code == 422


def test_migrated_db_still_runs_legacy_generation_edit_and_approval(client):
    from test_planning_workflow import prepare, start, approve
    client.app.state.planning.provider = DemoPlanner()
    plan = start(client, prepare(client))
    assert len(plan['draft']['weekly_outline']) == 4
    assert approve(client, plan).status_code == 200
    assert client.get('/api/planning/plans/' + plan['id']).json()['status'] == 'published'
    assert create(client).status_code == 409  # Do not guess that legacy publication ended.


def test_rolling_contract_requires_primary_domain(client):
    assert client.post('/api/planning/rolling/goals', json={'title': '混合目标'}).status_code == 422
