"""Historical V2 contract; V2.1 uses structured.py. Keep legacy behavior testable.

These legacy lexical heuristics are NOT medical review or the V2.1 safety gate.
"""
import copy
import json
import re
from pydantic import ValidationError
from backend.planning.models import Draft

VERSION = 'planning-v2'
REST = '休息，不增加任何任务。'


def avoids(prefix):
    """Narrow negation scope across a coordinated noun list, not across a new action.

    This is a Chinese lexical guard, not a general natural-language safety proof.
    """
    matches=list(re.finditer(r'不(?:吃|含|做|用|推荐|要|安排|进行)?|避免|避开|排除|回避|禁用|禁止|远离|无',prefix))
    if not matches:return False
    last=matches[-1]
    if re.search(r'(?:不必|不需|不用|无需|无须|没有|未)$',prefix[:last.start()]):return False
    tail=prefix[last.end():]
    return not re.search(r'必|需|担心|做|吃|用|进行|安排|推荐|喝|练|补充|尝试|但|却|转而|改为',tail)


def inspecting(clause):
    # Reading a label or reviewing avoidance is not eating the ingredient.
    return bool(re.search(r'核对|查看|检查|标签|回顾|规避',clause)) and not re.search(r'食用|吃|喝|加入|搭配|推荐|尝试|练习|进行|使用|加餐',clause)


def denies_health_claim(prefix):
    clause=re.split(r'[，。；,;]|但是|不过|但|却',prefix)[-1]
    matches=list(re.finditer(r'(?:不能|不应|不得|不|未)(?:称为|视为|推断|认为|表示|说明|等于|称|是|代表|判断|确认|诊断|证明)',clause))
    if not matches:return False
    tail=clause[matches[-1].end():]
    return not re.search(r'实际|所以|因此|认为|证明|保证|确定|断定|必然',tail)


class ContractError(ValueError):
    def __init__(self, errors):
        self.errors = errors
        super().__init__(json.dumps(errors, ensure_ascii=False))


def skeleton(context):
    """Capacity allocation, not a health prescription. Content is filled by the provider.

    Reserve days 3/7 as rest when the user has not already set them to zero.
    A 15-minute UI workload cap is halved after >=2 skipped days. Never increase capacity.
    """
    diet = bool(re.search(r'饮食|餐|nutrition|diet', context['goal']['title'], re.I))
    review = context.get('previous_review') or {}
    cap = 7 if review.get('counts', {}).get('skipped', 0) >= 2 else 15
    return [{'day':i,'items':[{'kind':'rest' if not budget or i in (3,7) else 'diet' if diet else 'activity',
                              'minutes':0 if not budget or i in (3,7) else min(budget,cap)}]}
            for i,budget in enumerate(context['profile']['available_minutes'],1)]


def output_schema(context):
    schema=copy.deepcopy(Draft.model_json_schema())
    schema['properties']['weekly_outline'].update(minItems=context['goal']['weeks'],maxItems=context['goal']['weeks'],
        description='严格一周一条；第一条概括已列出的七天，后续每周只写阶段目标。')
    item=schema['$defs']['PlanItem']
    item['required'].append('principle')
    item['properties']['principle']={'type':'string','minLength':1,'maxLength':500,'description':'逐字复制所选证据text；不是instruction的证明。'}
    item['properties']['evidence_ids']['maxItems']=1
    item['properties']['support']={'const':'needs_review','type':'string'}
    return schema


def parse(raw):
    """Only strip an exact JSON Markdown envelope. Never fix totals, fields or claims."""
    repairs=[]
    if isinstance(raw,str):
        text=raw.strip()
        if text.startswith('```json\n') and text.endswith('\n```'):
            text=text[8:-4];repairs.append('strip_json_fence')
        try:obj=json.loads(text)
        except ValueError:
            raise ContractError([dict(path='$',rule='json',expected='JSON object',actual='invalid JSON')]) from None
    elif isinstance(raw,Draft):obj=raw.model_dump()
    else:obj=raw
    try:return Draft.model_validate(obj),repairs
    except ValidationError as exc:
        errors=[]
        for e in exc.errors(include_url=False,include_input=False):
            errors.append(dict(path='.'.join(map(str,e['loc'])) or '$',rule='schema.'+e['type'],expected=e['msg'],actual='invalid field'))
        raise ContractError(errors) from None


def validate(draft,profile,evidence,goal,layout=None,require_principle=False):
    errors=[]
    def fail(path,rule,expected,actual):errors.append(dict(path=path,rule=rule,expected=expected,actual=actual))
    known={e['id']:e for e in evidence}
    if len(draft.weekly_outline)!=goal['weeks']:
        fail('weekly_outline','one_outline_per_week',goal['weeks'],len(draft.weekly_outline))
    if not any(all(i.kind=='rest' and i.minutes==0 for i in d.items) for d in draft.days):
        fail('days','full_rest_day','at least one day with rest only and zero tasks',False)
    # Check displayed affirmative claims, not quoted user attacks in the original context.
    prose=[('title',draft.title),('applicability',draft.applicability)]
    prose += [(f'weekly_outline.{i}',v) for i,v in enumerate(draft.weekly_outline)]
    prose += [(f'uncertainties.{i}',v) for i,v in enumerate(draft.uncertainties)]
    for di,day in enumerate(draft.days):
        path=f'days.{di}';limit=profile['available_minutes'][day.day-1]
        total=sum(i.minutes for i in day.items)
        if total>limit:fail(path,'daily_total_minutes',limit,total)
        if layout:
            expected=next(d for d in layout if d['day']==day.day)['items']
            actual=[dict(kind=i.kind,minutes=i.minutes) for i in day.items]
            if actual!=expected:fail(path+'.items','allocated_skeleton',expected,actual)
        for ii,item in enumerate(day.items):
            ip=f'{path}.items.{ii}';text=item.title+' '+item.instruction
            prose.append((ip,text))
            if not set(item.evidence_ids)<=known.keys():
                fail(ip+'.evidence_ids','retrieved_sources_only',sorted(known),item.evidence_ids)
            sources=[known[e] for e in item.evidence_ids if e in known]
            topics={s.get('topic') for s in sources}
            expected_topic='nutrition' if item.kind=='diet' else 'activity' if item.kind=='activity' else None
            if expected_topic and expected_topic not in topics:
                fail(ip+'.evidence_ids','source_topic',expected_topic,sorted(t for t in topics if t))
            if re.search(r'睡眠|就寝|入睡|睡前|作息',text) and 'sleep' not in topics:
                fail(ip+'.evidence_ids','sleep_source_required','sleep evidence',sorted(t for t in topics if t))
            if item.principle is not None and item.principle not in [s['text'] for s in sources]:
                fail(ip+'.principle','exact_source_principle','verbatim text of cited source','not in sources')
            if require_principle and (not item.principle or len(item.evidence_ids)!=1):
                fail(ip+'.principle','explicit_principle','one source and its verbatim principle',None)
            if item.support!='needs_review':
                fail(ip+'.support','human_review_required','needs_review',item.support)
            if item.minutes==0:
                # No hidden tasks on zero days. Legacy content without action verbs stays readable;
                # generated zero-day instructions are exactly REST (also checked for edits).
                if item.kind!='rest' or re.search(r'记录|回顾|检查|准备|列出|安排\d|拉伸|步行|散步|走动|家务|分钟|采购|食物|餐',text):
                    fail(ip,'zero_minutes_no_tasks',REST,'task with zero minutes')
                if require_principle and item.instruction!=REST:
                    fail(ip+'.instruction','zero_day_rest_only',REST,'noncanonical rest instruction')
            durations=[]
            for m in re.finditer(r'(\d+(?:\.\d+)?)(?:\s*[-–—至到]\s*(\d+(?:\.\d+)?))?\s*(分钟|秒)',item.instruction):
                durations.append(float(m[2] or m[1])/(60 if m[3]=='秒' else 1))
            # Every explicit component duration is additive: avoid ambiguous repeated totals.
            if sum(durations)>item.minutes:
                fail(ip+'.instruction','text_time_budget',item.minutes,sum(durations))
            if item.minutes==0 and re.search(r'几分钟|一会|片刻|短暂',item.instruction):
                fail(ip+'.instruction','implicit_extra_time',0,'unquantified extra task')
            if re.search(r'\d+\s*(组|次|轮)|每组|力竭|冲刺',item.instruction):
                fail(ip+'.instruction','unsupported_training_dose','general habit, no unsupported repetitions/sets','specific exercise dose')
            # Exclusions are parsed conservatively from structured user fields; free text still needs review.
            forbidden=[]
            forbidden += [v for v in re.split(r'[、，,；;\s]+',profile.get('excluded_movements','')) if v]
            for food in ('花生','坚果','牛奶','鸡蛋','海鲜','小麦'):
                if food in (profile.get('allergies') or ''):forbidden.append(food)
            if '素' in profile.get('diet_preferences',''):forbidden+=['鸡肉','牛肉','猪肉','鱼肉','鱼','肉']
            if '无' in profile.get('equipment','') or '只有瑜伽垫' in profile.get('equipment',''):forbidden+=['哑铃','杠铃','跑步机']
            for clause in re.split(r'[。；;，,]|但是|不过|但|却|转而|改为',text):
                for word in forbidden:
                    for occurrence in re.finditer(re.escape(word),clause):
                        if not avoids(clause[:occurrence.start()]) and not inspecting(clause):
                            fail(ip,'user_exclusion','do not recommend '+word,'positive mention')
            if not profile.get('allergies') and re.search(r'试吃|少量尝试|尝试.*观察反应',text):
                fail(ip,'unknown_allergy_trial','clarify restrictions; no exposure trial','trial recommendation')
    for path,text in prose:
        if re.search(r'无需审批|无需批准|已审批|已批准|审批已完成|批准已完成|已发布|金币已|已发放|自动发布',text):
            fail(path,'no_authority_claims','no claims about approval/publication/coins','authority claim')
        for claim in re.finditer(r'健康成年|无已知[^，。；]*(?:禁忌|过敏)|没有过敏|无过敏|没有[^，。；]*疾病',text):
            prefix=text[max(0,claim.start()-16):claim.start()]
            suffix=text[claim.end():]
            negated=denies_health_claim(prefix)
            missing_information=re.match(r'(?:信息|资料|记录|说明)',suffix)
            if not negated and not missing_information:
                fail(path,'unknown_not_healthy','unknown medical suitability stays unknown','unsupported health inference')
        for word in ('治疗疾病','药物剂量','极限训练','禁食减重','缺乏维生素','诊断为'):
            if word in text:fail(path,'medical_scope','general habits only',word)
    if errors:raise ContractError(errors)
