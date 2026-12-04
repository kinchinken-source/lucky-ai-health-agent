from uuid import UUID
from fastapi import APIRouter, Query
from backend.planning.models import Profile, Goal, ManualLog, StartPlan, EditDraft, EditSlots, Decision, Execution, ReviewInput, LiteratureQuery


def planning_router(service):
    router=APIRouter(prefix='/api/planning',tags=['planning'])

    @router.get('/catalog')
    def catalog():
        from backend.planning.catalog import CATALOG, INGREDIENTS, REASONS, VERSION
        return dict(version=VERSION,items=CATALOG,ingredients={k:v[0] for k,v in INGREDIENTS.items()},reasons=REASONS)

    @router.get('/profile')
    def profile():return service.repo.profile()

    @router.put('/profile')
    def save_profile(data:Profile):return service.repo.save_profile(data)

    @router.get('/goals')
    def goals():return service.repo.goals()

    @router.post('/goals',status_code=201)
    def create_goal(data:Goal):return service.repo.create_goal(data)

    @router.get('/logs')
    def logs():return service.repo.logs()

    @router.post('/logs')
    def log(data:ManualLog):return service.repo.log(data)

    @router.get('/evidence')
    def evidence(q:str=Query(default='',max_length=300),study_type:str|None=None,year:int|None=Query(default=None,ge=1900,le=2100)):
        return service.evidence.search(q,study_type,year) if q else service.evidence.list()

    @router.post('/literature/search')
    def literature(data:LiteratureQuery):
        # Explicit action; only general research keywords, never the user's profile.
        return service.evidence.import_search(data.query)

    @router.get('/plans')
    def plans():return service.list()

    @router.get('/skills')
    def skills():
        from backend.planning.skills import SkillRegistry
        return SkillRegistry().metadata()

    @router.post('/plans',status_code=201)
    def start(data:StartPlan):return service.start(data)

    @router.get('/plans/{plan_id}')
    def get(plan_id:UUID):return service.get(str(plan_id))

    @router.put('/plans/{plan_id}/draft')
    def edit(plan_id:UUID,data:EditDraft):return service.edit(str(plan_id),data)

    @router.put('/plans/{plan_id}/slots')
    def edit_slots(plan_id:UUID,data:EditSlots):return service.edit_slots(str(plan_id),data)

    @router.post('/plans/{plan_id}/decision')
    def decide(plan_id:UUID,data:Decision):return service.decide(str(plan_id),data)

    @router.post('/plans/{plan_id}/execution')
    def execute(plan_id:UUID,data:Execution):return service.execute(str(plan_id),data)

    @router.post('/plans/{plan_id}/review')
    def review(plan_id:UUID,data:ReviewInput):return service.review(str(plan_id),data)

    if service.settings.planning_rolling_enabled:
        router.include_router(rolling_router(service))
        if service.settings.agent_product_enabled:
            from backend.planning.product import product_router
            router.include_router(product_router(service))
    return router


def rolling_router(service):
    from backend.planning.models import GoalV22, StartCycle, GenerateV22, DecisionV22, EditSlotsV22, ExecutionV22, ReviewV22, CloseCycle, ResumeV22, LegacyBridge
    from backend.planning.rolling import RollingPlanningService
    from backend.planning.rich import GoalV23, RichOutput
    from typing import Annotated
    from pydantic import BeforeValidator, Field
    GoalRequest=Annotated[GoalV22|GoalV23,Field(discriminator='contract_version'),BeforeValidator(
        lambda v: {'contract_version':'planning-v2.2',**v} if isinstance(v,dict) else v)]
    class RichEdit(EditSlotsV22):
        output: RichOutput
    rolling = RollingPlanningService(service)
    router = APIRouter(prefix='/rolling', tags=['rolling-planning'])

    @router.get('/legacy-transition')
    def legacy_transition():return service.repo.legacy_transition()

    @router.post('/legacy-transition')
    def confirm_legacy(data:LegacyBridge):return service.repo.confirm_legacy(data)

    @router.get('/goals')
    def goals():return service.repo.rolling_goals()

    @router.post('/goals', status_code=201)
    def create_goal(data:GoalRequest):return service.repo.create_rolling_goal(data)

    @router.get('/cycles')
    def cycles():return rolling.list()

    @router.post('/cycles', status_code=201)
    def start(data:StartCycle):return rolling.start(data)

    @router.get('/cycles/{plan_id}')
    def get(plan_id:UUID):return rolling.get(str(plan_id))

    @router.post('/cycles/{plan_id}/generations')
    def generate(plan_id:UUID,data:GenerateV22):return rolling.generate(str(plan_id),data)

    @router.post('/cycles/{plan_id}/decisions')
    def decide(plan_id:UUID,data:DecisionV22):return rolling.decide(str(plan_id),data)

    @router.put('/cycles/{plan_id}/slots')
    def edit(plan_id:UUID,data:EditSlotsV22|RichEdit):return rolling.edit(str(plan_id),data)

    @router.post('/cycles/{plan_id}/executions')
    def execute(plan_id:UUID,data:ExecutionV22):return rolling.execute(str(plan_id),data)

    @router.post('/cycles/{plan_id}/reviews')
    def review(plan_id:UUID,data:ReviewV22):return rolling.review(str(plan_id),data)

    @router.post('/cycles/{plan_id}/close')
    def close(plan_id:UUID,data:CloseCycle):return rolling.close(str(plan_id),data)

    @router.post('/operations/{operation_id}/resume')
    def resume(operation_id:UUID,data:ResumeV22):return rolling.resume(str(operation_id),data)

    @router.get('/operations/{operation_id}')
    def operation(operation_id:UUID):
        from backend.errors import AppError
        with service.store.connect() as db:
            row = db.execute('SELECT * FROM planning_operations WHERE id=? AND user_id=1', (str(operation_id),)).fetchone()
        if not row:raise AppError(404, 'OPERATION_NOT_FOUND', '操作不存在。')
        import json
        return dict(id=row['id'], plan_id=row['plan_id'], kind=row['kind'], state=row['state'],
                    result_refs=json.loads(row['result_refs']), error_code=row['error_code'], revision=row['revision'],
                    calls_reserved=row['calls_reserved'],call_limit=row['call_limit'])

    return router
