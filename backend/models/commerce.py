from uuid import UUID
from pydantic import Field
from backend.models.schemas import Schema,Scope
from backend.services.shop_config import Category

class PurchaseInput(Schema):
    item_id: str=Field(min_length=1,max_length=60,pattern=r'^[a-z][a-z0-9_]*$')
    request_id: UUID
class ProductView(Schema):
    item_id: str
    name: str
    category: Category
    price: int
    description: str
    icon: str
    repeatable: bool
    city_id: str | None
    unlocked: bool
    owned: int
    purchasable: bool
class InventoryItem(Schema):
    item_id: str
    quantity: int
    acquired_at: str
class PurchaseRecord(Schema):
    id: UUID
    request_id: UUID
    item_id: str
    item_name: str
    price: int
    created_at: str
class ShopSummary(Schema):
    scope: Scope
    is_demo: bool
    balance: int
    products: list[ProductView]
    inventory: list[InventoryItem]
    purchases: list[PurchaseRecord]
class PurchaseResult(Schema):
    purchase_id: UUID
    replayed: bool
    shop: ShopSummary
