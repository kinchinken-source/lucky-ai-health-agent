from typing import Literal
from uuid import UUID
from pydantic import Field,model_validator
from fastapi import APIRouter
from backend.models.schemas import Schema,ChatInput
from backend.planning.models import StartCycle,GenerateV22,ReviewV22,CloseCycle
from backend.planning.intake import ConfirmIntake
from backend.planning.agent_tools import ResearchArguments

class TaskRequest(Schema):
 idempotency_key:UUID
 kind:Literal['chat','start_cycle','plan_generate','intake_confirm','research','review','close_cycle']
 payload:dict
 @model_validator(mode='after')
 def validate_payload(self):
  data=self.payload.copy()
  if self.kind in ('plan_generate','review','intake_confirm','close_cycle'):
   key='intake_id' if self.kind=='intake_confirm' else 'plan_id';UUID(str(data.pop(key,None)))
  model={'chat':ChatInput,'start_cycle':StartCycle,'plan_generate':GenerateV22,'review':ReviewV22,'intake_confirm':ConfirmIntake,'close_cycle':CloseCycle,'research':ResearchArguments}[self.kind]
  validated=model.model_validate(data).model_dump(mode='json')
  if self.kind in ('plan_generate','review','intake_confirm','close_cycle'):validated[key]=str(self.payload[key])
  self.payload=validated;return self


def router(repo):
 r=APIRouter(prefix='/api/tasks',tags=['durable-tasks'])
 @r.post('',status_code=202)
 def submit(data:TaskRequest):return repo.submit(data.kind,data.payload,str(data.idempotency_key))
 @r.get('')
 def listing():
  result=dict(tasks=repo.list(),identity_scope='local_single_user_database',worker_process_required=True)
  heartbeat=getattr(repo,'worker_heartbeat_path',None)
  if heartbeat:
   import time
   result['worker_online']=heartbeat.exists() and time.time()-heartbeat.stat().st_mtime<8
  return result
 @r.get('/{task_id}')
 def get(task_id:UUID):return repo.get(str(task_id))
 @r.post('/{task_id}/resume')
 def resume(task_id:UUID):return repo.resume(str(task_id))
 @r.post('/{task_id}/cancel')
 def cancel(task_id:UUID):return repo.cancel(str(task_id))
 return r
