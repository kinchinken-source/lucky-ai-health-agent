"""Product endpoints mounted behind the V2.3 opt-in flag."""
from datetime import date,timedelta
from uuid import UUID
from fastapi import APIRouter,Query
from backend.planning.nutrition import NutritionService,MealInput,LabelInput
from backend.planning.intake import IntakeService,ConfirmIntake
from backend.planning.agent_tools import ResearchArguments
from backend.planning.models import ManualLog
from backend.errors import AppError


def product_router(planning):
    router=APIRouter(prefix='/product',tags=['agent-product'])
    nutrition=NutritionService(planning)
    intake=IntakeService(planning)

    @router.get('/intakes/{intake_id}')
    def get_intake(intake_id:UUID):return intake.get(str(intake_id))

    @router.post('/intakes/{intake_id}/confirm')
    def confirm_intake(intake_id:UUID,data:ConfirmIntake):return intake.confirm(str(intake_id),data)

    @router.get('/catalog')
    def catalog():
        from backend.planning.rich import CATALOG
        return dict(version='lucky-2.3',items=CATALOG,foods=nutrition.foods(),
            scope='一般习惯候选；来源核对不代表个体健康适宜性审核。')

    @router.get('/foods')
    def foods(q:str=Query(default='',max_length=100)):return nutrition.foods(q)

    @router.post('/training-logs')
    def training_log(data:ManualLog):
        if data.kind!='training' or data.date>planning.store.today():
            raise AppError(422,'FUTURE_DATE','训练日志需为已发生日期的训练记录。')
        return planning.repo.log(data)

    @router.post('/research')
    def research(data:ResearchArguments):return planning.evidence.research(data.query,data.source,data.obtain_open_fulltext)

    from backend.rag.support import EvidenceClaim,evaluate_claim
    @router.post('/evidence/check')
    def check_evidence(data:EvidenceClaim):
        return evaluate_claim(data,planning.evidence.list(),planning.repo.profile() or {})

    @router.post('/meals')
    def record(data:MealInput):return nutrition.record(data)

    @router.get('/meals')
    def meals(start:date|None=None,end:date|None=None):return nutrition.entries(start,end)

    @router.get('/meals/{record_id}/history')
    def meal_history(record_id:UUID):return nutrition.history(str(record_id))

    @router.get('/nutrition-summary')
    def summary(start:date|None=None,end:date|None=None):
        end=end or planning.store.today()
        return nutrition.summary(start or end-timedelta(days=6),end)

    @router.post('/label-check')
    def label(data:LabelInput):return nutrition.label_check(data)

    @router.get('/progress')
    def progress():
        from backend.planning.rolling import RollingPlanningService,effective_phase
        from backend.planning.snapshot import review_inputs
        rolling=RollingPlanningService(planning);periods=[]
        with planning.store.connect() as db:
            for cycle in planning.repo.cycles()[-52:]:
                plan=planning.row(db,cycle['id'])
                if plan['published_version'] is None:continue
                facts,_=review_inputs(rolling,db,cycle['id'])
                periods.append(dict(plan_id=cycle['id'],start_date=cycle['start_date'],end_date=cycle['end_date'],
                    phase=effective_phase(cycle,planning.store.now()),published_version=plan['published_version'],
                    summary=rolling.summary(db,cycle['id'],facts)))
        return dict(goals=planning.repo.rolling_goals()[:10],periods=periods,
            health=planning.store.summary(),scientific_review='pending',
            note='展示记录覆盖和已知变化；未记录保持未知，不用于自动提高计划强度。')

    @router.get('/analysis')
    def analysis():
        from backend.planning.personalization import observations
        with planning.store.connect() as db:
            db.execute('BEGIN')
            row=db.execute('SELECT body FROM health_profiles WHERE user_id=1').fetchone()
            import json
            value=observations(planning,db,json.loads(row[0]) if row else None)
        return value

    return router
