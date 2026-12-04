"""Conversation proposals are not confirmed profiles or publication authority."""
from datetime import date,timedelta
import json
import re
from typing import Literal,Annotated
from uuid import UUID,uuid4,uuid5,NAMESPACE_URL
from pydantic import Field,ValidationError
from backend.models.schemas import Schema
from backend.errors import AppError
from backend.memory.service import MemoryService
from backend.planning.models import Profile,StartCycle,GenerateV22,DurationHorizon,DateHorizon,ActivityID
from backend.planning.repository import encode
from backend.planning.rich import GoalV23,template


class ProposedProfile(Schema):
    age_years: int|None=Field(default=None,ge=18,le=120)
    available_minutes: list[int]|None=Field(default=None,min_length=7,max_length=7)
    training_days: list[int]|None=Field(default=None,max_length=7,description='周期日偏移，从0开始；用户第1、3、5日对应[0,2,4]，不要填[1,3,5]。只安排有可用分钟的日子。')
    experience: Literal['beginner','regular','experienced']|None=None
    equipment_ids: list[Literal['mat','dumbbell','resistance_band','bicycle','chair','wall']]|None=Field(default=None,max_length=6)
    allergen_ids: list[Literal['peanut','milk','egg','wheat','seafood','tree_nut','soy','sesame']]|None=Field(default=None,max_length=8)
    allergy_status: Literal['known','unknown']|None=None
    dietary_ids: list[Literal['vegetarian','vegan']]|None=Field(default=None,max_length=2)
    activity_preferences: str|None=Field(default=None,max_length=300)
    diet_preferences: str|None=Field(default=None,max_length=300)
    symptom_flags: list[Literal['pain','knee_discomfort','fatigue','dizziness','other']]|None=Field(default=None,max_length=5)
    excluded_activity_ids: list[ActivityID]|None=Field(default=None,max_length=15)
    preferred_activity_ids: list[ActivityID]|None=Field(default=None,max_length=15)


class PlanProposal(Schema):
    mode: Literal['create','amend','next']|None=None
    target_plan_id: UUID|None=Field(default=None,description='仅amend/next使用已有周期plan_id。create或补齐当前对话需求必须null；不是intake_id，同一卡片通过当前conversation自动更新。')
    title: str|None=Field(default=None,min_length=2,max_length=100)
    primary_domain: Literal['activity','nutrition']|None=None
    focus: Literal['general','strength','endurance','strength_endurance','mobility','balanced_foods','varied_protein','meal_routine']|None=None
    evidence_requirement: Literal['general','research']|None=None
    research_question: str|None=Field(default=None,max_length=300)
    start_date: date|None=None
    target_horizon: Annotated[DurationHorizon|DateHorizon,Field(discriminator='kind')]|None=Field(default=None,description='仅用户明确提供的长期目标期限；本次七日计划不等于长期目标期限，未提供则null。')
    profile: ProposedProfile=Field(default_factory=ProposedProfile)


class ConfirmIntake(Schema):
    idempotency_key: UUID
    revision: int=Field(gt=0,strict=True)
    adult_confirmed: Literal[True]
    general_scope_confirmed: Literal[True]
    suitability_confirmed: bool=False
    remember_goal: bool=False
    replace_goal_memory: bool=False


class IntakeService:
    def __init__(self,planning):self.planning,self.repo,self.store=planning,planning.repo,planning.store

    def epoch(self,db):return MemoryService(self.store,self.planning.settings.synthetic).control(db)['epoch']

    def view(self,row):
        body=json.loads(row['body'])
        with self.store.connect() as db:
            epoch=self.epoch(db)
        current=self.repo.profile()
        stale=(epoch!=row['epoch'] or (current or {}).get('version',0)!=row['profile_version']) and row['status']=='proposed'
        if stale:
            return dict(id=row['id'],revision=row['revision'],status='stale',questions=['画像或记忆已更新，请重新核对需求。'],plan_id=row['plan_id'])
        active=MemoryService(self.store,self.planning.settings.synthetic).list()
        body['memory_goal_conflicts']=[{'id':m['id'],'content':m['content']} for m in active if m['slot']=='plan_preference' and m['status']=='active' and not m['expired'] and m['content']!=body.get('goal',{}).get('title')]
        return dict(id=row['id'],revision=row['revision'],status=row['status'],plan_id=row['plan_id'],**body)

    def get(self,iid):
        with self.store.connect() as db:row=db.execute('SELECT * FROM planning_intakes WHERE id=? AND user_id=1',(iid,)).fetchone()
        if not row:raise AppError(404,'INTAKE_NOT_FOUND','需求提案不存在。')
        return self.view(row)

    def context(self,cid,question='计划偏好'):
        with self.store.connect() as db:
            old=db.execute('SELECT * FROM planning_intakes WHERE conversation_id=?',(cid,)).fetchone()
        cycles=self.repo.cycles()
        from backend.planning.personalization import observations
        with self.store.connect() as db:
            db.execute('BEGIN');personal=observations(self.planning,db,self.repo.profile())
        # Status lookup must not send every historical draft, snapshot and raw
        # prompt back through the Agent's tool-result budget. Keep the confirmed
        # profile/Memory intact, plus deterministic coverage and explicit refs.
        cycle_keys=('id','goal_id','primary_domain','start_date','end_date','phase','status',
            'version','published_version','previous_plan_id','final_review_id','stale')
        cycles=[{k:cy[k] for k in cycle_keys if k in cy} for cy in cycles[-6:]]
        brief={k:personal[k] for k in ('training_reason_counts','provenance','missing_is_zero')}
        for k in ('health_7d','health_30d'):
            brief[k]={field:v for field,v in personal[k].items() if field!='days'}
        brief['nutrition_30d']={k:personal['nutrition_30d'][k] for k in ('recorded_entries','recorded_days','unrecorded_days')}
        brief['record_counts']=dict(training=personal['training_records_total'],feedback=len(personal['feedback_records']))
        brief['detail_scope']='周期仅包含状态与版本引用；逐条日志未展开，不代表不存在。需要近期统计和训练原因时调用get_health_insights，营养小计调用get_nutrition_summary。'
        calendar=None
        if cycles:
            start=date.fromisoformat(cycles[-1]['start_date'])
            calendar=dict(plan_id=cycles[-1]['id'],start_date=str(start),scope='最近建周期的日期映射；当前画像预算不改写历史已发布安排。',
                days=[dict(day_offset=i,date=str(start+timedelta(days=i)),weekday=('周一','周二','周三','周四','周五','周六','周日')[(start+timedelta(days=i)).weekday()]) for i in range(7)])
        return dict(today=str(self.store.today()),timezone=self.store.timezone,profile=self.repo.profile(),personalization=brief,
            goals=self.repo.rolling_goals()[:6],cycles=cycles,confirmed_memories=personal['confirmed_memories'],
            time_budget_semantics='available_minutes和training_days按周期开始日起的0–6日偏移，不默认周一。未确认开始日时不可换算周几。',latest_cycle_calendar=calendar,
            intake=self.view(old) if old else None,
            permissions='只能提出草稿需求；用户确认信息后调用规划；聊天没有批准或发布权限。')

    def propose(self,cid,question,data):
        if not cid:raise AppError(422,'CONVERSATION_REQUIRED','需求需绑定当前对话。')
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            from backend.tasks.context import guard
            guard(db)
            old=db.execute('SELECT * FROM planning_intakes WHERE conversation_id=?',(cid,)).fetchone()
            if old and old['status']!='proposed' and data.mode in (None,'create'):
                return self.view(old)
            profile_row=db.execute('SELECT body,version FROM health_profiles WHERE user_id=1').fetchone()
            profile=json.loads(profile_row['body']) if profile_row else {}
            previous=json.loads(old['body']) if old and old['status']=='proposed' else {}
            mode=data.mode or previous.get('mode','create')
            proposed=previous.get('profile',profile).copy()
            constraints=dict(proposed.get('structured_constraints',{}))
            patch=data.profile.model_dump(exclude_none=True)
            for key,value in patch.items():
                if key in ('equipment_ids','allergen_ids','allergy_status','dietary_ids','excluded_activity_ids','preferred_activity_ids'):
                    constraints[key]=value
                    if key=='equipment_ids':constraints['equipment_known']=True
                else:proposed[key]=value
            constraints['experience_confirmed']=bool(proposed.get('experience'))
            constraints['legacy_reviewed']=True
            proposed['structured_constraints']=constraints
            if proposed.get('available_minutes') and proposed.get('training_days') is None:
                proposed['training_days']=[i for i,n in enumerate(proposed['available_minutes']) if n>0]
            normalizations=[]
            budgets=proposed.get('available_minutes')
            days=proposed.get('training_days')
            if budgets is not None and days is not None:
                available=[i for i,n in enumerate(budgets) if n>0]
                # An exact one-based copy of all nonzero days is an indexing
                # format error, not permission to move a task or change time.
                if set(days)!=set(available) and set(days)=={i+1 for i in available}:
                    proposed['training_days']=available
                    normalizations.append('活动日已按七日可用时间明细换算；第1日从0计数，未移动日期或增加时间。')
            # Preserve explicit self-reported symptoms even if extraction omitted them.
            symptoms=set(profile.get('symptom_flags',[]))|set(proposed.get('symptom_flags',[]))
            if re.search(r'膝.{0,5}(?:不适|疼|痛)',question):symptoms.add('knee_discomfort')
            if re.search(r'(?:有|出现|感到).{0,3}(?:疼痛|眩晕)',question):symptoms.add('pain')
            proposed['symptom_flags']=sorted(symptoms)
            goal=previous.get('goal',{}) | {k:v for k,v in data.model_dump(mode='json',exclude_none=True).items() if k in ('title','primary_domain','focus','target_horizon','evidence_requirement','research_question')}
            goal.setdefault('focus','general');goal['contract_version']='planning-v2.3'
            questions=[]
            if set(constraints.get('excluded_activity_ids',[]))&set(constraints.get('preferred_activity_ids',[])):
                questions.append('同一动作同时出现在偏好和排除中，请确认哪些是当前选择。')
            if not goal.get('primary_domain'):questions.append('本次主要安排活动习惯，还是饮食习惯？')
            if not goal.get('title'):questions.append('最希望改善的具体习惯是什么？')
            if not proposed.get('available_minutes'):questions.append('七天分别有多少空闲分钟？没有空闲的天请填0；本周从哪天开始？')
            start_confirmed=data.start_date is not None or previous.get('start_date_confirmed',False)
            if proposed.get('available_minutes') and not start_confirmed:questions.append('本次七日计划具体从哪一天开始？请确认日期。')
            if not proposed.get('experience'):questions.append('你的活动经验是初学、规律活动，还是有经验？')
            if goal.get('primary_domain')=='activity' and not constraints.get('equipment_known'):questions.append('哪些器械或稳固支撑可以使用？无器械也请明确说明。')
            if goal.get('primary_domain')=='activity' and budgets is not None and (len(set(proposed.get('training_days') or []))!=len(proposed.get('training_days') or []) or any(type(i)is not int or not 0<=i<=6 or budgets[i]==0 for i in proposed.get('training_days') or [])):
                questions.append('活动日与零分钟日期冲突，请核对具体哪几日安排活动；零分钟日期不能加任务。')
            if goal.get('primary_domain')=='nutrition' and not constraints.get('allergy_status'):questions.append('有哪些已知食物过敏或饮食限制？不确定可回答未知。')
            target=str(data.target_plan_id) if data.target_plan_id else previous.get('target_plan_id')
            if mode=='create' and target:
                raise AppError(422,'INTAKE_TARGET_INVALID','补齐当前需求请使用mode=create且target_plan_id=null；当前对话会自动更新同一卡片。只有修改/接续已有周期才传plan_id，不要传需求卡片intake_id。')
            start=str(data.start_date or previous.get('start_date') or self.store.today())
            if mode!='create' and not target:questions.append('请确认要调整或接续的周期。')
            target_state=self.repo.cycle_row(db,target) if target else None
            if mode=='next' and target_state and target_state['phase']!='closed':questions.append('请先在计划中心复盘并明确结束当前周期，再接续下一周。')
            body=dict(mode=mode,target_plan_id=target,goal=goal,profile=proposed,start_date=start,start_date_confirmed=start_confirmed,
                questions=questions[:2],missing_fields_count=len(questions),
                unresolved_symptoms=sorted(symptoms),confirmation_required=True,
                normalizations=normalizations,
                target_cycle_revision=target_state['revision'] if target_state else None,
                note='模型提取的内容尚未确认为档案；医学适宜性未审核，有不适时保留人工复核。')
            from backend.observability.trace import CURRENT
            body['agent_run_id']=CURRENT.get().run_id if CURRENT.get() else previous.get('agent_run_id')
            iid=old['id'] if old else str(uuid4());revision=old['revision']+1 if old else 1;now=self.repo.stamp()
            db.execute('''INSERT INTO planning_intakes VALUES(?,1,?,?,?,?,?,'proposed',NULL,?,?)
                ON CONFLICT(conversation_id) DO UPDATE SET revision=excluded.revision,epoch=excluded.epoch,
                profile_version=excluded.profile_version,body=excluded.body,status='proposed',plan_id=NULL,updated_at=excluded.updated_at''',
                (iid,cid,revision,self.epoch(db),(profile_row['version'] if profile_row else 0),encode(body),now,now))
        return self.get(iid)

    def confirm(self,iid,data):
        from backend.planning.rolling import RollingPlanningService
        payload=data.model_dump(mode='json',exclude={'idempotency_key'})|{'intake_id':iid}
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            from backend.tasks.context import guard
            guard(db)
            row=db.execute('SELECT * FROM planning_intakes WHERE id=? AND user_id=1',(iid,)).fetchone()
            if not row:raise AppError(404,'INTAKE_NOT_FOUND','需求不存在。')
            op,old=self.repo.operation(db,'intake_confirm',data.idempotency_key,payload)
            if row['plan_id']:
                self.repo.finish_operation(db,op['id'],{'plan_id':row['plan_id']})
                return dict(plan_id=row['plan_id'],intake_id=iid)
            body=json.loads(row['body'])
            if row['revision']!=data.revision:raise AppError(409,'INTAKE_CONFLICT','请核对最新提案。')
            confirmed=body.get('confirmation_payload_hash')
            if confirmed and confirmed!=self.repo.digest(payload):raise AppError(409,'IDEMPOTENCY_CONFLICT','确认内容与已保存授权不同。')
            if not confirmed:
                current=db.execute('SELECT version FROM health_profiles WHERE user_id=1').fetchone()
                if self.epoch(db)!=row['epoch'] or (current[0] if current else 0)!=row['profile_version']:
                    raise AppError(409,'CONTEXT_CHANGED','画像或记忆已更新，请重新确认提案。')
                if body['missing_fields_count']:raise AppError(422,'PLAN_INFORMATION_REQUIRED','必要信息尚未补齐，请继续对话。')
                profile=body['profile']|dict(version=row['profile_version']+1,adult_confirmed=True,general_lifestyle_confirmed=True,
                    suitability_confirmed=data.suitability_confirmed)
                profile['structured_constraints']=profile.get('structured_constraints',{})|{'confirmed':True,'legacy_reviewed':True}
                try:
                    profile=Profile.model_validate(profile).model_dump(mode='json')
                    goal=GoalV23.model_validate(body['goal']).model_dump(mode='json')
                except ValidationError:
                    raise AppError(422,'INTAKE_VALIDATION','提案中有无效时间、领域或限制，请继续对话更正。') from None
                target=body['target_plan_id']
                if body['mode']=='amend':
                    cycle=self.repo.cycle_row(db,target)
                    rolling=RollingPlanningService(self.planning)
                    rolling.check_cycle_window(cycle)
                    if cycle['revision']!=body['target_cycle_revision']:raise AppError(409,'PLAN_VERSION_CONFLICT','周期已经改变。')
                    if cycle['primary_domain']!=goal['primary_domain']:raise AppError(422,'DOMAIN_CHANGE_REQUIRES_NEXT','跨领域目标请在下一周期明确选择。')
                    gid=db.execute('SELECT goal_id FROM plans WHERE id=?',(target,)).fetchone()[0]
                    db.execute('UPDATE goals SET body=?,version=version+1 WHERE id=?',(encode(goal),gid))
                    db.execute('UPDATE rolling_cycles SET template_id=?,revision=revision+1 WHERE plan_id=?',(template(goal),target))
                else:
                    gid=str(uuid4());db.execute('INSERT INTO goals VALUES(?,1,?,1,?)',(gid,encode(goal),self.repo.stamp()))
                db.execute('''INSERT INTO health_profiles VALUES(1,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
                    version=excluded.version,body=excluded.body,updated_at=excluded.updated_at''',(profile['version'],encode(profile),self.repo.stamp()))
                body['confirmed_goal_id']=gid
                body['confirmation_payload_hash']=self.repo.digest(payload)
                if data.remember_goal:
                    memory=MemoryService(self.store,self.planning.settings.synthetic)
                    conflict=db.execute("SELECT 1 FROM memories WHERE slot='plan_preference' AND status='active' AND content!=?",(goal['title'],)).fetchone()
                    if conflict and not data.replace_goal_memory:raise AppError(409,'MEMORY_GOAL_CONFLICT','已有不同长期目标，请明确选择是否替换记忆。')
                    memory.change(slot='plan_preference',content=goal['title'],db=db)
                db.execute("UPDATE planning_intakes SET status='confirmed',epoch=?,body=?,updated_at=? WHERE id=?",(self.epoch(db),encode(body),self.repo.stamp(),iid))
        rolling=RollingPlanningService(self.planning)
        request=uuid5(NAMESPACE_URL,iid+'/'+str(data.revision))
        from backend.observability.trace import PARENT_RUN_ID
        parent_token=PARENT_RUN_ID.set(body.get('agent_run_id'))
        try:
            if body['mode']=='amend':
                cycle=self.repo.cycle(body['target_plan_id'])
                cycle=rolling.generate(cycle['id'],GenerateV22(idempotency_key=request,base_version=cycle['version'],expected_cycle_revision=cycle['revision']))
            else:
                previous=self.repo.cycle(body['target_plan_id']) if body['mode']=='next' else None
                cycle=rolling.start(StartCycle(goal_id=body['confirmed_goal_id'],idempotency_key=request,start_date=body['start_date'],
                    previous_plan_id=previous['id'] if previous else None,confirmed_review_id=previous['final_review_id'] if previous else None))
        finally:PARENT_RUN_ID.reset(parent_token)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            from backend.tasks.context import guard
            guard(db)
            db.execute("UPDATE planning_intakes SET status='drafted',plan_id=?,updated_at=? WHERE id=?",(cycle['id'],self.repo.stamp(),iid))
            self.repo.finish_operation(db,op['id'],{'plan_id':cycle['id']})
            db.execute("UPDATE planning_operations SET state='succeeded',result_refs=? WHERE kind='intake_confirm' AND user_id=1 AND payload_hash=?",(encode({'plan_id':cycle['id']}),self.repo.digest(payload)))
        return dict(plan_id=cycle['id'],intake_id=iid,cycle=cycle)
