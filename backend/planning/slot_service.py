"""V2.1 service extension using existing attempts, versions and workflow tables."""
import time
from backend.errors import AppError
from backend.observability.trace import CURRENT, span, emit
from backend.planning.models import SlotOutput
from backend.planning.contract import ContractError
from backend.planning.repository import encode
from backend.planning import structured as v21


class SlotPlanningMixin:
    def store_slot_version(self,pid,output,ctx,version,feedback=''):
        result=v21.assess(output,ctx)
        if result['hard_errors']:raise ContractError(result['hard_errors'])
        draft=v21.assemble(output,ctx);draft.review=result
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE');row=self.check_current(pid,db)
            if row['version']!=version-1 or row['status'] in ('published','cancelled','rejected'):
                raise AppError(409,'PLAN_VERSION_CONFLICT','版本或状态已改变。')
            db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)',(pid,version,encode(draft.model_dump()),feedback,self.repo.stamp()))
            db.execute('UPDATE plans SET version=?,status=?,error_code=NULL WHERE id=?',(version,result['status'],pid))
        return result

    def generate_slots(self,pid):
        ctx=self.context(pid);request=None;previous=None
        if not ctx['evidence']:
            raise AppError(422,'PLAN_EVIDENCE_REQUIRED','没有可靠资料；没有调用模型。')
        topics={e.get('topic') for e in ctx['evidence']}
        if any(('nutrition' if s['kind']=='diet' else 'activity') not in topics for s in v21.layout(ctx) if s['minutes']):
            raise AppError(422,'PLAN_EVIDENCE_REQUIRED','缺少槽位对应资料，未调用模型。')
        for attempt in range(2):
            start=time.perf_counter();raw=None;usage=None;repairs=[]
            try:
                with span('llm',provider_real=not self.provider.synthetic):
                    raw,usage=self.provider.generate(ctx,request)
                if CURRENT.get():CURRENT.get().usage(usage,not self.provider.synthetic)
            except Exception as exc:
                local=getattr(exc,'code','') in ('LOCAL_CONTEXT_BUDGET','MODEL_NOT_CONFIGURED','CONTEXT_BUDGET_EXCEEDED')
                usage=getattr(exc,'usage',None)
                if CURRENT.get() and not local:CURRENT.get().usage(usage,not self.provider.synthetic)
                self.record_attempt(pid,getattr(exc,'raw_output',None),usage,
                    [v21.issue('$',getattr(exc,'code','provider'),'response','local_not_sent' if local else 'http_attempt_failed')],
                    'local_blocked' if local else 'provider_failed',time.perf_counter()-start,[],attempt)
                raise
            try:
                patch,repairs=v21.parse_output(raw)
                output=v21.merge_patch(previous,patch,request['slot_ids']) if request else patch
                assessment=v21.assess(output,ctx)
                errors=assessment['hard_errors'] or assessment['review_issues']
                # At most one targeted correction. Unknown IDs/semantics stay in review
                # if still unresolved; hard failures never become executable drafts.
                if errors and attempt==0 and (assessment['hard_errors'] or any(e.get('slot_id') for e in errors)):
                    self.record_attempt(pid,raw,usage,errors,'rejected' if assessment['hard_errors'] else 'review_required',time.perf_counter()-start,repairs,attempt)
                    previous=None if any(e['rule']=='slot_completeness' for e in assessment['hard_errors']) else output
                    request=v21.correction_payload(output,errors,ctx)
                    continue
                if assessment['hard_errors']:raise ContractError(assessment['hard_errors'])
            except ContractError as exc:
                self.record_attempt(pid,raw,usage,exc.errors,'rejected',time.perf_counter()-start,repairs,attempt)
                if attempt:raise AppError(422,'PLAN_VALIDATION','槽位仍不满足硬约束；已停止，原始尝试已保留。') from None
                previous=None;request=v21.correction_payload(raw,exc.errors,ctx);continue
            self.record_attempt(pid,raw,usage,assessment['review_issues'],
                'review_required' if assessment['review_issues'] else 'accepted',time.perf_counter()-start,repairs,attempt)
            self.store_slot_version(pid,output,ctx,1)
            emit('validation','result',plan_status=assessment['status'])
            return

    def check_slot_draft(self,draft,ctx,approval=False):
        output=SlotOutput(selections=draft.selections or [])
        assessment=v21.assess(output,ctx)
        if assessment['hard_errors']:raise AppError(422,'PLAN_VALIDATION','结构化槽位违反硬约束。')
        canonical=v21.assemble(output,ctx)
        # Do not trust client metadata, rendered text, dates, times, or forged review verdicts.
        if draft.model_dump(exclude={'review'})!=canonical.model_dump(exclude={'review'}):
            raise AppError(422,'PLAN_RENDER_CONFLICT','日程与结构化选择不一致，请使用槽位编辑。')
        if approval and assessment['review_issues']:
            raise AppError(422,'PLAN_SEMANTIC_REVIEW','尚有未解决复核项，不能批准。请修正槽位选择或自由文本。')
        return assessment

    def edit_slots(self,pid,data):
        ctx=self.context(pid);current=self.get(pid)
        if not current['draft'] or current['draft'].get('contract_version')!=v21.VERSION:
            raise AppError(422,'PLAN_CONTRACT_VERSION','旧版本计划请使用原编辑接口。')
        if current['status'] not in ('awaiting_approval','needs_review','paused'):
            raise AppError(409,'PLAN_VERSION_CONFLICT','当前状态不能编辑。')
        try:
            with self.lease(pid):self.store_slot_version(pid,data.output,ctx,data.version+1,data.feedback)
        except ContractError:raise AppError(422,'PLAN_VALIDATION','槽位违反硬约束，修改未保存。') from None
        return self.get(pid)
