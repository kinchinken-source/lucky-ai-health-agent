from datetime import date
from uuid import uuid4

import pytest
from pydantic import ValidationError

from backend.planning.models import (
    CycleWindow, ExecutionV22, Goal, GoalV22, StartCycle,
)


@pytest.mark.parametrize('start,end', [
    ('2028-02-27', '2028-03-04'), ('2026-12-29', '2027-01-04'),
    ('2026-03-06', '2026-03-12'),
])
def test_window_uses_calendar_dates(start, end):
    window = CycleWindow(start_date=start, end_date=end, timezone='America/New_York')
    assert (window.end_date - window.start_date).days == 6


@pytest.mark.parametrize('changes', [
    {'end_date': '2026-11-16'}, {'plan_window': 14}, {'timezone': 'invented/zone'},
])
def test_invalid_windows_rejected(changes):
    with pytest.raises(ValidationError):
        CycleWindow(**({'start_date': '2026-11-09', 'end_date': '2026-11-15'} | changes))


def test_explicit_domain_and_independent_horizon():
    goal = GoalV22(title='饮食与活动', primary_domain='activity', target_horizon={
        'kind': 'duration', 'weeks': 12, 'anchor_date': '2026-11-09',
    })
    assert goal.primary_domain == 'activity' and goal.target_horizon.weeks == 12
    for values in ({'title': '饮食习惯'}, {'title': '目标', 'primary_domain': 'mixed'},
                   {'title': '目标', 'primary_domain': 'nutrition', 'weeks': 2}):
        with pytest.raises(ValidationError):
            GoalV22(**values)
    assert Goal(title='旧目标', weeks=4, start_date='2026-11-09').weeks == 4


def test_predecessor_requires_review_reference():
    values = dict(goal_id=uuid4(), idempotency_key=uuid4(), start_date=date(2026, 11, 9))
    assert StartCycle(**values).plan_window == 7
    with pytest.raises(ValidationError):
        StartCycle(**values, previous_plan_id=uuid4())
    with pytest.raises(ValidationError):
        StartCycle(**values, timezone='../invalid')


def test_missing_execution_is_not_zero_or_skipped():
    values = dict(idempotency_key=uuid4(), slot_id='2026-11-09:main', assigned_plan_version=1)
    record = ExecutionV22(**values, status='not_recorded')
    assert record.actual_minutes is None and record.difficulty is None
    for changes in ({'status': 'not_recorded', 'actual_minutes': 0},
                    {'status': 'skipped', 'actual_minutes': 12},
                    {'status': 'skipped', 'difficulty': 'easy'},
                    {'status': 'completed', 'actual_minutes': True},
                    {'status': 'completed', 'source': 'llm'}):
        with pytest.raises(ValidationError):
            ExecutionV22(**values, **changes)
    assert ExecutionV22(**values, status='completed').actual_minutes is None
