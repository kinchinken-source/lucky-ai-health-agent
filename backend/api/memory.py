from uuid import UUID
from fastapi import APIRouter, Query, Response
from backend.models.memory import MemoryCreate, MemoryEdit, MemoryApproval, MemoryView
from backend.memory.service import MemoryService

def memory_router(store, settings):
    router=APIRouter(prefix='/api/memories')
    service=MemoryService(store,settings.synthetic)
    @router.get('',response_model=list[MemoryView])
    def listing(include_history:bool=False):return service.list(include_history)
    @router.post('',response_model=MemoryView,status_code=201)
    def create(data:MemoryCreate):return service.change(slot=data.slot,content=data.content)
    @router.patch('/{memory_id}',response_model=MemoryView)
    def edit(memory_id:UUID,data:MemoryEdit):return service.change(str(memory_id),content=data.content,version=data.version)
    @router.post('/{memory_id}/approve',response_model=MemoryView)
    def approve(memory_id:UUID,data:MemoryApproval):return service.change(str(memory_id),approve=True,version=data.version)
    @router.delete('/{memory_id}',status_code=204)
    def delete(memory_id:UUID,version:int=Query(...,gt=0)):
        service.change(str(memory_id),delete=True,version=version)
        return Response(status_code=204)
    return router
