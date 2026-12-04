from typing import Literal
from pydantic import Field
from backend.models.schemas import Schema

Slot=Literal['diet','activity','style','routine','pet_event','travel_event','plan_preference','feedback_preference']
class MemoryCreate(Schema):
    slot: Slot
    content: str=Field(min_length=1,max_length=160)
class MemoryEdit(Schema):
    content: str=Field(min_length=1,max_length=160)
    version: int=Field(gt=0,strict=True)
class MemoryApproval(Schema):
    version: int=Field(gt=0,strict=True)
class MemoryView(Schema):
    id: str
    user_id: int
    kind: Literal['preference','event']
    slot: Slot
    content: str
    status: Literal['pending','active','superseded','deleted']
    source: str
    source_message_id: int | None
    conversation_id: str | None
    created_at: str
    updated_at: str
    expires_at: str
    version: int
    synthetic: bool
    expired: bool
    label: str
