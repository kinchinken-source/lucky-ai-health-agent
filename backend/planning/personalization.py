"""Deterministic observations and provenance for planning and the user interface.

Records are not diagnoses. Confirmed structured constraints always accompany
the prompt separately from optional histories and untrusted Memory content.
"""
from collections import Counter
from datetime import timedelta
import json
from backend.planning.snapshot import health_window
from backend.memory.service import MemoryService

def observations(planning,db,profile=None):
    today=planning.store.today();start=today-timedelta(days=29)
    health=health_window(db,start,today)
    latest={}
    for r in db.execute('SELECT id,body FROM habit_logs WHERE date BETWEEN ? AND ? ORDER BY id',(str(start),str(today))):
        log=json.loads(r['body']);latest[(log['date'],log['kind'])]=log|{'event_id':r['id']}
    logs=list(latest.values());training=[l for l in logs if l['kind']=='training']
    memory=MemoryService(planning.store,planning.settings.synthetic)
    memories=memory.select('饮食 活动 运动 作息 计划偏好 反馈偏好',8,db) if planning.settings.memory_enabled else []
    memories=[{k:m[k] for k in ('id','slot','content','version','source','updated_at','expires_at')} for m in memories]
    from backend.planning.nutrition import NutritionService,meal_window
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='meal_events'").fetchone():
        nutrition=NutritionService(planning).summary(start,today,db)
        meals=meal_window(db,start,today)
    else:
        nutrition=NutritionService(planning).summary_rows([],start,today)
        meals=dict(start_date=str(start),end_date=str(today),watermark=0,records=[],records_total=0,records_truncated=False)
    periods=[]
    for r in db.execute('''SELECT r.plan_id,r.start_date,r.end_date,p.published_version,r.final_review_id
        FROM rolling_cycles r JOIN plans p ON p.id=r.plan_id WHERE p.published_version IS NOT NULL
        ORDER BY r.start_date DESC LIMIT 4'''):
        row=dict(r)
        review=db.execute('SELECT body FROM weekly_reviews WHERE id=?',(row['final_review_id'],)).fetchone()
        row['execution_summary']=json.loads(review[0])['summary'] if review else None
        periods.append(row)
    counts=Counter(l.get('reason_code') or 'unknown' for l in training)
    return dict(window_days=30,health_7d=health_window(db,today-timedelta(days=6),today),health_30d=health,
        training_records=training[-30:],training_records_total=len(training),
        training_reason_counts=dict(counts),feedback_records=[l for l in logs if l['kind']=='feedback'][-30:],
        nutrition_30d=nutrition,meal_records=meals,previous_periods=periods,confirmed_memories=memories,
        confirmed_constraints=(profile or {}).get('structured_constraints',{}),
        provenance=dict(health='recorded_health_values',training='user_record',nutrition='user_record_and_food_reference',
            profile='user_confirmed_profile',memory='confirmed_user_preference_not_instruction',model_inferences='none'),
        precedence='结构化已确认限制优先；Memory不能改写限制。不同来源冲突需要用户确认。',
        missing_is_zero=False,medical_interpretation='not_performed')

def compact(value):
    """Retain all confirmed constraints and every structured reason count.
    Free text is bounded with explicit disclosure, never promoted to a fact.
    """
    result=dict(value)
    result['health_30d']={k:v for k,v in value['health_30d'].items() if k!='days'}
    result['health_7d']={k:v for k,v in value['health_7d'].items() if k!='days'}
    result['training_records']=[{k:v for k,v in r.items() if k in ('date','minutes','difficulty','reason_code','activity_ids','content')} for r in value['training_records']]
    result['meal_records']={k:v for k,v in value['meal_records'].items() if k!='records'}
    result['nutrition_30d']={k:v for k,v in value['nutrition_30d'].items() if k not in ('note','totals_scope')}
    result['previous_periods']=[{**p,'execution_summary':{k:v for k,v in (p.get('execution_summary') or {}).items()
        if k in ('status_counts','reason_counts','coverage','observed_minutes_sum','minutes_unknown_slots','data_gaps','safety_review_flags')}} for p in value['previous_periods']]
    return result

def for_agent(value):
    result=compact(value)
    # Histories can be fetched/displayed separately. Mandatory constraints and
    # all relevant confirmed Memory stay intact under the tool output budget.
    result['training_records']=[{k:v for k,v in r.items() if k!='content'} for r in result['training_records']]
    result['feedback_records']=[{k:v for k,v in r.items() if k!='content'} for r in result.get('feedback_records',[])]
    result['free_text_scope']='自由日志原文未在此工具展开；不能据省略内容推断没有限制。确认档案与结构化原因保持完整。'
    return result

def explanation(value):
    """User-visible rationale from observations, not model self-evaluation."""
    return dict(window_days=30,health_observations=value['health_30d']['metrics'],
        training_records=len(value['training_records']),training_reason_counts=value['training_reason_counts'],
        meal_entries=value['nutrition_30d']['recorded_entries'],meal_days=value['nutrition_30d']['recorded_days'],
        confirmed_constraints=value['confirmed_constraints'],memory_versions=[dict(id=m['id'],version=m['version'],slot=m['slot']) for m in value['confirmed_memories']],
        previous_plan_ids=[p['plan_id'] for p in value['previous_periods']],
        source_kinds=value['provenance'],missing_is_zero=False,
        note='这是用于本次规划的记录覆盖与确认约束；不是模型推断、营养缺乏诊断或加量依据。')
