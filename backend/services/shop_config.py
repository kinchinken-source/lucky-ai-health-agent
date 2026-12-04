from functools import lru_cache
from pathlib import Path
from typing import Literal
import yaml
from pydantic import BaseModel,ConfigDict,Field,model_validator

Category=Literal['food','toy','clothing','furniture','decor','souvenir']
class Product(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id: str=Field(pattern=r'^[a-z][a-z0-9_]{1,60}$')
    type: Category
    name: str=Field(min_length=1,max_length=60)
    price: int=Field(gt=0,strict=True)
    description: str=Field(min_length=1,max_length=300)
    icon: str=Field(min_length=1,max_length=30)
    repeatable: bool=Field(strict=True)
    city_id: str | None=None

class Catalog(BaseModel):
    products: list[Product]=Field(min_length=6)
    demo_coins: int=Field(ge=0,strict=True)
    @model_validator(mode='after')
    def unique(self):
        if len({p.id for p in self.products})!=len(self.products):raise ValueError('Duplicate product ID')
        if {p.type for p in self.products}!={'food','toy','clothing','furniture','decor','souvenir'}:raise ValueError('Missing category')
        if any(p.type=='souvenir' and not p.city_id for p in self.products):raise ValueError('Souvenir requires city')
        return self

@lru_cache(maxsize=1)
def catalog():
    data=yaml.safe_load((Path(__file__).resolve().parents[2]/'config/game.yaml').read_text())
    return Catalog(products=data['shop']['product_catalog'],demo_coins=data['phase3']['demo_coins'])
