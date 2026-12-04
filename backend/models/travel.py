from typing import Literal
from uuid import UUID
from pydantic import Field
from backend.models.schemas import Schema,Scope
from backend.services.travel_config import City

class StartTrip(Schema):
    route_id: str=Field(min_length=1,max_length=60,pattern=r'^[a-z][a-z0-9_]*$')
    request_id: UUID
class DemoSteps(Schema):
    steps: int=Field(ge=0,le=1000000,strict=True)
class RouteView(Schema):
    id: str
    name: str
    origin: City
    stops: list[City]
    steps_per_waypoint: int
    city_reward: int
    destination_reward: int
class TripView(Schema):
    id: UUID
    route: RouteView
    started_at: str
    start_day: str
    timezone: str
    start_steps: int | None
    status: Literal['active','completed']
    eligible_steps: int
    completed_nodes: int
    completed_at: str | None
    current_node: str | None
    node_progress: int
    total_target: int
class CityView(City):
    unlocked: bool
    unlocked_at: str | None
class TravelEvent(Schema):
    id: int
    trip_id: UUID
    kind: Literal['started','city','completed']
    node_index: int
    city_id: str | None
    created_at: str
    reward: int
    eligible_steps: int
class Diary(Schema):
    available: Literal[False]=False
    message: str='AI旅行日记暂未开放，旅行事件已保存。'
class TravelSummary(Schema):
    scope: Scope
    is_demo: bool
    unlocked: bool
    balance: int
    today: str
    today_steps: int | None
    routes: list[RouteView]
    current: TripView | None
    cities: list[CityView]
    history: list[TripView]
    events: list[TravelEvent]
    diary: Diary
class StartResult(Schema):
    trip_id: UUID
    replayed: bool
    travel: TravelSummary
