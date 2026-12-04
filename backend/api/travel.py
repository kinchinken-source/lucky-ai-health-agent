from fastapi import APIRouter
from backend.models.schemas import Scope
from backend.models.travel import StartTrip,StartResult,DemoSteps,TravelSummary,Diary
from backend.services.game import GameService
from backend.services.travel import TravelService

def travel_router(store):
    router=APIRouter(prefix='/api')
    @router.get('/travel',response_model=TravelSummary)
    def travel(scope:Scope='real'):
        return TravelService(GameService(store)).summary(scope)
    @router.post('/travel/trips',response_model=StartResult)
    def start(data:StartTrip,scope:Scope='real'):
        return TravelService(GameService(store)).start(scope,data)
    @router.post('/game/demo/steps',response_model=TravelSummary)
    def steps(data:DemoSteps):
        return TravelService(GameService(store)).demo_steps(data)
    @router.get('/travel/diary',response_model=Diary)
    def diary():
        return Diary()
    return router
