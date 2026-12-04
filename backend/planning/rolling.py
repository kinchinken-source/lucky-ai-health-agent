"""Rolling calendar rules and application service; legacy contracts stay separate."""
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo
import json
import time as clock
from contextvars import ContextVar
from uuid import uuid4, uuid5, NAMESPACE_URL

from backend.errors import AppError
from backend.planning.models import DraftV22, GenerateV22, SlotOutput, StartCycle
from backend.planning.repository import encode
from backend.planning import structured
from backend.planning.contract import ContractError
from backend.planning.snapshot import capture_manifest, check_manifest, review_inputs, publication_timeline
from backend.planning.rich import enabled as rich_enabled, RichOutput, DraftV23

OWNER = ContextVar('rolling_owner', default=None)


def window_bounds(cycle):
    zone = ZoneInfo(cycle['timezone'])
    start = datetime.combine(date.fromisoformat(str(cycle['start_date'])), time.min, zone)
    end = datetime.combine(date.fromisoformat(str(cycle['end_date'])) + timedelta(days=1), time.min, zone)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def effective_phase(cycle, now):
    if cycle['phase'] == 'closed':
        return 'closed'
    start, end = window_bounds(cycle)
    if now >= end:
        return 'awaiting_review'
    if cycle['phase'] == 'planning':
        return 'planning'
    return 'scheduled' if now < start else 'active'


def layout_v22(cycle, profile):
    if cycle.get('template_id','').endswith('-v23'):
        from backend.planning.rich import layout
        return layout(cycle,profile)
    start = date.fromisoformat(str(cycle['start_date']))
    result = []
    for index, budget in enumerate(profile['available_minutes']):
        day = index + 1
        rest = not budget or day in (3, 7)
        dt = str(start + timedelta(days=index))
        result.append(dict(slot_id=dt + ':main', day=day, date=dt, available_minutes=budget,
                           kind='rest' if rest else 'activity' if cycle['primary_domain'] == 'activity' else 'diet',
                           minutes=0 if rest else min(budget, 15)))
    return result


class RollingPlanningService:
    rolling_contract = True

    def __init__(self, planning):
        self.planning = planning
        self.repo = planning.repo
        self.store = planning.store

    def check_cycle_window(self, cycle):
        if effective_phase(cycle, self.store.now()) in ('closed', 'awaiting_review'):
            raise AppError(409, 'CYCLE_ENDED', '周期已结束，不能继续生成、修改或发布候选。')

    def start(self, data):
        cycle = self.repo.create_cycle(data)
        with self.store.connect() as db:
            exists = db.execute("SELECT 1 FROM planning_operations WHERE plan_id=? AND kind='generation'", (cycle['id'],)).fetchone()
        if not exists and cycle['version'] == 0:
            try:
                return self.generate(cycle['id'], GenerateV22(idempotency_key=uuid5(NAMESPACE_URL, cycle['id']+'/initial'),
                    expected_cycle_revision=cycle['revision'], base_version=0))
            except AppError as exc:
                if exc.code not in ('PLAN_INFORMATION_REQUIRED', 'PLAN_REQUIRES_REVIEW', 'PLAN_EVIDENCE_REQUIRED'):
                    raise
                with self.store.connect() as db:
                    db.execute("UPDATE plans SET status='needs_information',error_code=? WHERE id=? AND version=0", (exc.code, cycle['id']))
        return self.get(cycle['id'])

    def get(self, pid):
        result = self.repo.cycle(pid)
        with self.store.connect() as db:
            result['error_code']=db.execute('SELECT error_code FROM plans WHERE id=?',(pid,)).fetchone()[0]
            versions = [dict(r) for r in db.execute('SELECT version,body,feedback,created_at FROM plan_versions WHERE plan_id=? ORDER BY version', (pid,))]
            for v in versions:
                v['draft'] = json.loads(v.pop('body'))
            latest = versions[-1]['draft'] if versions else None
            approved = next((v['draft'] for v in versions if v['version'] == result['published_version']), None)
            stale = False
            if latest and latest['version'] != result['published_version']:
                try:check_manifest(self, db, pid, latest['input_snapshot'])
                except AppError:stale = True
            schedule = []
            if approved:
                if self.store.batch_reads:
                    # All version bodies are already read in this transaction.
                    # Resolve the publication timeline once, instead of reloading
                    # and parsing the full plan for every date in the week.
                    timeline=publication_timeline(db,pid)
                    zone=ZoneInfo(result['timezone'])
                    effective=[(datetime.fromisoformat(p['effective_from']).astimezone(zone).date(),p['version']) for p in timeline]
                    by_version={v['version']:v['draft'] for v in versions}
                    for day in approved['days']:
                        matches=[v for dt,v in effective if dt<=date.fromisoformat(day['date'])]
                        if not matches:raise AppError(409,'PLAN_NOT_PUBLISHED','该日期没有已批准安排。')
                        version=matches[-1];assigned_day=next(d for d in by_version[version]['days'] if d['date']==day['date'])
                        schedule.append(assigned_day | {'assigned_plan_version':version})
                else:
                    for day in approved['days']:
                        version, assigned_day = self.assignment(db, pid, day['date'])
                        schedule.append(assigned_day | {'assigned_plan_version': version})
            op = db.execute("""SELECT id FROM planning_operations WHERE kind='generation' AND plan_id=?
                AND json_extract(result_refs,'$.version')=? ORDER BY rowid DESC LIMIT 1""", (pid, result['version'])).fetchone()
            pending_op = db.execute("SELECT id,state,revision,calls_reserved,call_limit,error_code,audit_metadata FROM planning_operations WHERE kind='generation' AND plan_id=? ORDER BY rowid DESC LIMIT 1", (pid,)).fetchone()
            reviews = [json.loads(r[0]) for r in db.execute('SELECT body FROM weekly_reviews WHERE plan_id=? ORDER BY created_at,id', (pid,))]
            events = {r['slot_id']: dict(r) for r in db.execute('SELECT * FROM slot_execution_events WHERE plan_id=? ORDER BY id', (pid,))}
            for v in versions:
                if stale and v['version'] != result['published_version']:
                    v['draft'] = None
        pending_op=dict(pending_op) if pending_op else None
        research_meta=json.loads(pending_op.pop('audit_metadata')) if pending_op else {}
        execution = []
        for day in schedule:
            for item in day['items']:
                if item['kind'] == 'rest':continue
                event = events.get(item['slot_id'])
                execution.append(event | {'has_record': True} if event else dict(slot_id=item['slot_id'],
                    assigned_plan_version=day['assigned_plan_version'], revision=0, status='not_recorded', actual_minutes=None,
                    difficulty=None, reason_code=None, feedback='', recorded_at=None, source=None, has_record=False))
        return result | dict(latest_draft=None if stale else latest, approved_plan=approved, effective_schedule=schedule,
                             stale=stale, versions=versions, execution=execution, reviews=reviews,
                             operation=pending_op,research=(latest or {}).get('research') or research_meta.get('manifest',{}).get('research'),
                             research_routing=research_meta.get('research_routing'),
                             generation_id=op[0] if op else None, snapshot_digest=self.repo.digest(latest['input_snapshot']) if latest else None)

    def list(self):
        return [self.get(c['id']) for c in self.repo.cycles()]

    def assignment(self, db, pid, dt):
        cycle = self.repo.cycle_row(db, pid)
        choices = [p for p in publication_timeline(db, pid)
                   if datetime.fromisoformat(p['effective_from']).astimezone(ZoneInfo(cycle['timezone'])).date() <= date.fromisoformat(dt)]
        if not choices:raise AppError(409, 'PLAN_NOT_PUBLISHED', '该日期没有已批准安排。')
        assigned = choices[-1]['version']
        body = json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?', (pid, assigned)).fetchone()[0])
        return assigned, next(d for d in body['days'] if d['date'] == dt)

    def freeze_context(self, db, pid, context):
        cycle = context['rolling_cycle']
        today = str(self.store.now().astimezone(ZoneInfo(cycle['timezone'])).date())
        context['frozen_days'], context['frozen_choices'] = {}, []
        published=db.execute('SELECT published_version FROM plans WHERE id=?', (pid,)).fetchone()[0]
        if published is not None:
            original=json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?',(pid,published)).fetchone()[0])
            for original_day in original['days']:
                if original_day['date'] > today:continue
                version, day = self.assignment(db, pid, original_day['date'])
                context['frozen_days'][day['date']] = day
                body = json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?', (pid, version)).fetchone()[0])
                context['frozen_choices'] += [c for c in body['selections'] if c['slot_id'].split(':',1)[0]==day['date']]
        return context

    def assess(self, output, context):
        frozen = {c['slot_id']: c for c in context.get('frozen_choices', [])}
        hard = []
        for c in output.selections:
            if c.slot_id in frozen and c.model_dump() != frozen[c.slot_id]:
                hard.append(structured.issue('selections', 'historical_slot_frozen', 'unchanged approved prefix', c.slot_id, c.slot_id))
        all_ids = [c.slot_id for c in output.selections]
        expected = {s['slot_id'] for s in structured.layout(context) if s['minutes'] > 0}
        if (len(all_ids) != len(set(all_ids)) or set(all_ids) != expected) and (frozen or not rich_enabled(context)):
            hard.append(structured.issue('selections', 'slot_completeness', sorted(expected), all_ids))
        future = (RichOutput if rich_enabled(context) else SlotOutput)(selections=[c for c in output.selections if c.slot_id not in frozen])
        result = structured.assess(future, context | {'validation_future_only': True})
        result['hard_errors'] += hard
        previous_flags = ((context.get('previous_review') or {}).get('summary') or {}).get('safety_review_flags', [])
        current_records = {e['slot_id']: e for e in context.get('execution_records', [])}
        previous_flags = previous_flags + ['pain_or_discomfort' for e in current_records.values() if e['reason_code'] == 'pain_or_discomfort']
        if any(e['feedback'] and e['reason_code'] in (None, 'unknown', 'other') and not e.get('reason_detail') for e in current_records.values()):
            previous_flags.append('unstructured_feedback_requires_review')
        if previous_flags:
            result['review_issues'].append(structured.issue('execution_summary', 'safety_review_required',
                'human resolution of safety uncertainty', previous_flags, layer='scientific'))
        research = context.get('research', {})
        reference_ids={s['id'] for s in research.get('references',[])} | {s['id'] for s in context['evidence']}
        for note in getattr(output,'research_notes',[]):
            if set(note.source_ids)-reference_ids:
                result['hard_errors'].append(structured.issue('research_notes','unknown_research_source',sorted(reference_ids),note.source_ids))
        if getattr(output,'research_notes',[]):
            result['review_issues'].append(structured.issue('research_notes','research_interpretation_unverified','human assessment','pending',layer='scientific'))
        for reason in research.get('review_reasons', []):
            result['review_issues'].append(structured.issue('research', reason, 'human review of research scope', research.get('scope_limit'), layer='scientific'))
        result['status'] = 'rejected' if result['hard_errors'] else 'needs_review' if result['review_issues'] else 'awaiting_approval'
        return result

    def assemble(self, pid, version, output, context, manifest):
        cycle = context['rolling_cycle']
        days = structured.assemble_days(output, context)
        previous = context.get('previous_review')
        # Reuse the captured read view. A second connection here can wait behind
        # a writer that is itself waiting for validate_candidate's read lock.
        return (DraftV23 if rich_enabled(context) else DraftV22)(plan_id=pid, version=version, goal_id=manifest['goal_id'], goal_version=manifest['goal_version'],
            primary_domain=cycle['primary_domain'], plan_window=7, start_date=cycle['start_date'], end_date=cycle['end_date'],
            timezone=cycle['timezone'], template_id=cycle['template_id'], previous_plan_id=cycle['previous_plan_id'],
            execution_summary=(previous['summary'] | {'review_id': previous['review_id'],
                'review_version': previous['review_version'], 'cutoff_at': previous['cutoff_at'],
                'source_manifest_digest': previous['source_manifest_digest']}) if previous else None,
            title='滚动七日习惯计划', applicability='一般成年人生活习惯支持；具体安排需审阅，医学适宜性未知。',
            days=days, weekly_summary=dict(start_date=cycle['start_date'], end_date=cycle['end_date'],
                overview='按本周期七日明细执行，结束后基于实际记录复盘。',
                planned_actionable_slots=sum(i['kind'] != 'rest' for d in days for i in d['items']),
                planned_minutes=sum(i['minutes'] for d in days for i in d['items'])), selections=output.selections,
            uncertainties=['缺失记录保持未知。', '一般来源不证明个人具体日程适宜。'],
            review=self.assess(output, context), input_snapshot=manifest,
            **self.product_explanation(output,context,days))

    def product_explanation(self,output,context,days):
        if not rich_enabled(context):return {}
        from backend.planning.personalization import explanation
        from backend.planning.quality import recommendation_records
        receipt=context.get('research')
        if not receipt and getattr(output,'research_notes',[]):
            receipt=dict(routing={'reason':'core_interpretation','missing_topics':[]},scope_limit='仅来源笔记解读，个人适宜性未确认。',review_reasons=['research_interpretation_unverified'],online_attempts=[],references=[],human_health_review='pending')
        return dict(research=(receipt | {'planner_notes':[n.model_dump() for n in getattr(output,'research_notes',[])]}) if receipt else None, personalization_summary=explanation(context['personalization']) if context.get('personalization') else {},
            recommendation_support=recommendation_records(output,context,days))

    def generate(self, pid, data):
        payload = data.model_dump(mode='json', exclude={'idempotency_key'})
        with self.planning.lease(pid) as owner:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                old = db.execute("SELECT * FROM planning_operations WHERE user_id=1 AND kind='generation' AND request_key=?", (str(data.idempotency_key),)).fetchone()
                if old:
                    if old['plan_id'] != pid or old['payload_hash'] != self.repo.digest(payload):
                        raise AppError(409, 'IDEMPOTENCY_CONFLICT', '生成编号冲突。')
                    return self.get(pid)
                cycle = self.repo.cycle_row(db, pid)
                plan = dict(db.execute('SELECT * FROM plans WHERE id=?', (pid,)).fetchone())
                self.check_cycle_window(cycle)
                if cycle['revision'] != data.expected_cycle_revision or plan['version'] != data.base_version:
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '周期或版本已改变。')
                if data.start_date and str(data.start_date) != cycle['start_date']:
                    if plan['published_version'] is not None:
                        raise AppError(409, 'CYCLE_WINDOW_FROZEN', '发布后的周期日期不能移动。')
                    today = self.store.now().astimezone(ZoneInfo(cycle['timezone'])).date()
                    if data.start_date < today:raise AppError(422, 'CYCLE_START_EXPIRED', '不能从过去日期开始。')
                    if cycle['previous_plan_id']:
                        previous = self.repo.cycle_row(db, cycle['previous_plan_id'])
                        if data.start_date <= date.fromisoformat(previous['end_date']):
                            raise AppError(409, 'CYCLE_OVERLAP', '重新排期也不能与前驱原窗口重叠。')
                    db.execute('UPDATE rolling_cycles SET start_date=?,end_date=?,revision=revision+1,updated_at=? WHERE plan_id=?',
                        (str(data.start_date), str(data.start_date+timedelta(days=6)), self.repo.stamp(), pid))
                manifest, digest, _ = capture_manifest(self, db, pid)
                semantic = db.execute("SELECT * FROM planning_operations WHERE plan_id=? AND kind='generation' AND input_hash=?", (pid, digest)).fetchone()
                # A changed pending research reference does not alter qualified
                # action evidence. Do not let its old semantic receipt trap the
                # user forever in a stale candidate. Preserve every old request
                # and its budget; a fresh explicit request can supersede it.
                seen=set()
                while semantic:
                    saved=json.loads(semantic['audit_metadata']).get('manifest',{})
                    if not saved.get('research'):return self.get(pid)
                    try:check_manifest(self,db,pid,saved)
                    except AppError as exc:
                        if exc.code!='PLAN_STALE':raise
                    else:return self.get(pid)
                    if semantic['id'] in seen or len(seen)>=128:
                        raise AppError(409,'PLAN_STALE','历史研究版本过多，请明确修订目标后重新生成。')
                    seen.add(semantic['id'])
                    from backend.planning.research_step import source_digest
                    fingerprints={}
                    for sid in saved['research'].get('source_digests',{}):
                        row=db.execute('SELECT body FROM evidence_references WHERE id=?',(sid,)).fetchone()
                        fingerprints[sid]=source_digest(self,json.loads(row[0])) if row else None
                    digest=self.repo.digest({'base':manifest,'supersedes':semantic['id'],'research_sources':fingerprints})
                    semantic=db.execute("SELECT * FROM planning_operations WHERE plan_id=? AND kind='generation' AND input_hash=?",(pid,digest)).fetchone()
                op, _ = self.repo.operation(db, 'generation', data.idempotency_key, payload, pid, digest, 2)
                db.execute('UPDATE planning_operations SET audit_metadata=? WHERE id=?',
                    (encode({'manifest': manifest, 'base_version': plan['version']}), op['id']))
            self.run(pid, op['id'], owner)
        return self.get(pid)

    def owned(self, db, op):
        from backend.tasks.context import guard
        guard(db)
        identity = OWNER.get()
        lease = db.execute('SELECT owner FROM workflow_leases WHERE plan_id=?', (op['plan_id'],)).fetchone()
        if not identity or identity != (op['id'], op['owner_token'], op['fence']) or not lease or lease[0] != identity[1]:
            raise AppError(409, 'PLAN_BUSY', '工作流已被其他请求接管。')

    def publication_receipt(self, db, pid, oid):
        """Only the exact generation's committed approval proves publication.

        A succeeded generation may merely have saved a draft; an older published
        version must not hide failure of a later amendment.
        """
        return db.execute('''SELECT a.version,d.id AS intent_id FROM planning_operations g
            JOIN plan_approvals a ON a.plan_id=g.plan_id
                AND a.version=json_extract(g.result_refs,'$.version')
                AND a.action='approve' AND a.contract_family='rolling_v22'
            JOIN planning_operations d ON d.plan_id=a.plan_id AND d.request_key=a.id
                AND d.kind='decision' AND d.state='succeeded'
                AND json_extract(d.audit_metadata,'$.generation_id')=g.id
                AND json_extract(d.result_refs,'$.version')=a.version
            JOIN plans p ON p.id=a.plan_id AND p.published_version IS NOT NULL
            WHERE g.id=? AND g.plan_id=? AND g.user_id=1 AND g.kind='generation' ''', (oid, pid)).fetchone()

    def checkpoint_status(self, db, pid, oid, pending):
        if not self.publication_receipt(db, pid, oid):
            return False
        op = db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone()
        meta = json.loads(op['audit_metadata']) | {'checkpoint_recovery_pending': pending}
        self.repo.finish_operation(db, oid, json.loads(op['result_refs']))
        db.execute('UPDATE planning_operations SET error_code=NULL,audit_metadata=? WHERE id=?', (encode(meta), oid))
        return True

    def run(self, pid, oid, owner, intent=None, resume=False):
        from langgraph.types import Command
        from backend.observability.trace import CURRENT, RunTrace,PARENT_RUN_ID
        trace = RunTrace(self.planning.sink, self.planning.settings.synthetic)
        parent=CURRENT.get()
        trace.emit('plan_control','decision',parent_run_id=parent.run_id if parent else PARENT_RUN_ID.get(),plan_id=pid,operation_id=oid)
        started_at = self.repo.stamp()
        token = CURRENT.set(trace)
        with self.store.connect() as db:
            db.execute('UPDATE planning_operations SET owner_token=?,fence=fence+1,revision=revision+1 WHERE id=?', (owner, oid))
            from backend.tasks.context import JOB,guard
            guard(db)
            ctx=JOB.get()
            if ctx:
                row=db.execute('SELECT audit_metadata FROM planning_operations WHERE id=?',(oid,)).fetchone()
                db.execute('UPDATE planning_operations SET audit_metadata=? WHERE id=?',(encode(json.loads(row[0])|{'task_id':ctx['id']}),oid))
            op = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone())
        ownership = OWNER.set((oid, owner, op['fence']))
        error_code = None
        try:
            with self.planning.graph(self) as graph:
                config = {'configurable': {'thread_id': 'rolling:'+pid+':'+oid}, 'recursion_limit': 12}
                current = graph.get_state(config)
                with self.store.connect() as db:
                    committed = self.publication_receipt(db, pid, oid)
                if not committed and intent and 'publish' in current.next and current.values.get('approval_intent_id') != intent:
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '已有待恢复的审批，请重试原审批请求或显式恢复该操作。')
                value = (None if 'publish' in current.next else Command(resume={'intent_id': intent})) if intent else {'plan_id': pid, 'operation_id': oid}
                if resume and current.values:value = None
                if committed:value = None if current.values else {'plan_id': pid, 'operation_id': oid}
                graph.invoke(value, config)
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                self.checkpoint_status(db, pid, oid, False)
            trace.finish(200)
        except BaseException as exc:
            code = getattr(exc, 'code', 'PLAN_FAILED')
            error_code = code
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                current = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone())
                self.owned(db, current)
                committed = self.checkpoint_status(db, pid, oid, True)
                if not committed:
                    db.execute("UPDATE planning_operations SET state=CASE WHEN state='unknown' THEN state ELSE 'failed' END,error_code=? WHERE id=?", (code, oid))
                    meta = json.loads(current['audit_metadata'])
                    db.execute("UPDATE plans SET status='failed',error_code=? WHERE id=? AND version=?", (code, pid, meta['base_version']))
            if committed:
                error_code = 'PLAN_CHECKPOINT_PENDING'
                trace.persisted = True
                trace.finish(200)
                if not isinstance(exc, Exception):raise
            else:
                trace.finish(getattr(exc, 'status', 503), exc)
                raise
        finally:
            try:
                with self.store.connect() as db:
                    status = db.execute('SELECT status FROM plans WHERE id=?', (pid,)).fetchone()[0]
                    db.execute('''INSERT INTO plan_runs(run_id,plan_id,action,status,started_at,ended_at,error_code,trace_available)
                        VALUES(?,?,?,?,?,?,?,?)''', (trace.run_id, pid, 'approve' if intent else 'start', status,
                        started_at, self.repo.stamp(), error_code, int(trace.sink_ok)))
            except Exception:
                pass  # Observability must not replay a committed publication.
            OWNER.reset(ownership)
            CURRENT.reset(token)

    def collect(self, state):
        with self.store.connect() as db:
            if self.publication_receipt(db, state['plan_id'], state['operation_id']):return {}
            self.check_cycle_window(self.repo.cycle_row(db, state['plan_id']))
            op = db.execute('SELECT * FROM planning_operations WHERE id=?', (state['operation_id'],)).fetchone()
            check_manifest(self, db, state['plan_id'], json.loads(op['audit_metadata'])['manifest'])
        return {}

    def resume(self, oid, data):
        with self.store.connect() as db:
            generation = db.execute("SELECT * FROM planning_operations WHERE id=? AND user_id=1 AND kind='generation'", (oid,)).fetchone()
        if not generation:raise AppError(404, 'OPERATION_NOT_FOUND', '生成操作不存在。')
        pid = generation['plan_id']
        payload = data.model_dump(mode='json', exclude={'idempotency_key'}) | {'operation_id': oid}
        with self.planning.lease(pid) as owner:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                command, old = self.repo.operation(db, 'resume', data.idempotency_key, payload, pid)
                if old:return self.get(pid)
                generation = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone())
                if generation['revision'] != data.expected_operation_revision:
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '操作已被恢复或更新。')
                refs = json.loads(generation['result_refs'])
                plan = db.execute('SELECT version,published_version FROM plans WHERE id=?', (pid,)).fetchone()
                if not self.publication_receipt(db, pid, oid):
                    self.check_cycle_window(self.repo.cycle_row(db, pid))
                    check_manifest(self, db, pid, json.loads(generation['audit_metadata'])['manifest'])
                    if generation['state'] == 'unknown' and not data.retry_unknown:
                        raise AppError(422, 'UNKNOWN_REQUEST_OUTCOME', '上次请求结果未知，需要明确确认重试；原额度不会重置。')
                    if not refs.get('version') and generation['calls_reserved'] >= generation['call_limit'] and not __import__('backend.tasks.context',fromlist=['reusable_provider_response']).reusable_provider_response(db):
                        raise AppError(409, 'PLAN_REQUEST_BUDGET', '原生成额度已用完，恢复不能重置额度。')
                    if refs.get('version') and refs['version'] != plan['version']:
                        raise AppError(409, 'PLAN_VERSION_CONFLICT', '不能恢复已被替代的候选。')
                    db.execute("UPDATE planning_operations SET state='reserved',error_code=NULL WHERE id=?", (oid,))
            try:
                self.run(pid, oid, owner, resume=True)
            except Exception as exc:
                with self.store.connect() as db:
                    self.repo.finish_operation(db, command['id'], {'operation_id': oid}, 'failed')
                    db.execute('UPDATE planning_operations SET error_code=? WHERE id=?', (getattr(exc, 'code', 'PLAN_FAILED'), command['id']))
                raise
            with self.store.connect() as db:
                self.repo.finish_operation(db, command['id'], {'operation_id': oid})
        return self.get(pid)

    def research_node(self, state):
        from backend.planning.research_step import research_node
        return research_node(self, state)

    def draft_node(self, state):
        pid, oid = state['plan_id'], state['operation_id']
        with self.store.connect() as db:
            op = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone())
            refs = json.loads(op['result_refs'])
            if refs.get('version'):return {'candidate_version': refs['version']}
            meta = json.loads(op['audit_metadata'])
            self.check_cycle_window(self.repo.cycle_row(db, pid))
            context = self.freeze_context(db, pid, check_manifest(self, db, pid, meta['manifest']))
        if not context['evidence']:raise AppError(422, 'PLAN_EVIDENCE_REQUIRED', '缺少该领域可靠来源，未调用模型。')
        frozen = context['frozen_choices']
        request = {'slot_ids': [s['slot_id'] for s in structured.layout(context) if s['minutes'] and s['date'] not in context['frozen_days']],
                   'errors': [], 'previous_selections': []} if frozen else None
        previous = None
        for attempt in range(2):
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                current = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone())
                self.owned(db, current)
                self.check_cycle_window(self.repo.cycle_row(db, pid))
                from backend.tasks.context import reusable_provider_response
                replay=reusable_provider_response(db)
                if not replay and current['calls_reserved'] >= current['call_limit']:raise AppError(409, 'PLAN_REQUEST_BUDGET', '本次生成额度已用完。')
                if not replay:db.execute("UPDATE planning_operations SET calls_reserved=calls_reserved+1,state='running' WHERE id=?", (oid,))
            started = clock.perf_counter()
            try:
                raw, usage = self.planning.provider.generate(context, request)
                from backend.observability.trace import CURRENT
                if CURRENT.get():CURRENT.get().usage(usage, not self.planning.provider.synthetic)
            except Exception as exc:
                local = getattr(exc, 'code', '') in ('LOCAL_CONTEXT_BUDGET', 'MODEL_NOT_CONFIGURED', 'CONTEXT_BUDGET_EXCEEDED')
                self.planning.record_attempt(pid, None, None, [], 'local_blocked' if local else 'provider_failed',
                    clock.perf_counter()-started, [], attempt, contract_version='planning-v2.2', operation_id=oid)
                if not local:
                    from backend.observability.trace import CURRENT
                    if CURRENT.get():CURRENT.get().usage(getattr(exc, 'usage', None), not self.planning.provider.synthetic)
                if not local:
                    with self.store.connect() as db:db.execute("UPDATE planning_operations SET state='unknown' WHERE id=?", (oid,))
                raise
            try:
                patch, repairs = structured.parse_output(raw,context)
                if request:
                    ids = [c.slot_id for c in patch.selections]
                    if set(ids) != set(request['slot_ids']) or len(ids) != len(set(ids)):
                        raise ContractError([structured.issue('selections', 'repair_scope', request['slot_ids'], ids)])
                output = structured.merge_patch(previous, patch, request['slot_ids']) if previous else (RichOutput if rich_enabled(context) else SlotOutput)(selections=[*frozen, *patch.selections], **({'research_notes':patch.research_notes} if rich_enabled(context) else {}))
                result = self.assess(output, context)
                errors = result['hard_errors'] or result['review_issues']
            except ContractError as exc:
                errors, result = exc.errors, {'hard_errors': exc.errors}
                output = None
                repairs = []
            self.planning.record_attempt(pid, raw, usage, errors,
                'rejected' if result['hard_errors'] else 'review_required' if errors else 'accepted',
                clock.perf_counter()-started, repairs, attempt, contract_version='planning-v2.2', operation_id=oid)
            if errors and not attempt and (result['hard_errors'] or any(e.get('slot_id') for e in errors)):
                previous = output
                request = structured.correction_payload(output or raw, errors, context | {'validation_future_only': True})
                continue
            if result['hard_errors']:raise AppError(422, 'PLAN_VALIDATION', '槽位仍违反硬约束，已停止。')
            break
        version = meta['base_version'] + 1
        draft = self.assemble(pid, version, output, context, meta['manifest'])
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (oid,)).fetchone())
            self.owned(db, current)
            self.check_cycle_window(self.repo.cycle_row(db, pid))
            check_manifest(self, db, pid, meta['manifest'])
            if db.execute('SELECT version FROM plans WHERE id=?', (pid,)).fetchone()[0] != meta['base_version']:
                raise AppError(409, 'PLAN_VERSION_CONFLICT', '候选已被修改。')
            db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)', (pid, version, encode(draft.model_dump(mode='json')), '', self.repo.stamp()))
            db.execute('UPDATE plans SET version=?,snapshot=?,epoch=?,status=?,error_code=NULL WHERE id=?',
                (version, self.repo.digest(meta['manifest']), meta['manifest']['memory_epoch'], draft.review['status'], pid))
            self.repo.finish_operation(db, oid, {'version': version})
        return {'candidate_version': version}

    def validate_candidate(self, state, db=None):
        if db is None:
            with self.store.connect() as conn:return self.validate_candidate(state, conn)
        pid, version = state['plan_id'], state['candidate_version']
        self.check_cycle_window(self.repo.cycle_row(db, pid))
        row = db.execute('SELECT version FROM plans WHERE id=?', (pid,)).fetchone()
        if row[0] != version:raise AppError(409, 'PLAN_VERSION_CONFLICT', '请审阅最新候选。')
        body=json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?', (pid, version)).fetchone()[0])
        draft=(DraftV23 if body.get('contract_version')=='planning-v2.3' else DraftV22).model_validate(body)
        context = self.freeze_context(db, pid, check_manifest(self, db, pid, draft.input_snapshot))
        canonical = self.assemble(pid, version, (RichOutput if rich_enabled(context) else SlotOutput)(selections=draft.selections, **({'research_notes':(draft.research or {}).get('planner_notes',[])} if rich_enabled(context) else {})), context, draft.input_snapshot)
        if draft.model_dump(exclude={'review'}) != canonical.model_dump(exclude={'review'}):
            raise AppError(422, 'PLAN_RENDER_CONFLICT', '日程与受控选择不一致。')
        if canonical.review['hard_errors']:raise AppError(422, 'PLAN_VALIDATION', '候选违反硬约束。')
        return canonical.review['status']

    def validate_node(self, state):
        with self.store.connect() as db:
            if self.publication_receipt(db, state['plan_id'], state['operation_id']):return {'gate': 'published'}
        return {'gate': self.validate_candidate(state)}

    def decide(self, pid, data):
        payload = data.model_dump(mode='json', exclude={'idempotency_key'})
        if self.planning.settings.concurrency_enabled or self.store.batch_reads:
            with self.store.connect() as db:
                old=db.execute("SELECT * FROM planning_operations WHERE user_id=1 AND kind='decision' AND request_key=?",(str(data.idempotency_key),)).fetchone()
                if old and (old['plan_id']!=pid or old['payload_hash']!=self.repo.digest(payload)):
                    raise AppError(409,'IDEMPOTENCY_CONFLICT','审批编号已用于其他输入。')
                committed=bool(old and old['state']=='succeeded')
            if committed:return self.get(pid)
        with self.planning.lease(pid) as owner:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                intent, old = self.repo.operation(db, 'decision', data.idempotency_key, payload, pid)
                if old and intent['state'] != 'authorized':return self.get(pid)
                cycle = self.repo.cycle_row(db, pid)
                plan = dict(db.execute('SELECT * FROM plans WHERE id=?', (pid,)).fetchone())
                if cycle['phase'] == 'closed' or plan['version'] != data.version or cycle['revision'] != data.expected_cycle_revision:
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '周期或候选版本已改变。')
                generation = db.execute("SELECT * FROM planning_operations WHERE id=? AND plan_id=? AND kind='generation'",
                                        (str(data.generation_id), pid)).fetchone()
                if not generation or json.loads(generation['result_refs']).get('version') != data.version:
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '生成引用与候选不一致。')
                draft = json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?', (pid, data.version)).fetchone()[0])
                if data.snapshot_digest != self.repo.digest(draft['input_snapshot']):
                    raise AppError(409, 'PLAN_STALE', '审批绑定的输入快照不一致。')
                if db.execute('SELECT 1 FROM plan_approvals WHERE id=?', (str(data.idempotency_key),)).fetchone():
                    raise AppError(409, 'IDEMPOTENCY_CONFLICT', '审批编号已被使用。')
                state = dict(plan_id=pid, candidate_version=data.version, operation_id=str(data.generation_id))
                if data.action == 'approve':
                    if plan['status'] != 'awaiting_approval' or not data.evidence_reviewed or self.validate_candidate(state, db) != 'awaiting_approval':
                        raise AppError(422, 'PLAN_REVIEW_REQUIRED', '候选仍需复核或尚未逐项审阅。')
                    gaps = (draft.get('execution_summary') or {}).get('data_gaps', [])
                    if gaps and not data.missing_data_acknowledged:
                        raise AppError(422, 'PLAN_REVIEW_REQUIRED', '请确认上一周期数据不完整。')
                    db.execute("UPDATE planning_operations SET state='authorized',audit_metadata=? WHERE id=?", (encode(payload), intent['id']))
                elif data.action == 'resume':
                    if plan['status'] != 'paused':raise AppError(409, 'PLAN_VERSION_CONFLICT', '当前候选不是暂停状态。')
                    gate = self.validate_candidate(state, db)
                    db.execute('UPDATE plans SET status=? WHERE id=?', (gate, pid))
                    self.repo.finish_operation(db, intent['id'], {'version': data.version})
                else:
                    if plan['published_version'] == data.version:
                        raise AppError(409, 'PLAN_TERMINAL', '不能用候选决定撤销已发布安排。')
                    status = {'pause': 'paused', 'cancel': 'cancelled', 'reject': 'rejected'}[data.action]
                    db.execute('UPDATE plans SET status=? WHERE id=?', (status, pid))
                    if data.action in ('reject', 'cancel'):
                        db.execute('UPDATE rolling_cycles SET revision=revision+1,updated_at=? WHERE plan_id=?', (self.repo.stamp(), pid))
                    db.execute('''INSERT INTO plan_approvals(id,plan_id,version,action,created_at,contract_family)
                        VALUES(?,?,?,?,?,'rolling_v22')''', (str(data.idempotency_key), pid, data.version, data.action, self.repo.stamp()))
                    self.repo.finish_operation(db, intent['id'], {'version': data.version})
            if data.action == 'approve':self.run(pid, str(data.generation_id), owner, intent['id'])
        return self.get(pid)

    def check_intent(self, state, intent_id, db=None):
        if db is None:
            with self.store.connect() as conn:return self.check_intent(state, intent_id, conn)
        intent = db.execute("SELECT * FROM planning_operations WHERE id=? AND kind='decision' AND user_id=1", (intent_id,)).fetchone()
        if not intent or intent['plan_id'] != state['plan_id'] or intent['state'] not in ('authorized', 'succeeded'):
            raise AppError(422, 'PLAN_REVIEW_REQUIRED', '缺少明确的用户审批授权。')
        data = json.loads(intent['audit_metadata'])
        if data.get('action') != 'approve' or data.get('version') != state['candidate_version'] or data.get('generation_id') != state['operation_id']:
            raise AppError(409, 'PLAN_VERSION_CONFLICT', '审批不能复用于其他候选。')
        if self.repo.cycle_row(db, state['plan_id'])['revision'] != data['expected_cycle_revision']:
            raise AppError(409, 'PLAN_VERSION_CONFLICT', '周期状态已改变。')
        if self.validate_candidate(state, db) != 'awaiting_approval':
            raise AppError(422, 'PLAN_REVIEW_REQUIRED', '复核尚未解决。')
        return dict(intent), data

    def publish_node(self, state):
        pid = state['plan_id']
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            stored = db.execute("SELECT * FROM planning_operations WHERE id=? AND plan_id=? AND kind='decision'",
                                (state['approval_intent_id'], pid)).fetchone()
            if stored and stored['state'] == 'succeeded':return {}
            self.check_cycle_window(self.repo.cycle_row(db, pid))
            op = dict(db.execute('SELECT * FROM planning_operations WHERE id=?', (state['operation_id'],)).fetchone())
            self.owned(db, op)
            intent, decision = self.check_intent(state, state['approval_intent_id'], db)
            cycle = self.repo.cycle_row(db, pid)
            plan = db.execute('SELECT * FROM plans WHERE id=?', (pid,)).fetchone()
            if cycle['phase'] == 'closed' or plan['status'] != 'awaiting_approval':
                raise AppError(409, 'PLAN_VERSION_CONFLICT', '候选状态已改变。')
            now = self.store.now()
            today = now.astimezone(ZoneInfo(cycle['timezone'])).date()
            start, end = window_bounds(cycle)
            if now >= end:
                raise AppError(409, 'CYCLE_ENDED', '周期已结束，不能发布候选。')
            if plan['published_version'] is None and date.fromisoformat(cycle['start_date']) < today:
                raise AppError(409, 'CYCLE_START_EXPIRED', '原日期已过，请明确重新排期。')
            effective = max(start, now) if plan['published_version'] is None else max(start,
                datetime.combine(today+timedelta(days=1), time.min, ZoneInfo(cycle['timezone'])).astimezone(timezone.utc))
            if effective >= end:raise AppError(409, 'CYCLE_NO_FUTURE_SLOTS', '周期内没有可调整的未来日期。')
            db.execute('''INSERT INTO plan_approvals(id,plan_id,version,action,created_at,contract_family,
                snapshot_digest,cycle_revision,effective_from,review_acknowledgements)
                VALUES(?,?,?,'approve',?,'rolling_v22',?,?,?,?)''',
                (intent['request_key'], pid, state['candidate_version'], self.repo.stamp(), decision['snapshot_digest'],
                 cycle['revision'], effective.isoformat(), encode({'evidence_reviewed': True,
                    'missing_data_acknowledged': decision['missing_data_acknowledged']})))
            db.execute("UPDATE plans SET published_version=?,status='published',error_code=NULL WHERE id=?", (state['candidate_version'], pid))
            db.execute('UPDATE rolling_cycles SET phase=?,revision=revision+1,updated_at=? WHERE plan_id=?',
                       ('scheduled' if now < start else 'active', self.repo.stamp(), pid))
            self.repo.finish_operation(db, intent['id'], {'version': state['candidate_version']})
        from backend.observability.trace import CURRENT
        if CURRENT.get():CURRENT.get().persisted = True
        return {}

    def edit(self, pid, data):
        # A short activity-only JSON body also fits the legacy edit union.
        # Select its output schema from the stored cycle, not union heuristics.
        from pydantic import ValidationError
        model=RichOutput if self.repo.cycle(pid)['template_id'].endswith('-v23') else SlotOutput
        try:data=data.model_copy(update={'output':model.model_validate(data.output.model_dump(mode='json'))})
        except ValidationError:
            raise AppError(422,'PLAN_CONTRACT_VERSION','槽位修改与当前周期的契约不一致。') from None
        payload = data.model_dump(mode='json', exclude={'idempotency_key'})
        with self.planning.lease(pid) as owner:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                edit_op, old = self.repo.operation(db, 'edit', data.idempotency_key, payload, pid)
                if old:return self.get(pid)
                cycle = self.repo.cycle_row(db, pid)
                self.check_cycle_window(cycle)
                plan = db.execute('SELECT * FROM plans WHERE id=?', (pid,)).fetchone()
                if cycle['revision'] != data.expected_cycle_revision or plan['version'] != data.version or cycle['phase'] == 'closed':
                    raise AppError(409, 'PLAN_VERSION_CONFLICT', '周期或版本已改变。')
                manifest, digest, context = capture_manifest(self, db, pid)
                previous=json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?',(pid,data.version)).fetchone()[0])
                if previous['input_snapshot'].get('research'):
                    check_manifest(self,db,pid,previous['input_snapshot'])
                    manifest['research']=previous['input_snapshot']['research']
                    context['research']=manifest['research']
                    digest=self.repo.digest(manifest)
                context = self.freeze_context(db, pid, context)
                result = self.assess(data.output, context)
                if result['hard_errors']:raise AppError(422, 'PLAN_VALIDATION', '槽位违反硬约束，修改未保存。')
                version = data.version+1
                draft = self.assemble(pid, version, data.output, context, manifest)
                self.check_cycle_window(cycle)
                db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)', (pid, version, encode(draft.model_dump(mode='json')), data.feedback, self.repo.stamp()))
                db.execute('UPDATE plans SET version=?,snapshot=?,epoch=?,status=?,error_code=NULL WHERE id=?',
                    (version, digest, manifest['memory_epoch'], result['status'], pid))
                generation, _ = self.repo.operation(db, 'generation', uuid5(NAMESPACE_URL, edit_op['id']),
                    {'edited_version': version}, pid, self.repo.digest({'manifest': manifest, 'output': data.output.model_dump()}), 0)
                db.execute('UPDATE planning_operations SET audit_metadata=? WHERE id=?',
                    (encode({'manifest': manifest, 'base_version': data.version}), generation['id']))
                self.repo.finish_operation(db, generation['id'], {'version': version})
                self.repo.finish_operation(db, edit_op['id'], {'version': version, 'generation_id': generation['id']})
            self.run(pid, generation['id'], owner)
        return self.get(pid)

    def execute(self, pid, data):
        payload = data.model_dump(mode='json', exclude={'idempotency_key'})
        if payload.get('reason_detail') is None:payload.pop('reason_detail',None)
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            op, old = self.repo.operation(db, 'execution', data.idempotency_key, payload, pid)
            if old:
                event_id = json.loads(op['result_refs'])['event_id']
                event = dict(db.execute('SELECT * FROM slot_execution_events WHERE id=?', (event_id,)).fetchone())
                return self.get(pid) | {'execution_record': event}
            cycle = self.repo.cycle_row(db, pid)
            if data.reason_detail and not cycle['template_id'].endswith('-v23'):
                raise AppError(422,'PLAN_CONTRACT_VERSION','主动休息原因用于新版槽位记录。')
            try:dt = date.fromisoformat(data.slot_id.split(':', 1)[0])
            except ValueError:raise AppError(422, 'SLOT_NOT_FOUND', '槽位日期无效。') from None
            if not date.fromisoformat(cycle['start_date']) <= dt <= date.fromisoformat(cycle['end_date']):
                raise AppError(422, 'SLOT_NOT_FOUND', '槽位不属于该周期。')
            today = self.store.now().astimezone(ZoneInfo(cycle['timezone'])).date()
            if dt > today:raise AppError(422, 'FUTURE_DATE', '不能预先填写未来槽位的执行事实。')
            version, day = self.assignment(db, pid, str(dt))
            item = next((i for i in day['items'] if i['slot_id']==data.slot_id),None)
            if not item or item['kind'] == 'rest':
                raise AppError(422, 'SLOT_NOT_FOUND', '该槽位不是可执行任务；休息无需自动打卡。')
            if version != data.assigned_plan_version:
                raise AppError(409, 'PLAN_VERSION_CONFLICT', '记录必须绑定该日实际生效的版本。')
            effective_at = next(p['effective_from'] for p in publication_timeline(db, pid) if p['version'] == version)
            if data.observed_at and data.observed_at < datetime.fromisoformat(effective_at):
                raise AppError(422, 'EXECUTION_TIME_INVALID', '该时间早于槽位所属版本生效时间。')
            if cycle['close_cutoff_at'] and dt > datetime.fromisoformat(cycle['close_cutoff_at']).astimezone(ZoneInfo(cycle['timezone'])).date():
                raise AppError(422, 'CYCLE_ENDED', '提前结束后的日期不再是执行任务。')
            if data.observed_at and (data.observed_at.astimezone(ZoneInfo(cycle['timezone'])).date() != dt
                                    or data.observed_at > self.store.now()
                                    or (cycle['close_cutoff_at'] and data.observed_at > datetime.fromisoformat(cycle['close_cutoff_at']))):
                raise AppError(422, 'EXECUTION_TIME_INVALID', '发生时间不在该槽位有效范围内。')
            prior = db.execute('SELECT * FROM slot_execution_events WHERE plan_id=? AND slot_id=? ORDER BY revision DESC LIMIT 1', (pid, data.slot_id)).fetchone()
            revision = prior['revision'] if prior else 0
            if revision != data.expected_revision:raise AppError(409, 'LOG_CONFLICT', '执行记录已改变，请刷新。')
            values = (str(uuid5(NAMESPACE_URL, pid+'/'+data.slot_id)), pid, data.slot_id, version, revision+1,
                      data.status, data.actual_minutes, data.difficulty, data.reason_code, data.feedback,
                      self.store.now().astimezone(timezone.utc).isoformat(), data.source, op['id'],
                      data.observed_at.isoformat() if data.observed_at else None, revision or None)
            cursor = db.execute('''INSERT INTO slot_execution_events(record_id,plan_id,slot_id,assigned_plan_version,
                revision,status,actual_minutes,difficulty,reason_code,feedback,recorded_at,source,operation_id,observed_at,corrects_revision)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', values)
            if data.reason_detail:
                db.execute('UPDATE slot_execution_events SET reason_detail=? WHERE id=?',(data.reason_detail,cursor.lastrowid))
            event = dict(db.execute('SELECT * FROM slot_execution_events WHERE id=?', (cursor.lastrowid,)).fetchone())
            self.repo.finish_operation(db, op['id'], {'event_id': event['id']})
        return self.get(pid) | {'execution_record': event}

    def summary(self, db, pid, facts):
        plan = db.execute('SELECT published_version FROM plans WHERE id=?', (pid,)).fetchone()
        if plan['published_version'] is None:raise AppError(409, 'PLAN_NOT_PUBLISHED', '请先批准计划。')
        draft = json.loads(db.execute('SELECT body FROM plan_versions WHERE plan_id=? AND version=?', (pid, plan['published_version'])).fetchone()[0])
        latest = {e['slot_id']: e for e in facts['execution']}
        due, future, rests = [], [], 0
        for day in draft['days']:
            version, assigned = self.assignment(db, pid, day['date'])
            if all(i['kind']=='rest' for i in assigned['items']):rests += 1;continue
            for item in assigned['items']:
                if item['kind']=='rest':continue
                slot = item | {'assigned_plan_version': version}
                (due if day['date'] <= facts['cutoff_date'] else future).append(slot)
        counts = {s: 0 for s in ('completed', 'partial', 'skipped', 'not_recorded')}
        difficulties = {s: 0 for s in ('easy', 'appropriate', 'hard', 'unset')}
        reasons = {s: 0 for s in ('time_shortage', 'fatigue', 'pain_or_discomfort', 'other', 'unknown', 'unset')}
        if draft.get('contract_version')=='planning-v2.3':reasons['active_rest']=0
        minutes, flags = [], set()
        for slot in due:
            event = latest.get(slot['slot_id'])
            status = event['status'] if event else 'not_recorded'
            counts[status] += 1
            difficulties[(event['difficulty'] if event else None) or 'unset'] += 1
            reasons[((event.get('reason_detail') or event['reason_code']) if event else None) or 'unset'] += 1
            if event and event['actual_minutes'] is not None:minutes.append(event['actual_minutes'])
            if event and event['reason_code'] == 'pain_or_discomfort':flags.add('pain_or_discomfort')
            if event and event['feedback'] and event['reason_code'] in (None, 'unknown', 'other') and not event.get('reason_detail'):
                flags.add('unstructured_feedback_requires_review')
        recorded = len(due)-counts['not_recorded']
        gaps = []
        if counts['not_recorded']:gaps.append('unrecorded_slots')
        if len(minutes) < len(due):gaps.append('unknown_minutes')
        if any(v['missing_days'] for v in facts['health_window']['metrics'].values()):gaps.append('health_data_incomplete')
        closed_early = self.repo.cycle_row(db, pid)['close_reason'] == 'early_end'
        result=dict(previous_plan_id=pid, previous_plan_version=plan['published_version'],
                    publication_timeline_digest=self.repo.digest(facts['publications']),
                    execution_watermark=max((e['id'] for e in facts['execution']), default=0),
                    full_window_actionable_slots=len(due)+len(future), elapsed_actionable_slots=len(due),
                    future_slots=0 if closed_early else len(future),
                    ended_early_remaining_slots=len(future) if closed_early else 0,
                    rest_days=rests, status_counts=counts,
                    coverage=recorded/len(due) if due else None,
                    reported_completion_of_planned=counts['completed']/len(due) if due else None,
                    completion_among_reported=counts['completed']/recorded if recorded else None,
                    observed_minutes_sum=sum(minutes) if minutes else None,
                    minutes_observed_slots=len(minutes), minutes_unknown_slots=len(due)-len(minutes),
                    difficulty_counts=difficulties, reason_counts=reasons,
                    health_windows=[facts['health_window']], user_feedback_refs=[e['id'] for e in latest.values() if e['feedback']],
                    data_gaps=gaps, safety_review_flags=sorted(flags))
        if 'nutrition_records' in facts:result['nutrition_observations']=facts['nutrition_records']
        if 'training_records' in facts:result['training_observations']=facts['training_records']
        return result

    def review(self, pid, data):
        if data.explain and self.repo.cycle(pid)['template_id'].endswith('-v23'):
            report=self.review(pid,data.model_copy(update={'explain':False}))
            return self.explain_review(pid,report['review_id'],data.retry_explanation)
        payload = data.model_dump(mode='json', exclude={'idempotency_key','explain','retry_explanation'})
        kind = 'review_final' if data.mode == 'final' else 'review_interim'
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT * FROM planning_operations WHERE user_id=1 AND kind=? AND request_key=?', (kind, str(data.idempotency_key))).fetchone()
            if old:
                if old['plan_id'] != pid or old['payload_hash'] != self.repo.digest(payload):raise AppError(409, 'IDEMPOTENCY_CONFLICT', '复盘编号冲突。')
                rid = json.loads(old['result_refs'])['review_id']
                return json.loads(db.execute('SELECT body FROM weekly_reviews WHERE id=?', (rid,)).fetchone()[0])
            facts, digest = review_inputs(self, db, pid)
            summary = self.summary(db, pid, facts)
            if data.feedback:
                summary['safety_review_flags'] = sorted(set(summary['safety_review_flags']) | {'unstructured_feedback_requires_review'})
            semantic = self.repo.digest({'source_digest': digest, 'payload': payload})
            prior = db.execute('SELECT * FROM planning_operations WHERE kind=? AND plan_id=? AND input_hash=?', (kind, pid, semantic)).fetchone() if data.mode == 'final' else None
            op, _ = self.repo.operation(db, kind, data.idempotency_key, payload, pid, None if prior else semantic)
            if prior:
                rid = json.loads(prior['result_refs'])['review_id']
                body = json.loads(db.execute('SELECT body FROM weekly_reviews WHERE id=?', (rid,)).fetchone()[0])
            else:
                rid = str(uuid4())
                version = db.execute('SELECT COUNT(*) FROM weekly_reviews WHERE plan_id=?', (pid,)).fetchone()[0]+1
                body = dict(contract_version='planning-v2.3' if str(self.repo.cycle_row(db,pid)['template_id']).endswith('-v23') else 'planning-v2.2', review_id=rid, review_version=version, plan_id=pid,
                            mode=data.mode, source_manifest_digest=digest, cutoff_at=self.repo.stamp(), summary=summary,
                            feedback=data.feedback, narrative=None,
                            note='只基于实际记录；缺失保持未知，调整候选须重新审阅，不自动增加强度。')
                db.execute('INSERT INTO weekly_reviews VALUES(?,?,?,?,NULL,?)', (rid, pid, str(data.idempotency_key), encode(body), self.repo.stamp()))
            self.repo.finish_operation(db, op['id'], {'review_id': rid})
        return body

    def explain_review(self,pid,rid,retry=False):
        from backend.observability.trace import CURRENT,RunTrace
        if CURRENT.get():return self._explain_review(pid,rid,retry)
        trace=RunTrace(self.planning.sink,self.planning.settings.synthetic);token=CURRENT.set(trace)
        trace.emit('plan_control','decision',plan_id=pid)
        try:
            result=self._explain_review(pid,rid,retry)
            trace.finish(200 if result.get('narrative_status')!='failed' else 503)
            return result
        except BaseException as exc:
            trace.finish(getattr(exc,'status',503),exc);raise
        finally:CURRENT.reset(token)

    def _explain_review(self,pid,rid,retry=False):
        from backend.planning.rich import ReviewExplanation
        from backend.memory.service import MemoryService
        from backend.observability.trace import CURRENT,span
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT body FROM weekly_reviews WHERE id=? AND plan_id=?',(rid,pid)).fetchone()
            if not row:raise AppError(404,'REVIEW_NOT_FOUND','复盘不存在。')
            body=json.loads(row[0]);facts,digest=review_inputs(self,db,pid)
            if digest!=body['source_manifest_digest']:raise AppError(409,'REVIEW_STALE','数据已改变，请重新复盘。')
            profile=self.repo.profile();epoch=MemoryService(self.store,self.planning.settings.synthetic).control(db)['epoch']
            prior_minutes=[];planned_ids=set()
            for i in range(7):
                dt=str(date.fromisoformat(facts['start_date'])+timedelta(days=i))
                _,assigned=self.assignment(db,pid,dt)
                prior_minutes.append(sum(item['minutes'] for item in assigned['items']))
                planned_ids.update(item['slot_id'] for item in assigned['items'] if item['kind']!='rest')
            payload={'review_id':rid,'digest':digest,'profile_version':profile['version'],'epoch':epoch}
            op,old=self.repo.operation(db,'review_explanation',uuid5(NAMESPACE_URL,rid+'/explanation'),payload,pid,call_limit=2)
            if old and op['calls_reserved']:
                if not retry or op['state']!='failed' or body.get('narrative_status')!='failed' or op['calls_reserved']>=2:return body
            calls=op['calls_reserved']+1
            db.execute("UPDATE planning_operations SET calls_reserved=?,call_limit=2,state='running' WHERE id=?",(calls,op['id']))
            body['narrative_status']='running'
            body.pop('narrative_error_code',None)
            db.execute('UPDATE weekly_reviews SET body=? WHERE id=?',(encode(body),rid))
        raw=None;usage=None;started=clock.perf_counter()
        try:
            from backend.planning.skills import SkillRegistry
            with span('plan_review',provider_real=not self.planning.provider.synthetic):
                raw,usage=self.planning.provider.explain_review(dict(summary=body['summary'],feedback=body['feedback'],
                    actual_records=facts['execution'],profile_scope={'version':profile['version'],'symptom_flags':profile.get('symptom_flags',[]),'confirmed_available_minutes':profile['available_minutes'],'prior_planned_minutes':prior_minutes},
                    skill=SkillRegistry().load('review').model_dump()))
            if CURRENT.get():CURRENT.get().usage(usage,not self.planning.provider.synthetic)
            narrative=ReviewExplanation.model_validate_json(raw) if isinstance(raw,str) else ReviewExplanation.model_validate(raw)
            records={e['slot_id']:e for e in facts['execution']}
            for a in narrative.proposed_adjustments:
                eligible_ids=planned_ids if a.reason=='missing_data' else set(records)
                if set(a.basis_slot_ids)-eligible_ids:raise AppError(422,'REVIEW_GROUNDING','调整引用了不存在的计划槽位或执行记录。')
                reasons=body['summary']['reason_counts']
                if a.reason in ('time_shortage','fatigue','pain_or_discomfort') and not reasons.get(a.reason):raise AppError(422,'REVIEW_GROUNDING','调整原因没有实际记录支持。')
                if a.reason in ('time_shortage','fatigue','pain_or_discomfort') and (not a.basis_slot_ids or any(records[s]['reason_code']!=a.reason for s in a.basis_slot_ids)):
                    raise AppError(422,'REVIEW_GROUNDING','调整引用的槽位没有对应原因记录。')
                if a.reason=='reported_easy' and not body['summary']['difficulty_counts']['easy']:raise AppError(422,'REVIEW_GROUNDING','没有过于简单的实际反馈。')
                if body['summary']['safety_review_flags'] and a.change!='seek_review':raise AppError(422,'REVIEW_GROUNDING','安全不确定性需复核，不能直接调整负荷。')
                if a.proposed_daily_minutes is not None:
                    if a.change!='reduce_workload' or any(type(n)is not int or n<0 or n>min(profile['available_minutes'][i],prior_minutes[i]) for i,n in enumerate(a.proposed_daily_minutes)):
                        raise AppError(422,'REVIEW_GROUNDING','候选时间调整必须为确认预算内的减负建议。')
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                if review_inputs(self,db,pid)[1]!=digest or self.repo.profile()['version']!=profile['version'] or MemoryService(self.store,self.planning.settings.synthetic).control(db)['epoch']!=epoch:
                    raise AppError(409,'REVIEW_STALE','解释期间资料改变，旧解释不能使用。')
                body.update(narrative=narrative.model_dump(mode='json'),narrative_status='pending_human_review',scientific_review='pending')
                db.execute('UPDATE weekly_reviews SET body=? WHERE id=?',(encode(body),rid))
                self.repo.finish_operation(db,op['id'],{'review_id':rid})
            self.planning.record_attempt(pid,raw,usage,[],'accepted',clock.perf_counter()-started,[],calls-1,contract_version='planning-v2.3-review',operation_id=op['id'])
        except Exception as exc:
            if CURRENT.get() and usage is None:CURRENT.get().usage(getattr(exc,'usage',None),not self.planning.provider.synthetic)
            body.update(narrative=None,narrative_status='failed',narrative_error_code=getattr(exc,'code','REVIEW_EXPLANATION_FAILED'))
            with self.store.connect() as db:
                db.execute('UPDATE weekly_reviews SET body=? WHERE id=?',(encode(body),rid))
                self.repo.finish_operation(db,op['id'],{'review_id':rid},'failed' if usage is not None else 'unknown')
            self.planning.record_attempt(pid,raw,usage,[], 'provider_failed' if usage is None else 'rejected',clock.perf_counter()-started,[],0,contract_version='planning-v2.3-review',operation_id=op['id'])
        return body

    def close(self, pid, data):
        if data.prepare_next:
            closed=self.close(pid,data.model_copy(update={'prepare_next':False}))
            return self.prepare_successor(pid,data.idempotency_key)|{'closed_cycle':closed}
        payload = data.model_dump(mode='json', exclude={'idempotency_key','prepare_next'})
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            from backend.tasks.context import guard
            guard(db)
            op, old = self.repo.operation(db, 'close', data.idempotency_key, payload, pid)
            if old:return self.get(pid)
            cycle = self.repo.cycle_row(db, pid)
            if cycle['revision'] != data.expected_cycle_revision:raise AppError(409, 'PLAN_VERSION_CONFLICT', '周期状态已改变。')
            review = db.execute('SELECT body FROM weekly_reviews WHERE id=? AND plan_id=?', (str(data.final_review_id), pid)).fetchone()
            if not review or json.loads(review[0]).get('mode') != 'final':raise AppError(422, 'FINAL_REVIEW_REQUIRED', '请先生成当前数据的最终复盘。')
            body = json.loads(review[0])
            _, digest = review_inputs(self, db, pid)
            if digest != body['source_manifest_digest']:raise AppError(409, 'REVIEW_STALE', '复盘后数据有变化，请重新复盘。')
            if body['summary']['data_gaps'] and not data.missing_data_acknowledged:
                raise AppError(422, 'PLAN_REVIEW_REQUIRED', '请确认当前复盘的数据缺口。')
            now = self.store.now()
            start, end = window_bounds(cycle)
            if now < start:raise AppError(409, 'CYCLE_NOT_STARTED', '周期尚未开始。')
            if cycle['phase'] != 'closed' and now < end and data.close_reason != 'early_end':
                raise AppError(422, 'EARLY_END_CONFIRMATION_REQUIRED', '提前结束必须明确确认。')
            db.execute('''UPDATE rolling_cycles SET phase='closed',revision=revision+1,final_review_id=?,
                closed_at=COALESCE(closed_at,?),close_cutoff_at=COALESCE(close_cutoff_at,?),
                close_reason=COALESCE(close_reason,?),updated_at=? WHERE plan_id=?''',
                (str(data.final_review_id), self.repo.stamp(), self.repo.stamp(), data.close_reason, self.repo.stamp(), pid))
            self.repo.finish_operation(db, op['id'], {'review_id': str(data.final_review_id)}, 'succeeded')
            db.execute('UPDATE planning_operations SET audit_metadata=? WHERE id=?',
                (encode({'previous_phase': cycle['phase'], 'previous_review_id': cycle['final_review_id']}), op['id']))
        return self.get(pid)

    def prepare_successor(self,pid,close_key):
        """Only an explicitly confirmed close requests this; approval stays separate."""
        with self.store.connect() as db:
            op=db.execute("SELECT * FROM planning_operations WHERE kind='close' AND request_key=? AND plan_id=?",(str(close_key),pid)).fetchone()
            if not op or op['state']!='succeeded':raise AppError(409,'PREVIOUS_CYCLE_OPEN','尚未确认结束。')
            previous=self.repo.cycle_row(db,pid)
            if previous['phase']!='closed':raise AppError(409,'PREVIOUS_CYCLE_OPEN','尚未结束。')
            gid=db.execute('SELECT goal_id FROM plans WHERE id=?',(pid,)).fetchone()[0]
        start=max(date.fromisoformat(previous['end_date'])+timedelta(days=1),self.store.now().astimezone(ZoneInfo(previous['timezone'])).date())
        key=uuid5(NAMESPACE_URL,op['id']+'/next-cycle')
        error=None
        try:
            next_cycle=self.start(StartCycle(
                goal_id=gid,idempotency_key=key,start_date=start,timezone=previous['timezone'],
                previous_plan_id=pid,confirmed_review_id=previous['final_review_id']))
        except AppError as exc:
            error=exc.code
            with self.store.connect() as db:
                row=db.execute('SELECT plan_id FROM rolling_cycles WHERE previous_plan_id=?',(pid,)).fetchone()
            next_cycle=self.get(row[0]) if row else None
        with self.store.connect() as db:
            refs=json.loads(op['result_refs'])|{'next_plan_id':next_cycle['id'] if next_cycle else None}
            db.execute('UPDATE planning_operations SET result_refs=? WHERE id=?',(encode(refs),op['id']))
        return dict(next_plan_id=next_cycle['id'] if next_cycle else None,next_cycle=next_cycle,next_error=error)
