from fastapi import APIRouter, Query
from backend.models.schemas import (Scope, GameSummary, Progression, DailyTask, Achievement,
    LedgerEntry, AppearanceInput, GoalsInput, RestInput, DemoInput)
from backend.services.game import GameService


def game_router(store):
    router = APIRouter(prefix='/api')

    @router.get('/game/summary', response_model=GameSummary)
    def summary(scope: Scope = 'real'):
        return GameService(store).summary(scope)

    @router.get('/pets/progression', response_model=Progression)
    def progression(scope: Scope = 'real'):
        return GameService(store).summary(scope)['progression']

    @router.get('/tasks/daily', response_model=list[DailyTask])
    def tasks(scope: Scope = 'real'):
        return GameService(store).summary(scope)['tasks']

    @router.get('/achievements', response_model=list[Achievement])
    def achievements(scope: Scope = 'real'):
        return GameService(store).summary(scope)['achievements']

    @router.get('/coins/ledger', response_model=list[LedgerEntry])
    def ledger(scope: Scope = 'real', before_id: int | None = Query(None, gt=0), limit: int = Query(50, ge=1, le=100)):
        with store.connect() as db:
            return [dict(r) for r in db.execute('''SELECT id,event_type,reference_id,period,amount*direction AS amount,balance_after,created_at
                FROM coin_ledger WHERE scope=? AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT ?''',
                (scope,before_id,before_id,limit))]

    @router.post('/game/check-in', response_model=GameSummary)
    def check_in(scope: Scope = 'real'):
        return GameService(store).act('check_in',scope)

    @router.post('/pets/interact', response_model=GameSummary)
    def interact(scope: Scope = 'real'):
        return GameService(store).act('interact',scope)

    @router.patch('/pets/appearance', response_model=GameSummary)
    def appearance(data: AppearanceInput, scope: Scope = 'real'):
        return GameService(store).act('appearance',scope,data)

    @router.patch('/settings/goals', response_model=GameSummary)
    def goals(data: GoalsInput, scope: Scope = 'real'):
        return GameService(store).act('goals',scope,data)

    @router.patch('/settings/rest-day', response_model=GameSummary)
    def rest(data: RestInput, scope: Scope = 'real'):
        return GameService(store).act('rest',scope,data)

    @router.post('/tasks/{task_id}/claim', response_model=GameSummary)
    def claim(task_id: str, scope: Scope = 'real'):
        return GameService(store).act('claim',scope,task_id)

    @router.post('/game/demo/reset', response_model=GameSummary)
    def demo(data: DemoInput):
        return GameService(store).reset_demo(data)

    return router
