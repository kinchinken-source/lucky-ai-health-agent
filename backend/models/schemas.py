from datetime import date as Date
from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Schema(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

class PetCreate(Schema):
    name: str = Field(min_length=1, max_length=30)
    species: Literal['cat', 'dog']

class Pet(PetCreate):
    id: int
    level: int
    total_xp: float
    stage: Literal['baby', 'youth', 'adult']
    appearance_stage: Literal['baby', 'youth', 'adult']
    mood: str

class PetResponse(Schema):
    pet: Pet | None

class DailyInput(Schema):
    date: Date
    steps: int | None = Field(default=None, ge=0, le=1000000, strict=True)
    active_kcal: float | None = Field(default=None, ge=0, le=100000, allow_inf_nan=False, strict=True)
    sleep_hours: float | None = Field(default=None, ge=0, le=24, allow_inf_nan=False, strict=True)
    source: Literal['manual', 'demo'] = 'manual'
    confirm_replace: bool = False

    @model_validator(mode='after')
    def not_empty(self):
        if self.steps is None and self.active_kcal is None and self.sleep_hours is None:
            raise ValueError('至少填写一项健康记录')
        return self

class DailyRecord(Schema):
    date: Date
    steps: int | None
    active_kcal: float | None
    sleep_hours: float | None
    source: Literal['manual', 'demo'] | None
    is_demo: bool
    recorded: bool

class HealthSummary(Schema):
    timezone: str
    today: Date
    days: list[DailyRecord]

class ChatInput(Schema):
    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=2000)

class ToolTrace(Schema):
    name: str
    status: Literal['ok', 'error']

class KnowledgeSource(Schema):
    id: str
    title: str
    organization: str
    url: str
    section: str
    published: str
    kb_version: str
    excerpt: str
    population: dict | None = None
    study_types: list[str] = Field(default_factory=list)
    content_scope: str | None = None
    full_text_obtained: bool | None = None
    full_text_read: bool | None = None
    review_status: str | None = None
    source_updated_on: str | None = None
    support_review: dict | None = None
    doi: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    authors: str | list[str] | None = None
    limitations: list[str] = Field(default_factory=list)
    source_check: str | None = None

class ChatResponse(Schema):
    run_id: UUID | None = None
    conversation_id: UUID
    reply: str
    tools_used: list[ToolTrace]
    usage: dict[str, int]
    sources: list[KnowledgeSource] = Field(default_factory=list)
    evidence_status: str = "not_requested"
    actions: list[dict] = Field(default_factory=list)

class Message(Schema):
    role: Literal['user', 'assistant']
    content: str
    created_at: str
    sources: list[KnowledgeSource] = Field(default_factory=list)
    tools_used: list[ToolTrace] = Field(default_factory=list)
    evidence_status: str = "not_requested"
    actions: list[dict] = Field(default_factory=list)

class History(Schema):
    conversation_id: UUID
    messages: list[Message]

class Healthcheck(Schema):
    agent_product_enabled: bool = False
    tasks_enabled: bool = False
    planning_enabled: bool = False
    planning_rolling_enabled: bool = False
    synthetic: bool = False
    status: Literal['ok'] = 'ok'
    mode: Literal['local-single-user'] = 'local-single-user'
    timezone: str
    today: Date
    llm_configured: bool
    model: str

Stage = Literal['baby', 'youth', 'adult']
Scope = Literal['real', 'demo']

class AppearanceInput(Schema):
    stage: Stage

class RestInput(Schema):
    rest_day: bool = Field(strict=True)

class GoalsInput(Schema):
    steps: int = Field(gt=0, le=1000000, strict=True)
    active_kcal: float = Field(gt=0, le=100000, allow_inf_nan=False, strict=True)

class DemoInput(AppearanceInput):
    species: Literal['cat', 'dog']
    funds: Literal['standard','empty'] = 'standard'

class Progression(Schema):
    level: int
    xp_stage: Stage
    total_xp: float
    level_start_xp: float
    next_level_xp: float
    xp_to_next_level: float
    progress_in_level: float
    level_cost: float
    stage: Stage
    appearance_stage: Stage
    unlocked_stages: list[Stage]
    unlocked_features: list[str]
    next_unlock: str

class DailyTask(Schema):
    id: str
    name: str
    reward: int
    completed: bool
    claimed: bool
    claimable: bool
    paused: bool
    target: float | None
    current: float | None

class Achievement(Schema):
    id: str
    metric: str
    threshold: int
    reward: int
    name: str
    badge: str
    current: float
    unlocked: bool
    unlocked_at: str | None

class LedgerEntry(Schema):
    id: int
    event_type: Literal['task', 'achievement', 'purchase', 'city', 'travel', 'demo']
    reference_id: str
    period: Date
    amount: int
    balance_after: int
    created_at: str

class PendingGoals(GoalsInput):
    effective_date: Date

class CurrentGoals(GoalsInput):
    pending: PendingGoals | None

class GameSummary(Schema):
    scope: Scope
    is_demo: bool
    date: Date
    timezone: str
    pet: Pet | None
    progression: Progression
    balance: int
    daily_earned: int
    daily_max: int
    steps_total: int
    kcal_total: float
    closeness: int
    mood: str
    vitality: str
    rest_day: bool
    tasks: list[DailyTask]
    achievements: list[Achievement]
    ledger: list[LedgerEntry]
    goals: CurrentGoals

class KnowledgeStatus(Schema):
    kb_version: str
    index_ready: bool
    model_runtime_verified: bool
    reranker: str
    scope: str
    message: str
