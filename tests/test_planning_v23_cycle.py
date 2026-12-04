from datetime import timedelta
from uuid import uuid4
from test_planning_v23_nutrition import product_client,meal
from test_planning_v23_rich import rich_ready,RichFixturePlanner
from test_planning_v22_workflow import approve


class ReviewFixture(RichFixturePlanner):
    calls=0
    def explain_review(self,data):
        self.calls+=1
        ids=[r['slot_id'] for r in data['actual_records'] if r['reason_code']=='time_shortage']
        previous=data['profile_scope']['prior_planned_minutes']
        return dict(observations=['实际记录显示部分任务因时间不足未完成。'],limitations=['未记录不当作0，适宜性待人工审核。'],
            proposed_adjustments=[dict(reason='time_shortage',change='reduce_workload',basis_slot_ids=ids,
                description='下一周期提出更短任务候选，仍需用户审阅。',proposed_daily_minutes=[min(n,20) for n in previous])]),{}


def test_full_cycle_explanation_and_unapproved_successor_use_actual_facts(product_client):
    c=product_client
    cycle=rich_ready(c)
    provider=ReviewFixture();c.app.state.planning.provider=provider
    cycle=approve(c,cycle).json()
    item=cycle['effective_schedule'][0]['items'][1]
    response=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/executions',json=dict(
        idempotency_key=str(uuid4()),slot_id=item['slot_id'],assigned_plan_version=1,status='partial',actual_minutes=None,
        reason_code='time_shortage',feedback='当天工作占用时间'))
    assert response.status_code==200,response.text
    now=c.app.state.store.now();c.app.state.store.now=lambda:now+timedelta(days=7)
    key=str(uuid4());request=dict(idempotency_key=key,mode='final',explain=True)
    path='/api/planning/rolling/cycles/'+cycle['id']
    report=c.post(path+'/reviews',json=request)
    assert report.status_code==200,report.text
    report=report.json()
    assert report['narrative_status']=='pending_human_review' and provider.calls==1
    assert report['summary']['status_counts']['partial']==1
    assert report['summary']['status_counts']['not_recorded']==19
    assert report['summary']['observed_minutes_sum'] is None
    assert c.post(path+'/reviews',json=request).json()['narrative']==report['narrative']
    assert provider.calls==1
    close_body=dict(idempotency_key=str(uuid4()),final_review_id=report['review_id'],expected_cycle_revision=cycle['revision'],
        close_reason='window_ended',missing_data_acknowledged=True,prepare_next=True)
    result=c.post(path+'/close',json=close_body)
    assert result.status_code==200,result.text
    result=result.json();next_cycle=result['next_cycle']
    assert next_cycle['published_version'] is None and next_cycle['previous_plan_id']==cycle['id']
    assert next_cycle['latest_draft']['execution_summary']['reason_counts']['time_shortage']==1
    assert next_cycle['latest_draft']['weekly_summary']['planned_minutes']<cycle['latest_draft']['weekly_summary']['planned_minutes']
    assert c.post(path+'/close',json=close_body).json()['next_plan_id']==next_cycle['id']
    with c.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM rolling_cycles').fetchone()[0]==2
        assert db.execute("SELECT COUNT(*) FROM plan_approvals WHERE action='approve'").fetchone()[0]==1
    assert approve(c,next_cycle,missing_data_acknowledged=True).status_code==200


def test_meal_late_entry_invalidates_nutrition_review_and_draft(product_client):
    c=product_client;cycle=rich_ready(c,'nutrition','balanced_foods')
    cycle=approve(c,cycle).json()
    report=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/reviews',json=dict(idempotency_key=str(uuid4()),mode='final')).json()
    assert report['summary']['nutrition_observations']['records']==[]
    assert meal(c,food_name='合成早餐',portion_text='份量未知').status_code==200
    stale=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/close',json=dict(idempotency_key=str(uuid4()),
        final_review_id=report['review_id'],expected_cycle_revision=cycle['revision'],close_reason='early_end',missing_data_acknowledged=True))
    assert stale.status_code==409


def test_explicit_active_rest_remains_distinct_from_missing(product_client):
    c=product_client;cycle=approve(c,rich_ready(c)).json();item=cycle['effective_schedule'][0]['items'][1]
    result=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/executions',json=dict(idempotency_key=str(uuid4()),
        slot_id=item['slot_id'],assigned_plan_version=1,status='skipped',reason_code='other',reason_detail='active_rest',feedback='主动休息'))
    assert result.status_code==200,result.text
    report=c.post('/api/planning/rolling/cycles/'+cycle['id']+'/reviews',json=dict(idempotency_key=str(uuid4()))).json()
    assert report['summary']['reason_counts']['active_rest']==1
    assert report['summary']['status_counts']['not_recorded']==3
    assert report['summary']['safety_review_flags']==[]


def test_progress_projects_observed_data_without_zero_filling(product_client):
    c=product_client;approve(c,rich_ready(c))
    result=c.get('/api/planning/product/progress')
    assert result.status_code==200,result.text
    period=result.json()['periods'][0]
    assert period['summary']['observed_minutes_sum'] is None
    assert period['summary']['status_counts']['not_recorded']==4
    assert result.json()['scientific_review']=='pending'


def test_missing_record_basis_and_explicit_review_retry_are_bounded(product_client):
    class BrokenThenFixed(ReviewFixture):
        calls=0
        def explain_review(self,data):
            self.calls+=1
            slot=next(iter(product_client.get('/api/planning/rolling/cycles').json()[0]['execution']))['slot_id']
            basis='invented-slot' if self.calls==1 else slot
            return dict(observations=['执行记录存在缺口。'],limitations=['缺失不等于0。'],proposed_adjustments=[dict(reason='missing_data',change='seek_review',basis_slot_ids=[basis],description='先补充记录，再审阅候选。')]),{'prompt_tokens':10,'completion_tokens':10}
    c=product_client;cy=approve(c,rich_ready(c)).json();provider=BrokenThenFixed();c.app.state.planning.provider=provider
    path='/api/planning/rolling/cycles/'+cy['id']+'/reviews';body=dict(idempotency_key=str(uuid4()),mode='final',explain=True)
    failed=c.post(path,json=body).json();assert failed['narrative_status']=='failed'
    assert c.post(path,json=body).json()['narrative_status']=='failed' and provider.calls==1
    fixed=c.post(path,json=body|dict(retry_explanation=True)).json()
    assert fixed['narrative_status']=='pending_human_review' and provider.calls==2
    c.post(path,json=body|dict(retry_explanation=True));assert provider.calls==2


def test_supplementary_training_is_grounded_but_not_double_counted(product_client):
    c=product_client;cy=approve(c,rich_ready(c)).json()
    c.post('/api/planning/product/training-logs',json=dict(date='2026-11-10',kind='training',content='合成额外舒适步行',minutes=12,version=0))
    report=c.post('/api/planning/rolling/cycles/'+cy['id']+'/reviews',json=dict(idempotency_key=str(uuid4()))).json()
    assert report['summary']['status_counts']['completed']==0
    assert report['summary']['training_observations']['records'][0]['minutes']==12
