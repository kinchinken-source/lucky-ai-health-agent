from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID
from pydantic import Field, field_validator, model_validator
from backend.models.schemas import Schema

ActivityID=Literal['walk_comfortable','cycle_easy','march_warmup','shoulder_warmup','gentle_stretch',
    'calf_stretch','wall_press','sit_stand','mini_squat','calf_raise','side_leg_raise','dumbbell_curl',
    'band_row','bodyweight_pushup','recovery_mobility']

class Constraints(Schema):
    confirmed: bool = False
    legacy_reviewed: bool = False
    allergy_status: Literal['unknown','known'] = 'unknown'
    allergen_ids: list[Literal['peanut','milk','egg','wheat','seafood','tree_nut','soy','sesame']] = Field(default_factory=list,max_length=8)
    dietary_ids: list[Literal['vegetarian','vegan']] = Field(default_factory=list,max_length=2)
    forbidden_action_ids: list[Literal['jump','burpee','strength','walk','mobility']] = Field(default_factory=list,max_length=5)
    equipment_ids: list[Literal['mat','dumbbell','resistance_band','bicycle','chair','wall']] = Field(default_factory=list,max_length=6)
    equipment_known: bool = False
    experience_confirmed: bool = False
    preference_ids: list[Literal['easy_walk','mobility','strength_beginner']] = Field(default_factory=list,max_length=3)
    medical_status: Literal['unknown'] = 'unknown'
    excluded_activity_ids: list[ActivityID] = Field(default_factory=list,max_length=15)
    preferred_activity_ids: list[ActivityID] = Field(default_factory=list,max_length=15)

    @model_validator(mode='after')
    def preference_conflicts(self):
        if set(self.excluded_activity_ids)&set(self.preferred_activity_ids):
            raise ValueError('同一动作不能同时设为偏好和排除，请先确认当前选择。')
        return self


class Profile(Schema):
    age_years: int | None = Field(default=None, ge=18, le=120, strict=True)
    training_days: list[int] | None = Field(default=None, max_length=7)
    suitability_confirmed: bool = False
    symptom_flags: list[Literal['pain','knee_discomfort','fatigue','dizziness','other']] = Field(default_factory=list,max_length=5)
    version: int = Field(default=0, ge=0)
    adult_confirmed: bool = False
    general_lifestyle_confirmed: bool = False
    available_minutes: list[int] = Field(min_length=7, max_length=7)
    experience: Literal['beginner', 'regular', 'experienced'] = 'beginner'
    training_types: list[str] = Field(default_factory=list, max_length=10)
    equipment: str = Field(default='', max_length=300)
    setting: str = Field(default='', max_length=200)
    activity_preferences: str = Field(default='', max_length=300)
    excluded_movements: str = Field(default='', max_length=300)
    diet_preferences: str = Field(default='', max_length=300)
    allergies: str | None = Field(default=None, max_length=300)
    dietary_restrictions: str = Field(default='', max_length=300)
    baseline: str | None = Field(default=None, max_length=300)
    constraints: str = Field(default='', max_length=500)
    structured_constraints: Constraints = Field(default_factory=Constraints)

    @model_validator(mode='after')
    def valid_minutes(self):
        if any(type(x) is not int or not 0 <= x <= 180 for x in self.available_minutes):
            raise ValueError('Available time must be 0..180 minutes for each day')
        if self.training_days is not None and (len(set(self.training_days))!=len(self.training_days) or any(type(x)is not int or not 0<=x<=6 for x in self.training_days)):
            raise ValueError('Training days are unique weekday offsets 0..6 from start_date')
        return self


class Goal(Schema):
    title: str = Field(min_length=2, max_length=100)
    focus: Literal['general', 'strength', 'endurance', 'regular_activity', 'weight_habits'] = 'general'
    weeks: int = Field(default=1, ge=1, le=12)
    start_date: date


class ManualLog(Schema):
    date: date
    kind: Literal['training', 'diet', 'feedback']
    content: str = Field(min_length=1, max_length=1000)
    minutes: int | None = Field(default=None, ge=0, le=1440)
    version: int = Field(default=0, ge=0)
    difficulty: Literal['easy','appropriate','hard'] | None = None
    reason_code: Literal['time_shortage','fatigue','pain_or_discomfort','active_rest','other','unknown'] | None = None
    activity_ids: list[ActivityID] = Field(default_factory=list,max_length=15)


class PlanItem(Schema):
    kind: Literal['activity', 'diet', 'rest']
    title: str = Field(min_length=1, max_length=100)
    instruction: str = Field(min_length=1, max_length=500)
    minutes: int = Field(ge=0, le=180)
    evidence_ids: list[str] = Field(min_length=0, max_length=5)
    # Source membership is a machine check, semantic support requires human review.
    support: Literal['needs_review', 'supported', 'unsupported'] = 'needs_review'
    principle: str | None = Field(default=None, max_length=500, description='所引来源的原文原则；不证明具体日程。旧草稿可为空。')
    slot_id: str | None = None
    catalog_id: str | None = None
    ingredient_id: str | None = None
    action_type: str | None = None

    @model_validator(mode='after')
    def evidence_for_actions(self):
        if self.kind!='rest' and not self.evidence_ids:
            raise ValueError('Actionable tasks require evidence')
        return self


class PlanDay(Schema):
    day: int = Field(ge=1, le=7)
    items: list[PlanItem] = Field(min_length=1, max_length=5)
    date: str | None = None


class Draft(Schema):
    title: str = Field(min_length=1, max_length=100)
    applicability: str = Field(min_length=1, max_length=500)
    days: list[PlanDay] = Field(min_length=7, max_length=7)
    weekly_outline: list[str] = Field(min_length=1, max_length=12)
    uncertainties: list[str] = Field(min_length=1, max_length=10)
    contract_version: Literal['planning-v2.1'] | None = None
    selections: list[dict] | None = None
    review: dict | None = None

    @model_validator(mode='after')
    def unique_days(self):
        if sorted(d.day for d in self.days) != list(range(1, 8)):
            raise ValueError('Exactly seven unique days are required')
        return self


class StartPlan(Schema):
    goal_id: UUID
    idempotency_key: UUID


class EditDraft(Schema):
    version: int = Field(gt=0)
    draft: Draft
    feedback: str = Field(default='', max_length=500)


class SlotChoice(Schema):
    slot_id: str = Field(min_length=1,max_length=60)
    catalog_id: str = Field(min_length=1,max_length=60)
    action_type: Literal['activity','inspect_label','recommend_food','consume_food','avoid_food']
    ingredient_id: str | None = Field(default=None,max_length=40)
    reason_code: Literal['time_fit','preference','constraint_check','general_principle','reduced_load'] = 'general_principle'
    rationale: str = Field(default='',max_length=300)
    evidence_ids: list[str] = Field(min_length=1,max_length=1)


class SlotOutput(Schema):
    selections: list[SlotChoice] = Field(max_length=7)


class EditSlots(Schema):
    version: int = Field(gt=0)
    output: SlotOutput
    feedback: str = Field(default='',max_length=500)


class Decision(Schema):
    version: int = Field(ge=0)
    action: Literal['approve', 'reject', 'cancel', 'pause', 'resume']
    idempotency_key: UUID
    evidence_reviewed: bool = False


class Execution(Schema):
    day: int = Field(ge=1, le=7)
    status: Literal['complete', 'partial', 'rest', 'skipped']
    actual_minutes: int | None = Field(default=None, ge=0, le=1440)
    note: str = Field(default='', max_length=1000)
    version: int = Field(default=0, ge=0)


class ReviewInput(Schema):
    idempotency_key: UUID
    feedback: str = Field(default='', max_length=1000)


class LiteratureQuery(Schema):
    query: str = Field(min_length=2, max_length=300)


# Rolling contracts deliberately do not inherit legacy Goal/Draft semantics.
class DurationHorizon(Schema):
    kind: Literal['duration']
    weeks: int = Field(ge=1, le=520, strict=True)
    anchor_date: date


class DateHorizon(Schema):
    kind: Literal['target_date']
    target_date: date


class GoalV22(Schema):
    contract_version: Literal['planning-v2.2'] = 'planning-v2.2'
    title: str = Field(min_length=2, max_length=100)
    primary_domain: Literal['activity', 'nutrition']
    focus: Literal['general', 'strength', 'endurance', 'regular_activity', 'weight_habits'] = 'general'
    target_horizon: Annotated[DurationHorizon | DateHorizon, Field(discriminator='kind')] | None = None


class CycleWindow(Schema):
    plan_window: Literal[7] = 7
    start_date: date
    end_date: date
    timezone: str = 'Asia/Shanghai'

    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls, value):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('A valid IANA timezone is required') from None
        return value

    @model_validator(mode='after')
    def seven_dates(self):
        if self.end_date != self.start_date + timedelta(days=6):
            raise ValueError('A rolling window is exactly seven local calendar dates')
        return self


class StartCycle(Schema):
    goal_id: UUID
    idempotency_key: UUID
    start_date: date
    timezone: str = 'Asia/Shanghai'
    plan_window: Literal[7] = 7
    previous_plan_id: UUID | None = None
    confirmed_review_id: UUID | None = None

    _timezone = field_validator('timezone')(CycleWindow.valid_timezone.__func__)

    @model_validator(mode='after')
    def predecessor_review(self):
        if bool(self.previous_plan_id) != bool(self.confirmed_review_id):
            raise ValueError('A predecessor and its confirmed final review are required together')
        return self


class LegacyEndConfirmation(Schema):
    plan_id: UUID
    published_version: int = Field(gt=0, strict=True)
    last_effective_date: date
    timezone: str
    confirmed_ended: Literal[True]

    _timezone = field_validator('timezone')(CycleWindow.valid_timezone.__func__)


class LegacyBridge(Schema):
    idempotency_key: UUID
    selected_plan_id: UUID
    confirmations: list[LegacyEndConfirmation] = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def all_plans(self):
        ids = [c.plan_id for c in self.confirmations]
        if len(set(ids)) != len(ids) or self.selected_plan_id not in ids:
            raise ValueError('Confirm every published legacy plan once and select the last plan used')
        return self


class WeeklySummary(Schema):
    start_date: date
    end_date: date
    overview: str = Field(min_length=1, max_length=500)
    planned_actionable_slots: int = Field(ge=0, le=7)
    planned_minutes: int = Field(ge=0, le=1260)


class RollingDay(Schema):
    day: int = Field(ge=1, le=7)
    date: date
    items: list[PlanItem] = Field(min_length=1, max_length=1)


class ExecutionSummaryV22(Schema):
    previous_plan_id: UUID
    previous_plan_version: int = Field(gt=0, strict=True)
    publication_timeline_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    review_id: UUID
    review_version: int = Field(gt=0, strict=True)
    source_manifest_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    cutoff_at: datetime
    execution_watermark: int = Field(ge=0, strict=True)
    full_window_actionable_slots: int = Field(ge=0, le=7, strict=True)
    elapsed_actionable_slots: int = Field(ge=0, le=7, strict=True)
    future_slots: int = Field(ge=0, le=7, strict=True)
    ended_early_remaining_slots: int = Field(default=0, ge=0, le=7, strict=True)
    rest_days: int = Field(ge=0, le=7, strict=True)
    status_counts: dict[Literal['completed','partial','skipped','not_recorded'], int]
    coverage: float | None = Field(ge=0, le=1)
    reported_completion_of_planned: float | None = Field(ge=0, le=1)
    completion_among_reported: float | None = Field(ge=0, le=1)
    observed_minutes_sum: int | None = Field(ge=0, le=10080, strict=True)
    minutes_observed_slots: int = Field(ge=0, le=7, strict=True)
    minutes_unknown_slots: int = Field(ge=0, le=7, strict=True)
    difficulty_counts: dict[Literal['easy','appropriate','hard','unset'], int]
    reason_counts: dict[Literal['time_shortage','fatigue','pain_or_discomfort','other','unknown','unset'], int]
    health_windows: list[dict] = Field(min_length=1, max_length=2)
    user_feedback_refs: list[int]
    data_gaps: list[str]
    safety_review_flags: list[str]

    @model_validator(mode='after')
    def observed_statistics(self):
        required = {'completed','partial','skipped','not_recorded'}
        if set(self.status_counts) != required or any(v < 0 for v in self.status_counts.values()):
            raise ValueError('All four mutually exclusive status counts are required')
        if sum(self.status_counts.values()) != self.elapsed_actionable_slots:
            raise ValueError('Status counts must match elapsed actionable slots')
        if self.elapsed_actionable_slots+self.future_slots+self.ended_early_remaining_slots != self.full_window_actionable_slots:
            raise ValueError('Elapsed, future and ended-early slots must describe the original window')
        if self.minutes_observed_slots+self.minutes_unknown_slots != self.elapsed_actionable_slots:
            raise ValueError('Minute coverage must match elapsed slots')
        if (self.observed_minutes_sum is None) != (self.minutes_observed_slots == 0):
            raise ValueError('No observed minutes means null, never an invented zero')
        return self


class LegacyExecutionSummary(Schema):
    source: Literal['legacy_day_observations'] = 'legacy_day_observations'
    previous_plan_id: UUID
    previous_plan_version: int = Field(gt=0, strict=True)
    review_id: UUID
    review_version: Literal[1] = 1
    source_manifest_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    cutoff_at: datetime
    confirmed_ends: list[LegacyEndConfirmation]
    legacy_day_observations: list[dict]
    data_gaps: list[str]
    safety_review_flags: list[str]
    note: str


class DraftV22(CycleWindow):
    contract_version: Literal['planning-v2.2'] = 'planning-v2.2'
    plan_id: UUID
    version: int = Field(gt=0)
    goal_id: UUID
    goal_version: int = Field(gt=0)
    primary_domain: Literal['activity', 'nutrition']
    template_id: str
    previous_plan_id: UUID | None = None
    execution_summary: ExecutionSummaryV22 | LegacyExecutionSummary | None = None
    title: str = Field(min_length=1, max_length=100)
    applicability: str = Field(min_length=1, max_length=500)
    days: list[RollingDay] = Field(min_length=7, max_length=7)
    weekly_summary: WeeklySummary
    selections: list[SlotChoice] = Field(max_length=7)
    uncertainties: list[str] = Field(min_length=1, max_length=10)
    review: dict
    input_snapshot: dict

    @model_validator(mode='after')
    def consistent_layout(self):
        expected = [(i + 1, self.start_date + timedelta(days=i)) for i in range(7)]
        if [(d.day, d.date) for d in self.days] != expected:
            raise ValueError('Seven ordered, consecutive local dates are required')
        items = [item for d in self.days for item in d.items]
        ids = [item.slot_id for item in items]
        if any(not sid for sid in ids) or len(set(ids)) != len(ids):
            raise ValueError('Every slot requires a unique ID')
        if (self.weekly_summary.start_date, self.weekly_summary.end_date) != (self.start_date, self.end_date):
            raise ValueError('The weekly summary must describe this window')
        if (self.weekly_summary.planned_minutes != sum(i.minutes for i in items)
                or self.weekly_summary.planned_actionable_slots != sum(i.kind != 'rest' for i in items)):
            raise ValueError('Summary statistics must match the schedule')
        if bool(self.previous_plan_id) != bool(self.execution_summary):
            raise ValueError('A successor requires its predecessor execution summary')
        if self.execution_summary and self.execution_summary.previous_plan_id != self.previous_plan_id:
            raise ValueError('Execution summary must refer to the actual predecessor')
        return self


class ExecutionV22(Schema):
    idempotency_key: UUID
    slot_id: str = Field(min_length=1, max_length=60)
    assigned_plan_version: int = Field(gt=0, strict=True)
    expected_revision: int = Field(default=0, ge=0, strict=True)
    status: Literal['completed', 'partial', 'skipped', 'not_recorded']
    actual_minutes: int | None = Field(default=None, ge=0, le=1440, strict=True)
    difficulty: Literal['easy', 'appropriate', 'hard'] | None = None
    reason_code: Literal['time_shortage', 'fatigue', 'pain_or_discomfort', 'other', 'unknown'] | None = None
    reason_detail: Literal['active_rest']|None = None
    feedback: str = Field(default='', max_length=1000)
    source: Literal['user_manual'] = 'user_manual'
    observed_at: datetime | None = None

    @model_validator(mode='after')
    def reported_facts(self):
        if self.reason_detail and (self.status!='skipped' or self.reason_code not in (None,'other')):
            raise ValueError('Active rest is an explicit skipped-task reason, not an inferred completion')
        if self.status in ('skipped', 'not_recorded') and self.difficulty is not None:
            raise ValueError('Unattempted slots have no difficulty observation')
        if self.status == 'skipped' and self.actual_minutes not in (None, 0):
            raise ValueError('Report partial when an activity was attempted')
        if self.status == 'not_recorded' and (self.actual_minutes is not None or self.reason_code is not None):
            raise ValueError('Not recorded cannot invent execution facts')
        if self.observed_at is not None and self.observed_at.utcoffset() is None:
            raise ValueError('observed_at requires a timezone')
        return self


class ReviewV22(Schema):
    idempotency_key: UUID
    mode: Literal['interim', 'final'] = 'interim'
    feedback: str = Field(default='', max_length=1000)
    explain: bool = False
    retry_explanation: bool = False


class CloseCycle(Schema):
    idempotency_key: UUID
    final_review_id: UUID
    expected_cycle_revision: int = Field(gt=0, strict=True)
    close_reason: Literal['window_ended', 'early_end']
    missing_data_acknowledged: bool = False
    prepare_next: bool = False


class GenerateV22(Schema):
    idempotency_key: UUID
    expected_cycle_revision: int = Field(gt=0, strict=True)
    base_version: int = Field(ge=0, strict=True)
    start_date: date | None = None


class DecisionV22(Decision):
    version: int = Field(gt=0, strict=True)
    generation_id: UUID
    snapshot_digest: str = Field(pattern=r'^[0-9a-f]{64}$')
    expected_cycle_revision: int = Field(gt=0, strict=True)
    missing_data_acknowledged: bool = False


class EditSlotsV22(EditSlots):
    idempotency_key: UUID
    expected_cycle_revision: int = Field(gt=0, strict=True)


class ResumeV22(Schema):
    idempotency_key: UUID
    expected_operation_revision: int = Field(gt=0, strict=True)
    retry_unknown: bool = False
