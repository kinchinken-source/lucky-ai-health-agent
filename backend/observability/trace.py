"""Metadata-only JSONL. No prompt, arguments, results, exception messages or reasoning.

A ContextVar isolates concurrent requests; to_thread inherits it. The sink is not
an execution checkpoint. Disk failure is explicit via a response header/counter,
never a reason to repeat an already committed business operation.
"""
import asyncio
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4, UUID
from backend.errors import AppError
from pydantic import ValidationError
from backend.agent.tools import DESCRIPTIONS

CURRENT = ContextVar('lucky_trace', default=None)
PARENT_RUN_ID = ContextVar('lucky_parent_run_id', default=None)
TOOLS = frozenset(DESCRIPTIONS) | {'search_health_knowledge','get_planning_context','propose_plan','get_nutrition_summary','get_health_insights','research_literature'}
CODES = frozenset(('TASK_FAILED','TASK_QUEUE_FULL','TASK_TIMEOUT','TASK_CANCELLED','TASK_LEASE_LOST','TASK_INPUT_CHANGED','PROVIDER_OUTCOME_UNKNOWN','PROVIDER_CIRCUIT_OPEN','ADMISSION_QUEUE_FULL','ADMISSION_TIMEOUT','RATE_LIMITED','INTAKE_NOT_FOUND','INTAKE_STALE','INTAKE_INFORMATION_REQUIRED','INTAKE_CONFLICT',
    'MEMORY_GOAL_CONFLICT','REVIEW_GROUNDING','REVIEW_EXPLANATION_FAILED','RESEARCH_PRIVACY','LITERATURE_UNAVAILABLE',
    'FOOD_NOT_FOUND','NUTRITION_WINDOW','FUTURE_DATE','CYCLE_NOT_FOUND','CYCLE_START_EXPIRED','CYCLE_BUSY','CYCLE_OVERLAP','CYCLE_EXISTS','CYCLE_ENDED',
    'CYCLE_WINDOW_FROZEN','CYCLE_NO_FUTURE_SLOTS','PREVIOUS_CYCLE_OPEN','PREDECESSOR_REQUIRED','REVIEW_STALE',
    'FINAL_REVIEW_REQUIRED','EARLY_END_CONFIRMATION_REQUIRED','CYCLE_NOT_STARTED','SLOT_NOT_FOUND',
    'EXECUTION_TIME_INVALID','PLAN_REQUEST_BUDGET','PLAN_INFORMATION_REQUIRED','PLAN_REQUIRES_REVIEW',
    'IDEMPOTENCY_CONFLICT','PLANNING_MODE_CONFLICT','LEGACY_RECONCILIATION_REQUIRED','OPERATION_NOT_FOUND',
    'PLAN_NOT_FOUND','PLAN_NOT_PUBLISHED','LOG_CONFLICT','PLAN_TERMINAL','UNKNOWN_REQUEST_OUTCOME',
    'LOCAL_CONTEXT_BUDGET','PLAN_SEMANTIC_REVIEW','PLAN_RENDER_CONFLICT','PLAN_CONTRACT_VERSION','PLAN_EVIDENCE_REQUIRED','MODEL_OUTPUT_INCOMPLETE','MODEL_RATE_LIMIT','MODEL_UPSTREAM','VALIDATION_ERROR','UNKNOWN_TOOL','INVALID_TOOL_ARGUMENTS','TOOL_TIMEOUT',
    'TOOL_FAILED','TOOL_NOT_NEEDED','KNOWLEDGE_BUSY','KNOWLEDGE_UNAVAILABLE','MODEL_TIMEOUT',
    'MODEL_CONNECTION','MODEL_UNAVAILABLE','MODEL_NOT_CONFIGURED','INVALID_TOOL_CALL',
    'EMPTY_MODEL_REPLY','TOOL_LIMIT','AGENT_TIMEOUT','CONTEXT_CHANGED','CONTEXT_TOO_LARGE','CONTEXT_BUDGET_EXCEEDED',
    'CONTEXT_TOOL_TOO_LARGE','CONVERSATION_BUSY','CONVERSATION_NOT_FOUND','DATABASE_UNAVAILABLE',
    'INTERNAL_ERROR','CANCELLED','HTTP_ERROR','UNKNOWN_ERROR','INVALID_MODEL_RESPONSE',
    'PLAN_BUSY','PLAN_FAILED','PLAN_STALE','PLAN_VERSION_CONFLICT','PLAN_VALIDATION','PLAN_REVIEW_REQUIRED'))
NUMERIC = frozenset(('duration_ms','http_status','upstream_status','input_estimate','memory_count','history_messages',
    'summarized_messages','prompt_tokens','completion_tokens','total_tokens','model_requests',
    'known_total_tokens','unknown_usage_requests','evidence_count','call_count','used','limit',
    'cache_hit','executed','persisted','synthetic','usage_known','provider_real','policy_enabled','cost_cny_estimate'))
ENUMS = {
    'plan_action': {'start','approve','resume','cancel','reject','pause'},
    'plan_status': {'running','awaiting_approval','needs_review','needs_information','published','paused','cancelled','rejected','failed'},
    'operation': {'context_summary','chat_turn','plan_publish'},
    'tool': TOOLS | {'unknown'},
    'error_code': CODES,
    'error_class': {'validation','permission','database','timeout','cancelled','budget','provider','conflict','internal','dependency'},
    'outcome': {'succeeded','degraded','failed','rejected','timed_out','cancelled'},
    'policy': {'default','memory_only'},
    'evidence_status': {'not_requested','cited','insufficient','unavailable','invalid_citation','needs_review'},
}


def error_info(exc):
    if isinstance(exc, asyncio.CancelledError): return 'CANCELLED','cancelled'
    if isinstance(exc, TimeoutError): return 'TOOL_TIMEOUT','timeout'
    if isinstance(exc, ValidationError):return 'INVALID_TOOL_ARGUMENTS','validation'
    if isinstance(exc, sqlite3.Error): return 'DATABASE_UNAVAILABLE','database'
    code=exc.code if isinstance(exc,AppError) and exc.code in CODES else 'INTERNAL_ERROR'
    return code, category(code)


def category(code):
    if 'TIMEOUT' in code:return 'timeout'
    if code in ('PLAN_REQUEST_BUDGET','LOCAL_CONTEXT_BUDGET','TOOL_LIMIT','CONTEXT_TOO_LARGE','CONTEXT_BUDGET_EXCEEDED','CONTEXT_TOOL_TOO_LARGE'):return 'budget'
    if code in ('UNKNOWN_TOOL','TOOL_NOT_NEEDED'):return 'permission'
    if code.startswith('MODEL_') or code in ('EMPTY_MODEL_REPLY','INVALID_MODEL_RESPONSE'):return 'provider'
    if code in ('INVALID_TOOL_ARGUMENTS','INVALID_TOOL_CALL','VALIDATION_ERROR'):return 'validation'
    if code.startswith('DATABASE'):return 'database'
    if code in ('CONTEXT_CHANGED','CONVERSATION_BUSY','PLAN_BUSY','PLAN_STALE','PLAN_VERSION_CONFLICT'):return 'conflict'
    if code in ('IDEMPOTENCY_CONFLICT','PLANNING_MODE_CONFLICT','REVIEW_STALE','CYCLE_BUSY','CYCLE_EXISTS','CYCLE_OVERLAP','PREVIOUS_CYCLE_OPEN'):return 'conflict'
    if code in ('CYCLE_START_EXPIRED','CYCLE_WINDOW_FROZEN','CYCLE_ENDED','CYCLE_NO_FUTURE_SLOTS',
                'PLAN_INFORMATION_REQUIRED','PLAN_REQUIRES_REVIEW','EARLY_END_CONFIRMATION_REQUIRED',
                'FINAL_REVIEW_REQUIRED','SLOT_NOT_FOUND','EXECUTION_TIME_INVALID'):return 'validation'
    if code in ('PLAN_VALIDATION','PLAN_REVIEW_REQUIRED'):return 'validation'
    if code in ('KNOWLEDGE_BUSY','KNOWLEDGE_UNAVAILABLE','TOOL_FAILED'):return 'dependency'
    return 'internal'


class JsonlSink:
    def __init__(self, path):
        self.path=Path(path);self.lock=threading.Lock();self.failures=0

    def write(self, event):
        payload=(json.dumps(event,ensure_ascii=False,separators=(',',':'))+'\n').encode()
        try:
            with self.lock:
                self.path.parent.mkdir(parents=True,exist_ok=True)
                from backend.release.logs import managed,append
                if managed(self.path):
                    append(self.path,payload)
                    return True
                fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600)
                try:
                    # Single small append; no interleaving across workers on local filesystems.
                    if os.write(fd,payload)!=len(payload):raise OSError('short write')
                finally:os.close(fd)
            return True
        except OSError:
            self.failures+=1
            return False


class RunTrace:
    def __init__(self,sink,synthetic=False):
        self.run_id=str(uuid4());self.sink=sink;self.started=time.perf_counter()
        self.seq=0;self.finished=False;self.degraded=False;self.sink_ok=True
        self.known_tokens=0;self.unknown_usage=0;self.requests=0;self.persisted=False
        self.failure=None;self.lock=threading.RLock()
        self.emit('request','start',synthetic=synthetic)

    def emit(self,stage,event,**fields):
        # Only internal constant stage/event names may call this interface.
        if stage not in {'request','validation','history','context','policy','llm','tool','rag','result','persistence','budget',
                         'plan_collect','plan_research','research_routing','plan_draft','plan_validate','plan_approval','plan_publish','plan_control','plan_review'}:
            raise ValueError('Unknown trace stage')
        if event not in {'start','end','decision','result','error','terminal','usage'}:
            raise ValueError('Unknown trace event')
        safe={}
        for key,value in fields.items():
            if key in NUMERIC and isinstance(value,(int,float,bool)):safe[key]=value
            elif key in ENUMS and value in ENUMS[key]:safe[key]=value
            elif key in ('parent_run_id','plan_id','operation_id'):
                try:safe[key]=str(UUID(str(value)))
                except (ValueError,TypeError):pass
        with self.lock:
            if self.finished:return
            self.seq+=1
            record=dict(schema_version='lucky.trace.v1',run_id=self.run_id,seq=self.seq,
                        timestamp=datetime.now(timezone.utc).isoformat(),
                        elapsed_ms=round((time.perf_counter()-self.started)*1000,3),stage=stage,event=event,**safe)
            self.sink_ok=self.sink.write(record) and self.sink_ok

    def usage(self,usage,real):
        if isinstance(usage,dict) and usage.get('replayed'):
            self.emit('llm','usage',usage_known=True,provider_real=real,cache_hit=True,model_requests=0)
            return
        self.requests+=1
        known=isinstance(usage,dict) and all(isinstance(usage.get(k),int) and not isinstance(usage[k],bool) and usage[k]>=0
            for k in ('prompt_tokens','completion_tokens','total_tokens'))
        known=known and usage['total_tokens']==usage['prompt_tokens']+usage['completion_tokens']
        if known:self.known_tokens+=usage['total_tokens']
        else:self.unknown_usage+=1
        cost={}
        if known and real and usage.get('response_model')=='deepseek-flash':
            from backend.observability.pricing import estimate_cost
            cost={'cost_cny_estimate':estimate_cost(usage)}
        from backend.observability.performance import observe
        observe('usage',0,detail='deepseek' if real else 'fake',**cost,**({k:usage[k] for k in ('prompt_tokens','completion_tokens')} if known else {}))
        self.emit('llm','usage',usage_known=known,provider_real=real,**cost,
                  **({k:usage[k] for k in ('prompt_tokens','completion_tokens','total_tokens')} if known else {}))

    def fail(self,code):
        self.failure=code if code in CODES else 'UNKNOWN_ERROR'

    def finish(self,status=500,exc=None):
        with self.lock:
            if self.finished:return
            code,kind=error_info(exc) if exc else (self.failure,category(self.failure or ''))
            outcome=('cancelled' if isinstance(exc,asyncio.CancelledError) else 'timed_out' if kind=='timeout' else
                     'rejected' if 400<=status<500 else 'failed' if status>=500 or exc else
                     'degraded' if self.degraded else 'succeeded')
            self.emit('request','terminal',outcome=outcome,http_status=status,
                error_code=code,error_class=kind if code else None,
                duration_ms=round((time.perf_counter()-self.started)*1000,3),
                model_requests=self.requests,known_total_tokens=self.known_tokens,
                unknown_usage_requests=self.unknown_usage,persisted=self.persisted)
            self.finished=True


def emit(stage,event,**fields):
    trace=CURRENT.get()
    if trace:trace.emit(stage,event,**fields)


@contextmanager
def span(stage,**fields):
    started=time.perf_counter();status='ok';emit(stage,'start',**fields)
    try:yield
    except BaseException as exc:
        code,kind=error_info(exc)
        status='timeout' if kind=='timeout' else 'cancelled' if kind=='cancelled' else 'error'
        emit(stage,'error',error_code=code,error_class=kind,**fields)
        raise
    finally:
        elapsed=time.perf_counter()-started
        emit(stage,'end',duration_ms=round(elapsed*1000,3),**fields)
        from backend.observability.performance import observe
        if stage!='rag':observe(stage,elapsed,status=status)
