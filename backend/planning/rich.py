"""V2.3 bounded templates and source-scoped catalog; uses the rolling workflow."""
from datetime import date, timedelta
from typing import Literal
from pydantic import Field, model_validator
from backend.models.schemas import Schema
from backend.planning.models import (GoalV22, DraftV22, RollingDay, WeeklySummary,
    SlotChoice, SlotOutput, ExecutionSummaryV22, LegacyExecutionSummary, PlanItem)


class GoalV23(GoalV22):
    contract_version: Literal['planning-v2.3'] = 'planning-v2.3'
    evidence_requirement: Literal['general','research'] = 'general'
    research_question: str | None = Field(default=None,max_length=300)
    focus: Literal['general','strength','endurance','strength_endurance','mobility','balanced_foods','varied_protein','meal_routine'] = 'general'

    @model_validator(mode='after')
    def explicit_domain(self):
        if (self.primary_domain=='activity' and self.focus in ('balanced_foods','varied_protein','meal_routine')) or (self.primary_domain=='nutrition' and self.focus in ('strength','endurance','strength_endurance','mobility')):
            raise ValueError('Focus must belong to the selected primary domain')
        return self


class RichChoice(SlotChoice):
    action_type: Literal['activity','inspect_label','recommend_food','consume_food','avoid_food','habit','record_meal']
    basis_record_ids: list[str] = Field(default_factory=list,max_length=6,description='可选实际依据ID，仅从data.valid_basis_record_ids中选择；不要编造。')


class ResearchNote(Schema):
    source_ids: list[str] = Field(min_length=1,max_length=6)
    observation: str = Field(min_length=1,max_length=600)
    limitations: str = Field(min_length=1,max_length=600)
    personal_application: Literal['not_established','excluded','general_principle_only'] = 'not_established'


class RichOutput(SlotOutput):
    selections: list[RichChoice] = Field(max_length=28)
    research_notes: list[ResearchNote] = Field(default_factory=list,max_length=4)


class RichDay(RollingDay):
    items: list[PlanItem] = Field(min_length=1,max_length=4)


class RichSummary(WeeklySummary):
    planned_actionable_slots: int = Field(ge=0,le=28)


class RichExecutionSummary(ExecutionSummaryV22):
    nutrition_observations: dict|None=None
    training_observations: dict|None=None
    reason_counts: dict[Literal['time_shortage','fatigue','pain_or_discomfort','active_rest','other','unknown','unset'],int]
    full_window_actionable_slots: int = Field(ge=0,le=28,strict=True)
    elapsed_actionable_slots: int = Field(ge=0,le=28,strict=True)
    future_slots: int = Field(ge=0,le=28,strict=True)
    ended_early_remaining_slots: int = Field(default=0,ge=0,le=28,strict=True)
    minutes_observed_slots: int = Field(ge=0,le=28,strict=True)
    minutes_unknown_slots: int = Field(ge=0,le=28,strict=True)


class DraftV23(DraftV22):
    contract_version: Literal['planning-v2.3'] = 'planning-v2.3'
    days: list[RichDay] = Field(min_length=7,max_length=7)
    selections: list[RichChoice] = Field(max_length=28)
    weekly_summary: RichSummary
    execution_summary: RichExecutionSummary | LegacyExecutionSummary | None = None
    recommendation_support: list[dict] = Field(default_factory=list,max_length=28)
    personalization_summary: dict = Field(default_factory=dict)
    research: dict | None = None


class Adjustment(Schema):
    reason: Literal['time_shortage','fatigue','pain_or_discomfort','reported_easy','missing_data','routine','preference']
    change: Literal['maintain','reduce_workload','change_schedule','swap_activity','seek_review']
    basis_slot_ids: list[str] = Field(default_factory=list,max_length=28)
    description: str = Field(min_length=1,max_length=400)
    proposed_daily_minutes: list[int]|None=Field(default=None,min_length=7,max_length=7)


class ReviewExplanation(Schema):
    observations: list[str] = Field(min_length=1,max_length=6)
    limitations: list[str] = Field(min_length=1,max_length=6)
    proposed_adjustments: list[Adjustment] = Field(max_length=6)


def enabled(ctx):
    return str(ctx.get('rolling_cycle',{}).get('template_id','')).endswith('-v23')


def template(goal):
    if goal['contract_version']!='planning-v2.3':return goal['primary_domain']+'-basic-v1'
    return goal['primary_domain']+'-'+goal.get('focus','general')+'-v23'


def layout(cycle, profile):
    import json
    start=date.fromisoformat(cycle['start_date']);rows=[]
    days=profile.get('training_days')
    proposed=json.loads(cycle.get('product_layout') or '{}').get('proposed_daily_minutes')
    for i,budget in enumerate(profile['available_minutes']):
        if proposed is not None:budget=min(budget,proposed[i])
        dt=str(start+timedelta(days=i));kind='activity' if cycle['primary_domain']=='activity' else 'diet'
        active=budget>0 and (cycle['primary_domain']=='nutrition' or i in (days if days is not None else [0,1,3,4,5]))
        if not active:parts=[('rest',0)]
        elif kind=='diet':
            record=min(3,max(1,budget//3));parts=[('record',record)]
            if budget>record:parts.append(('habit',min(8,budget-record)))
        elif budget<15:parts=[('gentle',budget)]
        else:
            remaining=budget-11
            focus=cycle['template_id'].split('-')[1]
            role='strength' if focus=='strength' else 'mobility' if focus=='mobility' else 'aerobic' if focus=='endurance' else ('strength' if i%2 else 'aerobic')
            if focus=='general' and role=='strength':
                limits=profile.get('structured_constraints',{})
                feasible=any('strength' in e['roles'] and e['review_status']=='source_note_checked'
                    and not set(e['equipment'])-set(limits.get('equipment_ids',[]))
                    and k not in limits.get('excluded_activity_ids',[])
                    and not set(e['tags'])&set(limits.get('forbidden_action_ids',[])) for k,e in CATALOG.items())
                if not feasible:role='aerobic'
            if focus=='strength_endurance':
                active_index=sum(profile['available_minutes'][j]>0 and j in (days if days is not None else [0,1,3,4,5]) for j in range(i))
                role='strength' if active_index%2==0 else 'aerobic'
            main=[(role+'1',remaining//2),(role+'2',remaining-remaining//2)] if remaining>=12 else [(role+'1',remaining)]
            parts=[('warmup',6),*main,('cooldown',5)]
        for role,minutes in parts:
            rows.append(dict(slot_id=dt+':'+role,day=i+1,date=dt,available_minutes=budget,
                kind='rest' if not minutes else kind,minutes=minutes,role=role,day_type=role.rstrip('12')))
    return rows


def activity(aid,title,types,equipment,source,points,status='source_note_checked'):
    return dict(activity_id=aid,title=title,action_type='activity',topic='activity',
        roles=types,equipment=equipment,tags=types,applicable_goals=['general','strength','endurance','mobility'],
        training_type=types[0],experience_levels=['beginner','regular','experienced'],
        load_description='按确认预算安排熟悉的舒适负荷；槽位时间不是持续运动或个人剂量要求。',
        instruction=points+'；准备、休息与结束均计入槽位，不适即停。',
        clarify_conditions=['未确认适宜性','疼痛或不适','近期伤病','器械或动作不熟悉'],
        evidence_ids_allowed=[source],review_status=status,version='activities-23.1',
        individual_suitability='pending')


CATALOG={
    'walk_comfortable':activity('walk_comfortable','舒适步行',['aerobic','gentle'],[],'cdc-adult-activity-v23','保持舒适节奏，可随时停下'),
    'cycle_easy':activity('cycle_easy','熟悉路线轻松骑行',['aerobic'],['bicycle'],'cdc-adult-activity-v23','先核实路线与骑行环境，采用熟悉的低冲击方式'),
    'march_warmup':activity('march_warmup','逐步踏步热身',['warmup'],[],'nhs-warmup-v23','从轻缓踏步开始逐步热身'),
    'shoulder_warmup':activity('shoulder_warmup','轻缓肩部热身',['warmup'],[],'nhs-warmup-v23','在舒适范围内缓慢活动肩部'),
    'gentle_stretch':activity('gentle_stretch','舒适范围伸展',['cooldown','mobility','gentle'],[],'nhs-cooldown-v23','缓慢放松和伸展，不强拉关节'),
    'calf_stretch':activity('calf_stretch','轻缓小腿伸展',['cooldown','mobility'],['wall'],'nhs-cooldown-v23','用稳固支撑保持平衡，舒适范围伸展'),
    'wall_press':activity('wall_press','靠墙推起',['strength'],['wall'],'nhs-strength-v23','保持躯干稳定，受控屈伸手臂'),
    'sit_stand':activity('sit_stand','稳固座椅坐站',['strength'],['chair'],'nhs-strength-v23','使用稳固座椅，缓慢起坐'),
    'mini_squat':activity('mini_squat','舒适范围浅蹲',['strength'],[],'nhs-strength-v23','动作受控，膝髋在舒适范围内弯曲'),
    'calf_raise':activity('calf_raise','受控提踵',['strength'],[],'nhs-strength-v23','平稳提起与放下脚跟，先确认平衡能力'),
    'side_leg_raise':activity('side_leg_raise','侧向抬腿',['strength','mobility'],['chair'],'nhs-strength-v23','用稳固支撑，躯干保持稳定'),
    'dumbbell_curl':activity('dumbbell_curl','熟悉轻负荷哑铃弯举',['strength'],['dumbbell'],'nhs-strength-v23','手臂靠近体侧，缓慢弯举与放下'),
    'band_row':activity('band_row','弹力带划船候选',['strength'],['resistance_band'],'cdc-adult-activity-v23','固定方式和动作细节须专业复核','detail_review_pending'),
    'bodyweight_pushup':activity('bodyweight_pushup','自重推起候选',['strength'],[],'cdc-adult-activity-v23','个人支撑能力和动作细节须复核','detail_review_pending'),
    'recovery_mobility':activity('recovery_mobility','恢复日轻缓活动',['mobility','gentle'],[],'nhs-cooldown-v23','仅做本人熟悉的舒适范围活动，不追求进阶'),
}


def habit(aid,title,instruction,group,action='habit',roles=None):
    return dict(activity_id=aid,title=title,action_type=action,topic='nutrition',roles=roles or ['habit'],
        equipment=[],tags=[group],food_group=group,instruction=instruction,
        evidence_ids_allowed=['who-diet-variety-1'],review_status='source_note_checked',
        version='nutrition-habits-23.1',individual_suitability='pending')


CATALOG.update({
    'record_meal':habit('record_meal','记录实际餐食','记录今天实际吃过的食物、份量与餐次；不知道的份量留空。','record','record_meal',['record']),
    'balanced_plate':habit('balanced_plate','观察餐食组成','回顾一餐是否包含不同食物组，按已确认偏好调整现有选择；不限定个人热量。','balance'),
    'fruit_variety':habit('fruit_variety','水果习惯候选','核对现有水果选择与限制，考虑在已确认适宜的范围内增加种类。','fruit'),
    'whole_grain':habit('whole_grain','谷物选择习惯','比较现有谷物选择，按个人限制审阅全谷物候选；不推断营养缺乏。','grains'),
    'protein_variety':habit('protein_variety','蛋白质来源多样性','回顾现有豆类、蛋、奶或其他蛋白质来源；遵守已确认过敏和饮食限制。','protein'),
    'legume_habit':habit('legume_habit','豆类选择核对','核对本人现有豆类选择及限制；未知配料或过敏风险时先查询，不试吃。','legumes'),
    'vegetable_variety':habit('vegetable_variety','蔬菜种类观察','观察现有蔬菜种类与偏好，记录可持续的小调整，不把单一蔬菜当成完整饮食。','vegetables'),
    'ingredient_check':habit('ingredient_check','配料与过敏原核对','读取现有食品配料与过敏原标签；缺少完整标签时保持未知，不宣称无过敏风险。','label'),
    'meal_routine':habit('meal_routine','餐次规律记录','记录餐次和实际时间，寻找适合自己日程的小调整；不要求禁食或跳餐。','routine'),
})

# The source examples require a stable support. Do not describe a supported
# exercise as equipment-free just because the support is common in a home.
CATALOG['mini_squat']['equipment']=['chair']
CATALOG['calf_raise']['equipment']=['chair']
CATALOG['walk_comfortable']['tags']+=['walk']


def assess(output,ctx):
    from backend.planning.structured import issue,layout as current_layout
    from backend.planning.population import applicability
    from backend.planning.quality import source_audit,scope_snapshot,basis_ids
    registry=ctx.get('evidence_scope_registry') or scope_snapshot()[0]
    valid_basis=basis_ids(ctx)
    hard=[];review=[]
    slots={s['slot_id']:s for s in current_layout(ctx) if s['minutes']}
    ids=[c.slot_id for c in output.selections]
    if len(ids)!=len(set(ids)) or set(ids)!=set(slots):
        hard.append(issue('selections','slot_completeness',list(slots),ids))
    sources={e['id']:e for e in ctx['evidence']};profile=ctx['profile'];constraints=profile.get('structured_constraints',{})
    if not profile.get('suitability_confirmed') or profile.get('symptom_flags'):
        review.append(issue('profile','individual_suitability','confirmed general scope without unresolved symptoms','pending',layer='scientific'))
    if not constraints.get('confirmed') or not constraints.get('experience_confirmed'):
        review.append(issue('profile','constraints_confirmation','confirmed constraints and experience','pending',layer='semantic'))
    if any(profile.get(k) for k in ('constraints','baseline','dietary_restrictions')):
        review.append(issue('profile','unmodeled_constraints','structured or professional resolution','retained free text',layer='scientific'))
    for n,c in enumerate(output.selections):
        slot=slots.get(c.slot_id);entry=CATALOG.get(c.catalog_id);path=f'selections.{n}'
        if not slot:continue
        if not entry:
            hard.append(issue(path,'unknown_catalog','known catalog',c.catalog_id,c.slot_id));continue
        role=slot['role'].rstrip('12')
        if role not in entry['roles'] or (entry['topic']=='activity')!=(slot['kind']=='activity') or c.action_type!=entry['action_type']:
            hard.append(issue(path,'slot_role','matching bounded slot role',c.catalog_id,c.slot_id))
        if set(entry['equipment'])-set(constraints.get('equipment_ids',[])) or (entry['equipment'] and not constraints.get('equipment_known')):
            hard.append(issue(path,'equipment','confirmed equipment',entry['equipment'],c.slot_id))
        if set(entry['tags'])&set(constraints.get('forbidden_action_ids',[])):
            hard.append(issue(path,'forbidden_action','confirmed restrictions',c.catalog_id,c.slot_id))
        if c.catalog_id in constraints.get('excluded_activity_ids',[]):
            hard.append(issue(path,'user_excluded_activity','explicit user exclusions',c.catalog_id,c.slot_id))
        if c.ingredient_id is not None:
            hard.append(issue(path,'unexpected_ingredient','habit/task catalog uses actual meal log for foods',c.ingredient_id,c.slot_id))
        if set(c.basis_record_ids)-valid_basis:
            hard.append(issue(path,'invented_basis_reference','actual record identifiers',c.basis_record_ids,c.slot_id))
        if entry['review_status']!='source_note_checked':
            review.append(issue(path,'activity_detail_unreviewed','verified action detail',c.catalog_id,c.slot_id,'scientific'))
        for eid in c.evidence_ids:
            evidence=sources.get(eid)
            if not evidence:
                hard.append(issue(path,'unknown_evidence','retrieved source',eid,c.slot_id));continue
            if eid not in entry['evidence_ids_allowed'] or applicability(evidence,profile):
                review.append(issue(path,'evidence_support_scope','source supports task and population',eid,c.slot_id,'scientific'))
            audit=source_audit(evidence,registry)
            if not audit['checks_passed'] or c.catalog_id not in registry['sources'].get(eid,{}).get('catalog_ids',[]):
                review.append(issue(path,'evidence_scope_not_verified','verified content, population and controlled-task scope',audit['issues'],c.slot_id,'scientific'))
        if c.rationale:
            review.append(issue(path,'model_explanation_requires_review','reason code or reviewed explanation','pending',c.slot_id,'semantic'))
    habits=[c.catalog_id for c in output.selections if c.catalog_id in CATALOG and CATALOG[c.catalog_id]['roles']==['habit']]
    if len(habits)>=3 and len(set(habits))<3:
        review.append(issue('selections','nutrition_diversity','at least three habit categories','repeated choices',layer='semantic'))
    focus=ctx.get('goal',{}).get('focus','general')
    if focus=='strength' and slots and not any(s.get('role','').startswith('strength') for s in slots.values()):
        review.append(issue('goal','goal_time_conflict','confirm suitable strength workload within available time','only gentle slots feasible',layer='semantic'))
    expected={'varied_protein':{'protein_variety','legume_habit'},'meal_routine':{'meal_routine'}}.get(focus)
    if expected and habits and not expected.intersection(habits):
        review.append(issue('goal','goal_alignment','habit matching selected focus',focus,layer='semantic'))
    if focus=='strength_endurance' and not all(any(s.get('role','').startswith(r) for s in slots.values()) for r in ('strength','aerobic')):
        review.append(issue('goal','goal_time_conflict','both confirmed strength and endurance days','insufficient available days',layer='semantic'))
    previous=ctx.get('previous_review') or {}
    if (previous.get('summary',{}).get('reason_counts',{}).get('pain_or_discomfort',0)
        or ctx.get('personalization',{}).get('training_reason_counts',{}).get('pain_or_discomfort',0)):
        review.append(issue('execution','safety_review_required','review unresolved actual discomfort','pending',layer='scientific'))
    return dict(hard_errors=hard,review_issues=review,scientific_review='pending',
        status='rejected' if hard else 'needs_review' if review else 'awaiting_approval')


def assemble_days(output,ctx):
    from backend.planning.structured import layout
    from backend.planning.contract import REST
    choices={c.slot_id:c for c in output.selections};sources={s['id']:s for s in ctx['evidence']};days={}
    for slot in layout(ctx):
        dt=slot['date'];days.setdefault(dt,dict(day=slot['day'],date=dt,items=[]))
        if not slot['minutes']:
            item=dict(slot_id=slot['slot_id'],kind='rest',title='休息日',instruction=REST,minutes=0,evidence_ids=[],catalog_id='rest')
        else:
            c=choices[slot['slot_id']];entry=CATALOG[c.catalog_id]
            instruction=entry['instruction']
            constraints=ctx['profile'].get('structured_constraints',{})
            if c.catalog_id=='protein_variety' and 'vegan' in constraints.get('dietary_ids',[]):
                instruction='回顾本人现有豆类和其他已确认适宜的植物蛋白来源；遵守已确认过敏限制，不推断营养缺口。'
            elif c.catalog_id=='protein_variety' and constraints.get('allergen_ids'):
                instruction='核对本人现有、符合已确认过敏限制的蛋白质来源；不建议试吃未知配料，不推断营养缺口。'
            if c.catalog_id=='whole_grain' and 'wheat' in constraints.get('allergen_ids',[]):
                instruction='核对本人现有且已确认适宜的谷物来源与过敏标签；未知配料或交叉接触信息时先核对，不主动试吃。'
            if c.catalog_id=='legume_habit' and 'soy' in constraints.get('allergen_ids',[]):
                instruction='核对现有已确认适宜的食品与过敏声明；不凭豆类类别推断个体安全，配料未知时先查询。'
            item=dict(slot_id=c.slot_id,kind=slot['kind'],title=entry['title'],instruction=entry['instruction'],
                minutes=slot['minutes'],evidence_ids=c.evidence_ids,catalog_id=c.catalog_id,action_type=c.action_type,
                ingredient_id=c.ingredient_id,principle=sources[c.evidence_ids[0]]['text'])
            item['instruction']=instruction
        days[dt]['items'].append(item)
    return [ctx.get('frozen_days',{}).get(dt,day) for dt,day in days.items()]
