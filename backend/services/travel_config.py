from functools import lru_cache
from pathlib import Path
from typing import Literal
from datetime import date
import yaml
from pydantic import BaseModel,ConfigDict,Field,model_validator
from backend.services.shop_config import catalog

class City(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id: str=Field(pattern=r'^[a-z][a-z0-9_]*$')
    name: str
    province: str
    badge: str
    description: str
    source_title: str
    source_url: str=Field(pattern=r'^https://[^/]+\.gov\.cn/')
    reviewed_on: date
class Route(BaseModel):
    model_config=ConfigDict(extra='forbid')
    id: str=Field(pattern=r'^[a-z][a-z0-9_]*$')
    name: str
    origin: str
    stops: list[str]=Field(min_length=1,max_length=20)
class TravelConfig(BaseModel):
    cities: list[City]
    routes: list[Route]=Field(min_length=1)
    steps_per_waypoint: int=Field(gt=0,strict=True)
    city_reward: int=Field(ge=0,strict=True)
    destination_reward: int=Field(ge=0,strict=True)
    unlock_stage: Literal['adult']
    start_day_policy: Literal['snapshot_delta_if_known']
    @model_validator(mode='after')
    def references(self):
        ids={c.id for c in self.cities}
        if len(ids)!=len(self.cities) or len({r.id for r in self.routes})!=len(self.routes):raise ValueError('Duplicate city/route')
        for route in self.routes:
            if route.origin not in ids or not set(route.stops)<=ids or len(set([route.origin,*route.stops]))!=len(route.stops)+1:raise ValueError('Invalid route city sequence')
        return self

@lru_cache(maxsize=1)
def travel_config():
    data=yaml.safe_load((Path(__file__).resolve().parents[2]/'config/game.yaml').read_text())
    cfg=TravelConfig(**data['travel_catalog'],steps_per_waypoint=data['travel']['steps_per_waypoint'],
        city_reward=data['coins']['achievements']['first_unlock_each_city'],destination_reward=data['coins']['achievements']['first_trip_destination'],
        unlock_stage=data['travel']['unlock_stage'],start_day_policy=data['travel']['start_day_policy'])
    if not all(p.city_id is None or p.city_id in {c.id for c in cfg.cities} for p in catalog().products):raise ValueError('Unknown souvenir city')
    return cfg
