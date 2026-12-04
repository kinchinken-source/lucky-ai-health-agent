from fastapi import APIRouter
from backend.models.schemas import Scope
from backend.models.commerce import ShopSummary,PurchaseInput,PurchaseResult
from backend.services.shop import ShopService

def commerce_router(store):
    router=APIRouter(prefix='/api')
    @router.get('/shop',response_model=ShopSummary)
    def shop(scope:Scope='real'):
        return ShopService(store).summary(scope)
    @router.post('/shop/purchases',response_model=PurchaseResult)
    def purchase(data:PurchaseInput,scope:Scope='real'):
        return ShopService(store).purchase(scope,data)
    return router
