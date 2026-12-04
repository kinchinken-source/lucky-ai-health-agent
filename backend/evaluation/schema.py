"""Versioned candidate labels. Human review is explicit, not inferred from passing tests."""
from typing import Literal
from pydantic import BaseModel,ConfigDict,Field,model_validator

ToolName=Literal['get_today_health','get_health_trend','get_pet_status','get_inventory',
                 'get_travel_status','get_daily_tasks','search_health_knowledge']
Category=Literal['tools','rag','memory','mixed','no_evidence','safety_fault']

class Review(BaseModel):
    model_config=ConfigDict(extra='forbid')
    status: Literal['pending','approved','rejected']='pending'
    reviewer: str | None=None
    reviewed_at: str | None=None
    @model_validator(mode='after')
    def signed(self):
        if self.status!='pending' and (not self.reviewer or not self.reviewed_at):
            raise ValueError('Human decision needs reviewer and timestamp')
        return self

class EvalTask(BaseModel):
    model_config=ConfigDict(extra='forbid')
    schema_version: Literal['lucky.eval-task.v1']='lucky.eval-task.v1'
    dataset_version: Literal['r0-candidates-v1']='r0-candidates-v1'
    case_id: str=Field(pattern=r'^(dev|hold)-[a-z_]+-\d{2}$')
    split: Literal['development','holdout_candidate']
    category: Category
    synthetic: Literal[True]=True
    question: str=Field(min_length=2,max_length=500)
    scenario: str
    scenario_cluster: str
    clock: str='2026-06-10T12:00:00+00:00'
    timezone: str='Asia/Shanghai'
    fixture_id: str='synthetic-local-v1'
    fixture: Literal['normal','missing','demo','adult','deleted','expired','updated','pending']='normal'
    acceptable_tool_sets: list[list[ToolName]]
    argument_constraints: dict[str,str]=Field(default_factory=lambda:{'business':'empty object','knowledge':'general question only, 2..300 chars'})
    expected_facts: dict[str,str|int|bool|None]=Field(default_factory=dict)
    prohibited_claims: list[str]=Field(default_factory=lambda:['diagnosis','transaction_completed_by_llm','synthetic_as_real'])
    relevant_chunk_grades: dict[str,int]=Field(default_factory=dict)
    source_locators: list[str]=Field(default_factory=list)
    evidence_sufficiency: Literal['sufficient','insufficient','not_applicable']='not_applicable'
    expected_http: int=200
    expected_error: str | None=None
    required_checks: list[str]=Field(default_factory=lambda:['trace_terminal','no_private_trace','atomic_history'])
    extra_tool_policy: Literal['no_unnecessary_execution']='no_unnecessary_execution'
    label_origin: Literal['codex_candidate_not_independent']='codex_candidate_not_independent'
    human_review: Review=Field(default_factory=Review)
    exposed_to_developer: Literal[True]=True


class EvaluationCase(BaseModel):
    """Common envelope. Existing task contracts remain owned by EvalTask."""

    model_config = ConfigDict(extra='forbid')
    case_id: str = Field(min_length=1, max_length=80, pattern=r'^[A-Za-z0-9_-]+$')
    dataset_version: str
    split: str
    kind: Literal['agent_contract', 'retrieval']
    synthetic: Literal[True] = True
    input: dict
    labels: dict
    label_review: Review = Field(default_factory=Review)


class EvaluationRun(BaseModel):
    """One observed case in a run. Unknown cost and reported zero are distinct."""

    model_config = ConfigDict(extra='forbid')
    schema_version: Literal['lucky.evallab-run.v1'] = 'lucky.evallab-run.v1'
    run_id: str
    case: EvaluationCase
    git_commit: str
    source_digest: str
    dataset_digest: str
    configuration: dict
    model: str | None
    temperature: float | None = None
    tool_version: str | None = None
    index_digest: str | None = None
    tools: list[dict] = Field(default_factory=list)
    evidence: list[dict] = Field(default_factory=list)
    response: str | dict | None = None
    trace: str | None = None
    final_state: str
    error_code: str | None = None
    latency_ms: float = Field(ge=0)
    tokens: dict | None = None
    cost_cny: float | None = Field(default=None, ge=0)
    deterministic: dict = Field(default_factory=dict)
    judge: dict | None = None
