from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from uuid import uuid4, UUID
import json

import pytest

from backend.database.store import Store
from backend.errors import AppError
from backend.planning.models import Goal, GoalV22, StartCycle
from backend.planning.repository import Repository
from backend.planning.rolling import window_bounds


@pytest.fixture
def repo(tmp_path):
    store = Store(tmp_path / 'cycles.db', 'Asia/Shanghai')
    store.now = lambda: datetime(2026, 11, 9, 4, tzinfo=timezone.utc)
    store.initialize()
    repo = Repository(store)
    repo.initialize(rolling=True)
    return repo


def request(repo, **changes):
    goal = repo.create_rolling_goal(GoalV22(title='饮食与活动', primary_domain='activity'))
    return StartCycle(**(dict(goal_id=goal['id'], idempotency_key=uuid4(), start_date='2026-11-09') | changes))


def test_explicit_domain_dates_and_two_kinds_of_idempotency(repo):
    data = request(repo)
    a = repo.create_cycle(data)
    assert a['end_date'] == '2026-11-15' and a['primary_domain'] == 'activity'
    assert repo.create_cycle(data)['id'] == a['id']
    assert repo.create_cycle(data.model_copy(update={'idempotency_key': uuid4()}))['id'] == a['id']
    with repo.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM rolling_cycles').fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM planning_operations').fetchone()[0] == 2
    with pytest.raises(AppError) as error:
        repo.create_cycle(data.model_copy(update={'start_date': data.start_date.replace(day=10)}))
    assert error.value.code == 'IDEMPOTENCY_CONFLICT'
    with pytest.raises(AppError):
        repo.create_cycle(data.model_copy(update={'start_date': data.start_date.replace(day=10), 'idempotency_key': uuid4()}))


def test_old_goals_keep_weeks_and_new_goals_are_separate(repo):
    old = repo.create_goal(Goal(title='历史目标', weeks=4, start_date='2026-11-09'))
    data = request(repo)
    assert repo.goals() == [old]
    assert repo.rolling_goals()[0]['primary_domain'] == 'activity'
    with pytest.raises(AppError):
        repo.create_cycle(data.model_copy(update={'goal_id': UUID(old['id'])}))


def test_successor_requires_close_and_never_forks(repo):
    data = request(repo)
    a = repo.create_cycle(data)
    review = str(uuid4())
    successor = data.model_copy(update={'idempotency_key': uuid4(), 'start_date': data.start_date.replace(day=16),
                                        'previous_plan_id': UUID(a['id']), 'confirmed_review_id': UUID(review)})
    with pytest.raises(AppError):
        repo.create_cycle(successor)
    with repo.store.connect() as db:
        db.execute('INSERT INTO weekly_reviews VALUES(?,?,?,?,NULL,?)', (review, a['id'], str(uuid4()), '{}', 'now'))
        db.execute("UPDATE rolling_cycles SET phase='closed',final_review_id=? WHERE plan_id=?", (review, a['id']))
        from backend.planning.snapshot import review_inputs
        body = {'source_manifest_digest': review_inputs(repo, db, a['id'])[1]}
        db.execute('UPDATE weekly_reviews SET body=? WHERE id=?', (json.dumps(body), review))
    b = repo.create_cycle(successor)
    assert b['previous_plan_id'] == a['id'] and b['start_date'] == '2026-11-16'
    assert repo.create_cycle(successor.model_copy(update={'idempotency_key': uuid4()}))['id'] == b['id']
    with pytest.raises(AppError):
        repo.create_cycle(request(repo, start_date='2026-11-20'))


def test_two_process_equivalent_requests_only_create_one_cycle(repo):
    data = request(repo)
    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = list(pool.map(lambda key: repo.create_cycle(data.model_copy(update={'idempotency_key': key}))['id'],
                            [uuid4(), uuid4()]))
    assert ids[0] == ids[1]


def test_dst_is_seven_dates_but_not_always_168_hours():
    start, end = window_bounds(dict(start_date='2026-03-06', end_date='2026-03-12', timezone='America/New_York'))
    assert (end - start).total_seconds() == 167 * 3600
