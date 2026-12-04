from contextvars import ContextVar
from backend.errors import AppError
JOB=ContextVar('durable_job',default=None)


def guard(db):
 ctx=JOB.get()
 if not ctx:return
 row=db.execute('SELECT owner,fence,state,cancel_requested,lease_until FROM durable_tasks WHERE id=?',(ctx['id'],)).fetchone()
 import time
 reason='missing' if not row else 'owner' if row['owner']!=ctx['owner'] else 'fence' if row['fence']!=ctx['fence'] else 'state' if row['state']!='running' else None
 if reason:
  error=AppError(409,'TASK_LEASE_LOST','任务租约已失效，旧执行者停止写入。');error.reason=reason;raise error
 if row['cancel_requested']:raise AppError(409,'TASK_CANCELLED','任务已请求取消，不再执行新的副作用。')


def reusable_provider_response(db):
 ctx=JOB.get()
 return bool(ctx and db.execute("SELECT 1 FROM task_provider_calls WHERE task_id=? AND step=? AND state='completed'",(ctx['id'],ctx['step'])).fetchone())
