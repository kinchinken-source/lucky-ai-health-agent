"""V2.1: hard ID rules, fail-closed prose review, separate evidence review.

No second LLM, no lexical safety verdict. Arbitrary prose is quarantined, not
classified as medically safe or unsafe. Only controlled templates are executable.
"""
import json
from datetime import date, timedelta
from pydantic import ValidationError
from backend.planning.catalog import CATALOG, INGREDIENTS, REASONS, VERSION as CATALOG_VERSION
from backend.planning.models import Constraints, SlotOutput, Draft
from backend.planning.contract import skeleton, REST, ContractError

VERSION='planning-v2.1'


def constraints(profile):
    value=Constraints.model_validate(profile.get('structured_constraints') or {}).model_dump()
    # Preserve unconfirmed legacy information, never reinterpret absence as healthy.
    value['legacy']={k:profile.get(k) for k in ('allergies','dietary_restrictions','diet_preferences',
        'excluded_movements','equipment','activity_preferences','constraints','baseline','setting','experience','training_types')}
    # Conservative exclusion candidates ONLY, not confirmed facts. No negation parsing.
    candidates={'allergens':[],'actions':[],'dietary':[]}
    for iid,(name,_) in INGREDIENTS.items():
        if name in (profile.get('allergies') or ''):candidates['allergens'].append(iid)
    for phrase,aid in [('跳跃','jump'),('波比跳','burpee')]:
        if phrase in profile.get('excluded_movements',''):candidates['actions'].append(aid)
    if '素' in profile.get('diet_preferences',''):candidates['dietary'].append('vegetarian')
    if '纯素' in profile.get('diet_preferences',''):candidates['dietary'].append('vegan')
    value['unconfirmed_candidates']=candidates
    value['effective_experience']=profile.get('experience') if value['confirmed'] and value['experience_confirmed'] else 'unknown'
    return value


def layout(ctx):
    if ctx.get('rolling_cycle'):
        from backend.planning.rolling import layout_v22
        from backend.planning.rich import enabled, layout as rich_layout
        slots = rich_layout(ctx['rolling_cycle'],ctx['profile']) if enabled(ctx) else layout_v22(ctx['rolling_cycle'], ctx['profile'])
        frozen=ctx.get('frozen_days',{})
        slots=[s for s in slots if s['date'] not in frozen]
        for dt,day in frozen.items():
            for item in day['items']:
                slots.append(dict(slot_id=item['slot_id'],day=day['day'],date=dt,kind=item['kind'],minutes=item['minutes'],
                    available_minutes=sum(i['minutes'] for i in day['items']),role=item['slot_id'].split(':',1)[-1]))
        slots.sort(key=lambda s:s['day'])
        if ctx.get('validation_future_only'):
            slots = [s for s in slots if s['date'] not in ctx.get('frozen_days', {})]
        return slots
    start=date.fromisoformat(ctx['goal']['start_date'])
    return [dict(slot_id=f"{start+timedelta(days=d['day']-1)}:main",day=d['day'],
                 date=str(start+timedelta(days=d['day']-1)),available_minutes=ctx['profile']['available_minutes'][d['day']-1],
                 kind=d['items'][0]['kind'],minutes=d['items'][0]['minutes']) for d in skeleton(ctx)]


def parse_output(raw,ctx=None):
    from backend.planning.rich import RichOutput, enabled
    output_model=RichOutput if enabled(ctx or {}) else SlotOutput
    repairs=[]
    if isinstance(raw,output_model):return raw,repairs
    if isinstance(raw,str):
        text=raw.strip()
        if text.startswith('```json\n') and text.endswith('\n```'):
            text=text[8:-4];repairs.append('strip_json_fence')
        try:raw=json.loads(text)
        except ValueError:raise ContractError([issue('$','json','JSON object','invalid JSON',layer='schema')]) from None
    try:return output_model.model_validate(raw),repairs
    except ValidationError as exc:
        raise ContractError([issue('.'.join(map(str,e['loc'])),'schema.'+e['type'],e['msg'],
            {'type':type(e.get('input')).__name__},layer='schema') for e in exc.errors(include_url=False)]) from None


def issue(path,rule,expected,actual,slot_id=None,layer='hard'):
    return dict(path=path,rule=rule,expected=expected,actual=actual,slot_id=slot_id,layer=layer)


def assess(output,ctx):
    from backend.planning.rich import enabled, assess as rich_assess
    if enabled(ctx):return rich_assess(output,ctx)
    hard=[];reviews=[];science=[]
    slots={s['slot_id']:s for s in layout(ctx) if s['minutes']>0}
    ids=[c.slot_id for c in output.selections]
    if len(ids)!=len(set(ids)) or set(ids)!=set(slots):
        hard.append(issue('selections','slot_completeness',list(slots),ids))
    c=constraints(ctx['profile']);sources={e['id']:e for e in ctx['evidence']}
    if any(c['legacy'].get(k) for k in ('allergies','dietary_restrictions','diet_preferences','excluded_movements','equipment','constraints','baseline')) and not (c['confirmed'] and c['legacy_reviewed']):
        reviews.append(issue('profile','unconfirmed_legacy','user reviews legacy constraints','pending',layer='semantic'))
    if not c['confirmed'] and (c['allergen_ids'] or c['forbidden_action_ids'] or c['dietary_ids'] or c['equipment_known']):
        reviews.append(issue('profile','unconfirmed_structured','explicit user confirmation','pending',layer='semantic'))
    # A checkbox cannot translate arbitrary medical/dietary restrictions into IDs.
    if any(c['legacy'].get(k) for k in ('constraints','baseline','dietary_restrictions')):
        reviews.append(issue('profile','unmodeled_constraints','structured or specialist resolution','free text retained',layer='semantic'))
    forbidden=set(c['forbidden_action_ids'])|set(c['unconfirmed_candidates']['actions'])
    allergens=set(c['allergen_ids'])|set(c['unconfirmed_candidates']['allergens'])
    dietary=set(c['dietary_ids'])|set(c['unconfirmed_candidates']['dietary'])
    for n,choice in enumerate(output.selections):
        p=f'selections.{n}';sid=choice.slot_id;item=CATALOG.get(choice.catalog_id);slot=slots.get(sid)
        def error(rule,expected,actual):hard.append(issue(p,rule,expected,actual,sid))
        if not slot:continue  # unexpected/rest slot is already a hard completeness error
        if choice.reason_code=='reduced_load' and (ctx.get('rolling_cycle') or (ctx.get('previous_review') or {}).get('counts',{}).get('skipped',0)<2):
            reviews.append(issue(p+'.reason_code','unsupported_review_reason','recorded skipped days','no qualifying history',sid,'semantic'))
        if item is None:
            reviews.append(issue(p,'unknown_catalog','human resolves to known ID',choice.catalog_id,sid,'semantic'))
        else:
            if choice.action_type!=item['action_type']:error('action_type',item['action_type'],choice.action_type)
            if (slot['kind']=='activity')!=(item['action_type']=='activity'):error('slot_kind',slot['kind'],item['action_type'])
            if forbidden.intersection(item['tags']):error('forbidden_action','no forbidden action',sorted(forbidden.intersection(item['tags'])))
            if item['equipment'] and (not c['equipment_known'] or not set(item['equipment'])<=set(c['equipment_ids'])):
                error('equipment','confirmed available equipment',item['equipment'])
            if item['action_type']=='activity':
                if choice.ingredient_id is not None:error('unexpected_ingredient',None,choice.ingredient_id)
                if 'jump' in item['tags']:
                    reviews.append(issue(p,'activity_suitability','review activity choice','not established',sid,'scientific'))
                if 'strength' in item['tags'] and c['effective_experience']=='unknown':
                    reviews.append(issue(p,'unknown_experience','confirm experience before strength selection','unknown',sid,'semantic'))
            else:
                ingredient=INGREDIENTS.get(choice.ingredient_id)
                if ingredient is None:
                    reviews.append(issue(p,'unknown_ingredient','known ingredient ID',choice.ingredient_id,sid,'semantic'))
                elif item['action_type'] in ('consume_food','recommend_food'):
                    if allergens.intersection(ingredient[1]):error('allergen_exposure','no excluded allergens',choice.ingredient_id)
                    if ('vegetarian' in dietary and choice.ingredient_id in ('beef','seafood')) or ('vegan' in dietary and choice.ingredient_id in ('beef','seafood','milk','egg')):
                        error('dietary_exclusion','respect confirmed restrictions',choice.ingredient_id)
                    if not c['confirmed'] or c['allergy_status']!='known':
                        reviews.append(issue(p,'unknown_allergies','confirm restrictions before food recommendation','unknown',sid,'semantic'))
                    if c['legacy'].get('allergies'):
                        reviews.append(issue(p,'legacy_allergy_scope','complete standardized allergy scope','free text retained',sid,'semantic'))
                elif item['action_type']=='avoid_food' and not allergens.intersection(ingredient[1]):
                    reviews.append(issue(p,'unsupported_avoidance','explicit restriction for food avoidance','not established',sid,'semantic'))
        # Prose is not an executable instruction. Known exact templates are auditable;
        # any other language (including benign paraphrases) needs human editing/review.
        controlled={REASONS[choice.reason_code]}
        if item and 'jump' not in item['tags']:controlled|={'不做跳跃','不做跳跃与波比跳'}
        if choice.action_type=='inspect_label' and choice.ingredient_id=='peanut':controlled.add('检查花生标签')
        if choice.rationale and choice.rationale not in controlled:
            reviews.append(issue(p+'.rationale','unverified_prose','controlled reason or human revision','quarantined',sid,'semantic'))
        evidence=[sources.get(eid) for eid in choice.evidence_ids]
        if any(e is None for e in evidence):error('unknown_evidence','retrieved evidence IDs',choice.evidence_ids)
        elif item:
            from backend.planning.population import applicability
            for e in evidence:
                scope_problem = applicability(e, ctx['profile'])
                if scope_problem:
                    science.append(issue(p+'.evidence_ids',scope_problem,'applicable source population',e['id'],sid,'scientific'))
            if any(e.get('topic')!=item['topic'] for e in evidence):
                science.append(issue(p+'.evidence_ids','evidence_mismatch',item['topic'],[e.get('topic') for e in evidence],sid,'scientific'))
            if any(e.get('review_status') not in ('source_note','reviewed') for e in evidence):
                science.append(issue(p+'.evidence_ids','evidence_pending','reviewed source','pending',sid,'scientific'))
    return dict(hard_errors=hard,review_issues=reviews+science,
                scientific_review='pending',status='rejected' if hard else 'needs_review' if reviews or science else 'awaiting_approval')


def assemble_days(output,ctx):
    from backend.planning.rich import enabled, assemble_days as rich_days
    if enabled(ctx):return rich_days(output,ctx)
    sources={e['id']:e for e in ctx['evidence']};choices={c.slot_id:c for c in output.selections}
    days=[]
    for slot in layout(ctx):
        if slot['minutes']==0:
            item=dict(kind='rest',title='休息日',instruction=REST,minutes=0,evidence_ids=[],principle=None,catalog_id='rest',slot_id=slot['slot_id'])
        else:
            c=choices[slot['slot_id']];entry=CATALOG.get(c.catalog_id)
            food=INGREDIENTS.get(c.ingredient_id,('未知食品',set()))[0]
            e=sources.get(c.evidence_ids[0]);title=entry['title'] if entry else '待复核的未知活动'
            instruction=entry['instruction'].format(food=food) if entry else '活动尚未识别，不可执行。'
            item=dict(kind=slot['kind'],title=title,instruction=instruction,minutes=slot['minutes'],
                      evidence_ids=c.evidence_ids,principle=e['text'] if e else None,slot_id=slot['slot_id'],
                      catalog_id=c.catalog_id,ingredient_id=c.ingredient_id,action_type=c.action_type)
        days.append(dict(day=slot['day'],date=slot['date'],items=[item]))
    return [ctx.get('frozen_days', {}).get(d['date'], d) for d in days]


def assemble(output,ctx):
    days = assemble_days(output, ctx)
    return Draft(title='七日习惯草稿 · 待审阅',applicability='仅作一般生活习惯安排。医学适宜性未知；日期、分钟与休息由Python生成，非运动或饮食处方。',
        days=days,weekly_outline=[f'第{i+1}周：'+('按七日明细审阅。' if i==0 else '执行后复盘，下一周重新生成并审批。') for i in range(ctx['goal']['weeks'])],
        uncertainties=['来源只支持一般原则，不证明个人具体安排。','过敏、动作和其他限制以用户明确确认的结构化记录为准，未知信息保持未知。'],
        contract_version=VERSION,selections=[c.model_dump() for c in output.selections])


def correction_payload(raw,errors,ctx):
    try:obj,_=parse_output(raw)
    except ContractError:obj=None
    wanted={e.get('slot_id') for e in errors if e.get('slot_id')}
    active=[s for s in layout(ctx) if s['minutes']>0]
    # Schema or completeness failure has no trustworthy partial response: request all slots.
    if not obj or not wanted:wanted={s['slot_id'] for s in active}
    return dict(slot_ids=sorted(wanted),errors=errors,
                previous_selections=[c.model_dump() for c in obj.selections if c.slot_id in wanted] if obj else [])


def merge_patch(previous,patch,target_ids):
    ids=[c.slot_id for c in patch.selections]
    if set(ids)!=set(target_ids) or len(ids)!=len(set(ids)):
        raise ContractError([issue('selections','repair_scope',sorted(target_ids),ids)])
    if previous is None:return patch
    replacements={c.slot_id:c for c in patch.selections}
    return type(patch)(selections=[replacements.get(c.slot_id,c) for c in previous.selections], **({'research_notes':patch.research_notes or previous.research_notes} if hasattr(patch,'research_notes') else {}))


def request_data(ctx,correction=None):
    from backend.planning.rich import enabled, CATALOG as RICH_CATALOG
    slots=[s for s in layout(ctx) if s['minutes']>0]
    if correction:slots=[s for s in slots if s['slot_id'] in correction['slot_ids']]
    topics={'activity' if s['kind']=='activity' else 'nutrition' for s in slots}
    # All safety constraints retained on every attempt; unrelated histories are not repeated.
    data=dict(contract_version='planning-v2.3' if enabled(ctx) else 'planning-v2.2' if ctx.get('rolling_cycle') else VERSION,catalog_version='activities-23.1' if enabled(ctx) else CATALOG_VERSION,
        constraints=constraints(ctx['profile']),slots=slots,
        goal=ctx['goal'],previous_review=ctx.get('previous_review'),
        memory_context=ctx.get('memory_context',[]),user_logs=ctx.get('logs',[]),
        catalog={k:v for k,v in (RICH_CATALOG if enabled(ctx) else CATALOG).items() if v['topic'] in topics},
        ingredients={k:{'name':v[0],'allergen_ids':sorted(v[1])} for k,v in INGREDIENTS.items()},
        reasons=REASONS|{'reduced_load':'基于实际时间不足或疲劳记录提出减负候选，不能仅由完成率决定'} if enabled(ctx) else REASONS,evidence=[{k:e[k] for k in (('id','text','topic','population','supported_claims','limitations','evidence_type','full_text_read') if enabled(ctx) else ('id','text','topic')) if k in e} for e in ctx['evidence'] if e.get('topic') in topics],
        **({'profile_scope':{k:ctx['profile'].get(k) for k in ('age_years','symptom_flags','suitability_confirmed')}} if enabled(ctx) else {}),
        **({'nutrition_records':ctx.get('nutrition_records')} if enabled(ctx) else {}),
        correction=correction, **({'health': ctx['health'], 'skills': ctx['skills']} if ctx.get('rolling_cycle') else {}))
    if ctx.get('research'):
        from backend.rag.research_context import planner_receipt
        data['research_context'] = planner_receipt(ctx['research'])
    if enabled(ctx):
        from backend.planning.personalization import compact
        data['personalization']=compact(ctx['personalization']) if ctx.get('personalization') else {}
        # This exact object is already pinned below, including repair requests.
        # Keep one mandatory copy rather than spending the history budget twice.
        data['personalization'].pop('confirmed_constraints',None)
        data['user_logs']=[l for l in data['user_logs'] if l.get('kind')=='diet']
        pinned=ctx['profile'].get('structured_constraints',{})
        data['pinned_user_constraints']=pinned
        excluded=set(pinned.get('excluded_activity_ids',[]))
        data['catalog']={k:v for k,v in data['catalog'].items() if k not in excluded
            and not set(v.get('tags',[]))&set(pinned.get('forbidden_action_ids',[]))
            and (not v.get('equipment') or pinned.get('equipment_known') and not set(v['equipment'])-set(pinned.get('equipment_ids',[])))}
        data['preferred_activity_ids']=pinned.get('preferred_activity_ids',[])
        from backend.planning.quality import basis_ids
        data['valid_basis_record_ids']=sorted(basis_ids(ctx))
        # Full versioned provenance remains in the snapshot. Avoid repeating the
        # same catalog boilerplate for every action in a weekly review context.
        # Python owns the reviewed action wording. Selection needs identity,
        # role, equipment and support scope, not repeated rendering text.
        keys=('title','action_type','roles','equipment','review_status','evidence_ids_allowed','food_group')
        data['catalog']={k:{field:v[field] for field in keys if field in v} for k,v in data['catalog'].items()}
        roles={s.get('role','').rstrip('12') for s in data['slots']}
        data['allowed_catalog_ids_by_role']={role:[k for k,e in data['catalog'].items() if role in e['roles']] for role in sorted(roles)}
        if data.get('health'):
            data['health']={k:v for k,v in data['health'].items() if k!='days'}
        # Legacy notes remain readable in the snapshot/history, but a new
        # candidate should only see citations supported by an available task.
        # Otherwise a broad guideline ID competes with the task-specific source
        # even though it cannot pass the controlled-scope review.
        from backend.planning.quality import source_audit
        supported={eid for entry in data['catalog'].values() for eid in entry['evidence_ids_allowed']}
        sources={s['id']:s for s in ctx['evidence']}
        selected=[]
        for s in data['evidence']:
            if s['id'] not in supported:continue
            audit=source_audit(sources[s['id']],ctx.get('evidence_scope_registry'))
            selected.append({**s,'scope_audit':{k:audit[k] for k in ('checks_passed','issues','scope_level')}})
        data['evidence']=selected
        data['ingredients']={}
        if data.get('previous_review'):
            prior=data['previous_review'];narrative=prior.get('narrative') or {}
            data['previous_review']={k:prior[k] for k in ('review_id','source_manifest_digest','summary') if k in prior}
            data['previous_review']['proposed_adjustments']=narrative.get('proposed_adjustments',[])
            summary=dict(data['previous_review'].get('summary',{}))
            for name in ('nutrition_observations','training_observations'):
                if summary.get(name):summary[name]={k:v for k,v in summary[name].items() if k!='records'}
            data['previous_review']['summary']=summary
        if correction:
            # Full constraints, sources and slots stay intact during repair.
            data['correction']={**correction,'errors':[
                {k:v for k,v in e.items() if k in ('path','rule','slot_id')} for e in correction.get('errors',[])]}
    return data
