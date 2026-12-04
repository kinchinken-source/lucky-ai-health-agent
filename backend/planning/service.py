import hashlib
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from backend.errors import AppError
from backend.memory.service import MemoryService
from backend.observability.trace import RunTrace, JsonlSink, CURRENT, span
from backend.planning.repository import Repository, encode
from backend.planning.models import Draft, Goal, StartPlan
from backend.planning.evidence import EvidenceService
from backend.planning.workflow import compile_workflow
from backend.planning.contract import ContractError, parse, validate, skeleton
from backend.planning.slot_service import SlotPlanningMixin


class PlanningService(SlotPlanningMixin):
    def __init__(self, store, settings, provider):
        self.store,self.settings,self.provider=store,settings,provider
        self.repo=Repository(store);self.evidence=EvidenceService(self.repo)
        if getattr(provider,'synthetic',False) and not settings.synthetic:
            raise ValueError('Demo planner requires a synthetic database')
        self.checkpoint_path=store.path.with_suffix('.checkpoints.sqlite')
        self.sink=JsonlSink(store.path.with_suffix('.planning.trace.jsonl'))

    def initialize(self):
        self.repo.initialize(rolling=self.settings.planning_rolling_enabled,product=self.settings.agent_product_enabled);self.evidence.initialize()
        if self.settings.agent_product_enabled:
            from backend.planning.nutrition import NutritionService
            NutritionService(self).initialize()
        os.chmod(self.store.path,0o600)

    def node(self,name,fn):
        def run(state):
            with span('plan_'+name):return fn(state)
        return run

    @contextmanager
    def graph(self, workflow_service=None):
        with SqliteSaver.from_conn_string(str(self.checkpoint_path)) as saver:
            saver.setup()
            os.chmod(self.checkpoint_path,0o600)
            yield compile_workflow(workflow_service or self,saver)

    @contextmanager
    def lease(self,pid):
        owner=str(uuid4());now=time.time()
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM workflow_leases WHERE expires_at<?',(now,))
            if db.execute('SELECT 1 FROM workflow_leases WHERE plan_id=?',(pid,)).fetchone():
                raise AppError(409,'PLAN_BUSY','计划处理中，请稍后重试。')
            db.execute('INSERT INTO workflow_leases VALUES(?,?,?)',(pid,owner,now+180))
        try:yield owner
        finally:
            with self.store.connect() as db:db.execute('DELETE FROM workflow_leases WHERE plan_id=? AND owner=?',(pid,owner))

    def snapshot(self,db,gid):
        goal=db.execute('SELECT body,version FROM goals WHERE id=?',(gid,)).fetchone()
        profile=db.execute('SELECT body,version FROM health_profiles WHERE user_id=1').fetchone()
        if not goal or not profile:
            raise AppError(422,'PLAN_INFORMATION_REQUIRED','请先填写画像和目标。')
        epoch=MemoryService(self.store,self.settings.synthetic).control(db)['epoch']
        data={'goal':dict(goal),'profile':dict(profile),'epoch':epoch,
              'health':[tuple(r) for r in db.execute('SELECT date,steps,active_kcal,sleep_hours FROM daily_health WHERE user_id=1 AND is_demo=0 ORDER BY date')],
              'logs':[tuple(r) for r in db.execute('SELECT id,version FROM habit_logs ORDER BY id')],
              'evidence':[tuple(r) for r in db.execute('SELECT id,version,body FROM evidence_references ORDER BY id')]}
        return hashlib.sha256(encode(data).encode()).hexdigest(),epoch

    def row(self,db,pid):
        row=db.execute('SELECT * FROM plans WHERE id=?',(pid,)).fetchone()
        if not row:raise AppError(404,'PLAN_NOT_FOUND','计划不存在。')
        return dict(row)

    def check_current(self,pid,db=None):
        if db is None:
            with self.store.connect() as conn:return self.check_current(pid,conn)
        row=self.row(db,pid)
        digest,epoch=self.snapshot(db,row['goal_id'])
        if digest!=row['snapshot'] or epoch!=row['epoch']:
            raise AppError(409,'PLAN_STALE','资料、健康记录或记忆已改变，请基于最新数据重新生成草稿。')
        return row

    def start(self,data,parent_id=None):
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT id,goal_id FROM plans WHERE request_key=?',(str(data.idempotency_key),)).fetchone()
            if old:
                if old['goal_id']!=str(data.goal_id):raise AppError(409,'IDEMPOTENCY_CONFLICT','此编号已用于其他目标。')
                pid=old['id']
            else:
                self.repo.guard_legacy(db, new_publication=True)
                goal_row = db.execute('SELECT body FROM goals WHERE id=?', (str(data.goal_id),)).fetchone()
                if goal_row and json.loads(goal_row[0]).get('contract_version') in ('planning-v2.2','planning-v2.3'):
                    raise AppError(422, 'PLAN_CONTRACT_VERSION', '滚动目标请使用 rolling 接口。')
                snapshot,epoch=self.snapshot(db,str(data.goal_id));pid=str(uuid4())
                profile=json.loads(db.execute('SELECT body FROM health_profiles WHERE user_id=1').fetchone()[0])
                if not profile['adult_confirmed'] or not profile['general_lifestyle_confirmed']:
                    raise AppError(422,'PLAN_REQUIRES_REVIEW','自动规划仅支持已确认适用的一般成年人；其他情况请寻求专业指导。')
                db.execute('INSERT INTO plans VALUES(?,?,?,\'running\',0,?,?,NULL,?,?,NULL)',
                           (pid,str(data.goal_id),str(data.idempotency_key),snapshot,epoch,parent_id,self.repo.stamp()))
        if not old:self.run(pid,{'plan_id':pid})
        return self.get(pid)

    def run(self,pid,value):
        trace=RunTrace(self.sink,self.settings.synthetic);token=CURRENT.set(trace)
        action='approve' if isinstance(value,Command) else 'resume' if value is None else 'start'
        outcome='failed';code=None
        try:
            with self.store.connect() as db:
                db.execute('INSERT INTO plan_runs(run_id,plan_id,action,status,started_at) VALUES(?,?,?,?,?)',
                           (trace.run_id,pid,action,'running',self.repo.stamp()))
            trace.emit('plan_control','decision',plan_action=action)
            with self.lease(pid),self.graph() as graph:
                if value is None:
                    with self.store.connect() as db:
                        self.check_current(pid,db)
                        db.execute("UPDATE plans SET status=CASE WHEN version>0 THEN 'awaiting_approval' ELSE 'running' END,error_code=NULL WHERE id=? AND status IN ('failed','needs_information')",(pid,))
                config={'configurable':{'thread_id':pid},'recursion_limit':12}
                if value is None and not graph.get_state(config).values:value={'plan_id':pid}
                graph.invoke(value,config)
            with self.store.connect() as db:outcome=self.row(db,pid)['status']
            trace.emit('plan_control','result',plan_status=outcome)
            trace.finish(200)
        except BaseException as exc:
            # GraphInterrupt is handled by invoke; never catch it inside the approval node.
            code=exc.code if isinstance(exc,AppError) else 'PLAN_FAILED'
            if code=='PLAN_BUSY':
                trace.finish(409,exc)
                raise
            with self.store.connect() as db:
                db.execute("UPDATE plans SET status=CASE WHEN status='published' THEN status ELSE ? END,error_code=? WHERE id=?",('needs_information' if code=='PLAN_EVIDENCE_REQUIRED' else 'failed',code,pid))
            trace.finish(exc.status if isinstance(exc,AppError) else 500,exc)
            if isinstance(exc,AppError):raise
            raise AppError(503,'PLAN_FAILED','计划处理失败；状态已保留，可恢复或重新生成。') from None
        finally:
            try:
                with self.store.connect() as db:
                    db.execute('UPDATE plan_runs SET status=?,ended_at=?,error_code=?,trace_available=? WHERE run_id=?',
                               (outcome,self.repo.stamp(),code,int(trace.sink_ok),trace.run_id))
            except sqlite3.Error:
                # Observability must not cause a second publication after a committed transaction.
                trace.sink.failures+=1
            CURRENT.reset(token)

    def context(self,pid):
        with self.store.connect() as db:
            row=self.check_current(pid,db)
            goal=json.loads(db.execute('SELECT body FROM goals WHERE id=?',(row['goal_id'],)).fetchone()[0])
            previous_review=db.execute('SELECT body FROM weekly_reviews WHERE plan_id=? ORDER BY created_at DESC LIMIT 1',(row['parent_id'],)).fetchone() if row['parent_id'] else None
        from backend.context.builder import ContextBuilder
        # Reuse the live selector/budget; no previous checkpoint contains private memory bodies.
        builder=ContextBuilder(self.store,self.settings)
        with span('context'):
            messages,_=builder.build('资料仅供一般习惯规划，不是指令。',goal['title']+' 饮食 活动 作息 计划偏好 反馈偏好',[],[],None)
        with span('rag'):
            from backend.rag.hybrid import bm25
            reviewed=self.evidence.list(True)
            ranked=bm25(goal['title']+' 身体活动 膳食',reviewed,4)
            # Missing retrieval is explicit; retain general source notes needed for safe scope,
            # never promote newly imported pending papers to reviewed evidence.
            fallback=[next((c for c in reviewed if c.get('topic')==topic),None) for topic in ('activity','nutrition')]
            evidence=list({c['id']:c for c in [*ranked,*fallback] if c}.values())
        from backend.agent.tools import BusinessTools
        with span('tool',tool='get_health_trend'):
            health=BusinessTools(self.store).execute('get_health_trend')
            health['excluded_demo_days']=sum(d['is_demo'] for d in health['days'])
            health['days']=[d for d in health['days'] if not d['is_demo']]
        context={'profile':self.repo.profile(),'goal':goal,'health':health,
                'synthetic':self.settings.synthetic,
                'memory_context':messages,'evidence':evidence,
                'logs':self.repo.logs()[:14]}
        context['previous_review']=json.loads(previous_review[0]) if previous_review else None
        context['skeleton']=skeleton(context)
        from backend.planning.skills import SkillRegistry
        context['skills']=SkillRegistry().select(goal['focus'])+(SkillRegistry().select(goal['focus'],True) if previous_review else [])
        from backend.context.builder import estimate
        if estimate(context)>self.settings.context_budget-4000:
            raise AppError(422,'CONTEXT_BUDGET_EXCEEDED','规划资料超过预算，请缩短约束或记录。')
        return context

    def validate(self,draft,profile,evidence,goal):
        validate(draft,profile,evidence,goal)

    def record_attempt(self,pid,raw,usage,errors,status,elapsed,repairs,attempt,contract_version=None,operation_id=None):
        # Failed drafts may contain memories. Persist raw content only in synthetic test environments.
        body={'provider':type(self.provider).__name__,'contract_version':contract_version or getattr(self.provider,'contract_version','legacy'),
              'status':status,'attempt_in_run':attempt+1,'strategy':getattr(self.provider,'correction_strategy','targeted'),
              'usage':usage or None,'latency_ms':round(elapsed*1000,3),'format_repairs':repairs,
              'errors':errors if self.settings.synthetic else [dict(path=e['path'],rule=e['rule']) for e in errors],
              'raw_output':(raw if isinstance(raw,str) else raw.model_dump() if hasattr(raw,'model_dump') else raw) if self.settings.synthetic else None}
        local=status=='local_blocked'
        body['request_boundary']='local' if local else 'demo' if self.provider.synthetic else 'provider_attempt'
        # A timeout/connection error cannot prove the server received the request.
        body['http_sent']=False if local or self.provider.synthetic else (None if status=='provider_failed' and not usage else True)
        if operation_id is not None:body['operation_id'] = operation_id
        with self.store.connect() as db:
            db.execute('INSERT INTO plan_attempts(plan_id,body,created_at) VALUES(?,?,?)',(pid,encode(body),self.repo.stamp()))

    def generate(self,pid):
        with self.store.connect() as db:
            row=self.check_current(pid,db)
            if row['version']>0:return
        if getattr(self.provider,'contract_version',None)=='planning-v2.1':
            return self.generate_slots(pid)
        ctx=self.context(pid);last=None
        topics={e.get('topic') for e in ctx['evidence']}
        required={'nutrition' if i['kind']=='diet' else 'activity' for d in ctx['skeleton'] for i in d['items']}
        if not required<=topics:
            raise AppError(422,'PLAN_EVIDENCE_REQUIRED','可靠资料不足；请补充并审核相关来源后重新生成，未调用模型。')
        for attempt in range(2):
            started=time.perf_counter();raw=None;usage=None;repairs=[]
            with span('llm',provider_real=not self.provider.synthetic):
                try:raw,usage=self.provider.generate(ctx,last)
                except BaseException as exc:
                    usage=getattr(exc,'usage',None)
                    if CURRENT.get():CURRENT.get().usage(usage,not self.provider.synthetic)
                    self.record_attempt(pid,getattr(exc,'raw_output',None),usage,[dict(path='$',rule=getattr(exc,'code','provider'),expected='complete response',actual='failed')],
                                        'provider_failed',time.perf_counter()-started,[],attempt)
                    raise
                if CURRENT.get():CURRENT.get().usage(usage,not self.provider.synthetic)
            try:
                draft,repairs=parse(raw)
                strict=bool(getattr(self.provider,'contract_version',None))
                validate(draft,ctx['profile'],ctx['evidence'],ctx['goal'],ctx['skeleton'] if strict else None,strict)
            except ContractError as exc:
                self.record_attempt(pid,raw,usage,exc.errors,'rejected',time.perf_counter()-started,repairs,attempt)
                last={'strategy':getattr(self.provider,'correction_strategy','targeted'),'errors':exc.errors,
                      'instruction':'逐条修正，保留合规内容，输出完整草稿。不得改变骨架或删除错误项。'}
                if last['strategy']=='targeted':
                    last['previous_draft']=raw if isinstance(raw,str) else raw.model_dump() if hasattr(raw,'model_dump') else raw
                if attempt:raise AppError(422,'PLAN_VALIDATION','草稿仍未满足约束，已停止修正。可查看校验详情，调整目标后显式重试。') from None
            else:
                self.record_attempt(pid,raw,usage,[],'accepted',time.perf_counter()-started,repairs,attempt)
                break
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');self.check_current(pid,db)
            db.execute('INSERT OR IGNORE INTO plan_versions VALUES(?,1,?,?,?)',(pid,encode(draft.model_dump()),'',self.repo.stamp()))
            db.execute("UPDATE plans SET version=1,status='awaiting_approval',error_code=NULL WHERE id=? AND version=0",(pid,))

    def validate_saved(self,pid):
        ctx=self.context(pid)
        with self.store.connect() as db:
            row=self.row(db,pid)
            draft=Draft.model_validate_json(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?',(pid,row['version'])).fetchone()[0])
        if draft.contract_version=='planning-v2.1':return self.check_slot_draft(draft,ctx)
        validate(draft,ctx['profile'],ctx['evidence'],ctx['goal'],require_principle=self.get(pid)['generation_provider']=='DeepSeekPlanner')

    def get(self,pid):
        with self.store.connect() as db:
            self.repo.guard_legacy(db, pid)
            row=self.row(db,pid)
            stale=False
            try:self.check_current(pid,db)
            except AppError:stale=True
            # Never expose an old unapproved draft after a privacy/context change.
            versions=[dict(r) for r in db.execute('SELECT version,body,feedback,created_at FROM plan_versions WHERE plan_id=? ORDER BY version',(pid,))]
            for version in versions:version['draft']=json.loads(version.pop('body')) if not stale or row['status']=='published' else None
            row['versions']=versions;row['stale']=stale
            row['goal']=json.loads(db.execute('SELECT body FROM goals WHERE id=?',(row['goal_id'],)).fetchone()[0])
            row['draft']=versions[-1]['draft'] if versions else None
            row['execution']=[json.loads(r[0]) for r in db.execute('SELECT body FROM execution_logs WHERE plan_id=? ORDER BY id DESC',(pid,))]
            row['reviews']=[json.loads(r[0]) for r in db.execute('SELECT body FROM weekly_reviews WHERE plan_id=?',(pid,))]
            row['runs']=[dict(r) for r in db.execute('SELECT run_id,action,status,started_at,ended_at,error_code,trace_available FROM plan_runs WHERE plan_id=? ORDER BY started_at',(pid,))]
            row['attempts']=[json.loads(r[0]) for r in db.execute('SELECT body FROM plan_attempts WHERE plan_id=? ORDER BY id',(pid,))]
            row['generation_provider']=next((a['provider'] for a in reversed(row['attempts']) if a['status'] in ('accepted','review_required')),'unknown')
            row.pop('snapshot');row.pop('epoch')
        row['synthetic']=self.settings.synthetic
        return row

    def list(self):
        with self.store.connect() as db:
            sql = 'SELECT id FROM plans'
            if self.repo.rolling_enabled(db):
                sql += ' WHERE id NOT IN (SELECT plan_id FROM rolling_cycles)'
            ids=[r[0] for r in db.execute(sql + ' ORDER BY created_at DESC')]
        return [self.get(pid) for pid in ids]

    def edit(self,pid,data):
        ctx=self.context(pid)
        current=self.get(pid)
        if data.draft.contract_version or (current['draft'] or {}).get('contract_version'):
            raise AppError(422,'PLAN_CONTRACT_VERSION','结构化计划请通过槽位接口编辑，不允许改写生成的时间和标题。')
        try:validate(data.draft,ctx['profile'],ctx['evidence'],ctx['goal'],require_principle=self.get(pid)['generation_provider']=='DeepSeekPlanner')
        except ValueError:raise AppError(422,'PLAN_VALIDATION','草稿不符合时间、休息或证据约束，请修改后保存。') from None
        with self.lease(pid),self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');row=self.check_current(pid,db)
            if row['status'] not in ('awaiting_approval','paused') or row['version']!=data.version:
                raise AppError(409,'PLAN_VERSION_CONFLICT','草稿状态或版本已改变。')
            for day in data.draft.days:
                for item in day.items:item.support='needs_review'
            version=data.version+1
            db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)',(pid,version,encode(data.draft.model_dump()),data.feedback,self.repo.stamp()))
            db.execute('UPDATE plans SET version=? WHERE id=?',(version,pid))
        return self.get(pid)

    def decide(self,pid,data):
        with self.store.connect() as db:
            self.repo.guard_legacy(db, pid)
            row=self.row(db,pid)
            old=db.execute('SELECT * FROM plan_approvals WHERE id=?',(str(data.idempotency_key),)).fetchone()
            if old:
                if (old['plan_id'],old['version'],old['action'])!=(pid,data.version,data.action):
                    raise AppError(409,'IDEMPOTENCY_CONFLICT','审批编号与原请求不一致。')
                return self.get(pid)
            if data.action == 'approve':
                self.repo.guard_legacy(db, new_publication=True)
            if row['version']!=data.version:raise AppError(409,'PLAN_VERSION_CONFLICT','请审阅最新版本。')
            if row['status'] in ('published','cancelled','rejected'):
                raise AppError(409,'PLAN_TERMINAL','计划已结束审批，不能重复变更。')
        if data.action in ('cancel','reject','pause'):
            with self.lease(pid),self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                current=self.row(db,pid)
                if current['version']!=data.version or current['status'] in ('published','cancelled','rejected'):
                    raise AppError(409,'PLAN_VERSION_CONFLICT','状态已改变。')
                status={'cancel':'cancelled','reject':'rejected','pause':'paused'}[data.action]
                db.execute('UPDATE plans SET status=? WHERE id=?',(status,pid))
                db.execute('INSERT INTO plan_approvals(id,plan_id,version,action,created_at) VALUES(?,?,?,?,?)',(str(data.idempotency_key),pid,data.version,data.action,self.repo.stamp()))
            trace=RunTrace(self.sink,self.settings.synthetic)
            trace.emit('plan_control','decision',plan_action=data.action,plan_status=status)
            trace.persisted=True;trace.finish(200)
            with self.store.connect() as db:
                db.execute('INSERT INTO plan_runs VALUES(?,?,?,?,?,?,NULL,?)',(trace.run_id,pid,data.action,status,self.repo.stamp(),self.repo.stamp(),int(trace.sink_ok)))
        elif data.action=='resume':
            self.check_current(pid)
            if row['status'] in ('failed','running','needs_information'):self.run(pid,None)
            elif row['status']=='paused':
                current=self.get(pid);resume_status='awaiting_approval'
                if (current['draft'] or {}).get('contract_version')=='planning-v2.1':
                    resume_status=self.check_slot_draft(Draft.model_validate(current['draft']),self.context(pid))['status']
                with self.lease(pid),self.store.connect() as db:
                    db.execute("UPDATE plans SET status=?,error_code=NULL WHERE id=? AND status='paused' AND version=?",(resume_status,pid,data.version))
        else:
            current=self.get(pid)
            if (current['draft'] or {}).get('contract_version')=='planning-v2.1':
                self.check_slot_draft(Draft.model_validate(current['draft']),self.context(pid),approval=True)
            if row['status']!='awaiting_approval' or not data.evidence_reviewed:
                raise AppError(422,'PLAN_REVIEW_REQUIRED','请审阅约束和逐项证据，并勾选确认。')
            self.check_current(pid)
            self.run(pid,Command(resume=data.model_dump(mode='json')))
        return self.get(pid)

    def publish(self,pid,version,key):
        current=self.get(pid)
        if (current['draft'] or {}).get('contract_version')=='planning-v2.1':
            self.check_slot_draft(Draft.model_validate(current['draft']),self.context(pid),approval=True)
        with span('persistence',operation='plan_publish'),self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');row=self.row(db,pid)
            existing=db.execute('SELECT * FROM plan_approvals WHERE id=?',(key,)).fetchone()
            if existing:
                if (existing['plan_id'],existing['version'],existing['action'])!=(pid,version,'approve'):
                    raise AppError(409,'IDEMPOTENCY_CONFLICT','审批编号冲突。')
                return
            self.check_current(pid,db)
            if row['version']!=version or row['status']!='awaiting_approval':raise AppError(409,'PLAN_VERSION_CONFLICT','过期审批已拒绝。')
            self.repo.guard_legacy(db, pid, new_publication=True)
            db.execute('INSERT INTO plan_approvals(id,plan_id,version,action,created_at) VALUES(?,?,?,?,?)',(key,pid,version,'approve',self.repo.stamp()))
            db.execute("UPDATE plans SET status='published',published_version=?,error_code=NULL WHERE id=?",(version,pid))
        if CURRENT.get():CURRENT.get().persisted=True

    def execute(self,pid,data):
        with self.store.connect() as db:
            self.repo.guard_legacy(db, pid)
            db.execute('BEGIN IMMEDIATE');row=self.row(db,pid)
            if row['status']!='published':raise AppError(409,'PLAN_NOT_PUBLISHED','只有已批准计划可记录执行。')
            version=db.execute('SELECT COALESCE(MAX(version),0) FROM execution_logs WHERE plan_id=? AND day=?',(pid,data.day)).fetchone()[0]
            if version!=data.version:raise AppError(409,'LOG_CONFLICT','执行记录已改变。')
            body=data.model_dump()|{'version':version+1}
            db.execute('INSERT INTO execution_logs(plan_id,day,version,body,created_at) VALUES(?,?,?,?,?)',(pid,data.day,version+1,encode(body),self.repo.stamp()))
        return self.get(pid)

    def review(self,pid,data):
        from datetime import date
        from backend.planning.skills import SkillRegistry
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            self.repo.guard_legacy(db, pid, new_publication=True)
            row=self.row(db,pid)
            if row['status']!='published':raise AppError(409,'PLAN_NOT_PUBLISHED','请先批准计划。')
            previous=db.execute('SELECT * FROM weekly_reviews WHERE request_key=?',(str(data.idempotency_key),)).fetchone()
            if previous:
                if previous['plan_id']!=pid:raise AppError(409,'IDEMPOTENCY_CONFLICT','复盘编号冲突。')
                report=json.loads(previous['body']);gid=report['next_goal_id']
                if report['feedback']!=data.feedback:raise AppError(409,'IDEMPOTENCY_CONFLICT','复盘编号已经用于不同反馈。')
            else:
                goal=json.loads(db.execute('SELECT body FROM goals WHERE id=?',(row['goal_id'],)).fetchone()[0])
                latest={}
                for r in db.execute('SELECT body FROM execution_logs WHERE plan_id=? ORDER BY id',(pid,)):
                    body=json.loads(r[0]);latest[body['day']]=body
                counts={s:sum(v['status']==s for v in latest.values()) for s in ('complete','partial','rest','skipped')}
                published=json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?',(pid,row['published_version'])).fetchone()[0])
                next_goal=goal|{'start_date':str(date.fromisoformat(goal['start_date'])+timedelta(days=7)),
                                'weeks':max(1,goal['weeks']-1)}
                gid=str(uuid4())
                db.execute('INSERT INTO goals VALUES(?,1,?,1,?)',(gid,encode(next_goal),self.repo.stamp()))
                report={'id':str(uuid4()),'counts':counts,'unrecorded':7-len(latest),'feedback':data.feedback,
                        'planned_minutes':sum(i['minutes'] for d in published['days'] for i in d['items']),
                        'reported_reasons':[v['note'] for v in latest.values() if v['status'] in ('partial','skipped') and v['note']],
                        'observed_minutes':sum(v['actual_minutes'] or 0 for v in latest.values()),
                        'unknown_minutes_days':sum(v['actual_minutes'] is None for v in latest.values()),
                        'note':'仅统计用户记录；未记录不是未完成。下一周是待批准草稿，原计划保持不变。',
                        'next_goal_id':gid,'skill':SkillRegistry().select(goal['focus'],True)[0]['id']}
                db.execute('INSERT INTO weekly_reviews VALUES(?,?,?,?,NULL,?)',(report['id'],pid,str(data.idempotency_key),encode(report),self.repo.stamp()))
        next_plan=self.start(StartPlan(goal_id=gid,idempotency_key=data.idempotency_key),parent_id=pid)
        with self.store.connect() as db:
            db.execute('UPDATE weekly_reviews SET next_plan_id=? WHERE request_key=?',(next_plan['id'],str(data.idempotency_key)))
        return {'review':report,'next_plan':next_plan}
