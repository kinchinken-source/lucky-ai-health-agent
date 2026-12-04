from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from backend.api.app import create_app
from backend.config import Settings
from test_backend import FakeProvider


@pytest.fixture
def product_client(tmp_path):
    settings=Settings(db_path=tmp_path/'product.sqlite',synthetic=True,synthetic_date='2026-11-10',
        planning_enabled=True,planning_rolling_enabled=True,planning_demo=True,agent_product_enabled=True)
    with TestClient(create_app(settings,FakeProvider()),raise_server_exceptions=False) as c:yield c


def meal(client,**changes):
    return client.post('/api/planning/product/meals',json=dict(idempotency_key=str(uuid4()),
        date='2026-11-10',meal='lunch',food_name='实际米饭',food_group='grains')|changes)


def test_missing_portions_and_unknown_food_never_become_zero(product_client):
    c=product_client
    result=meal(c,portion_text='一碗，未称重')
    assert result.status_code==200,result.text
    assert all(v is None for v in result.json()['nutrition'].values())
    summary=c.get('/api/planning/product/nutrition-summary').json()
    assert summary['nutrients']['energy_kcal']['known_subtotal'] is None
    assert summary['nutrients']['energy_kcal']['complete_total'] is None
    assert summary['unrecorded_days']==6 and not summary['missing_is_zero']


def test_verified_usda_reference_calculates_only_explicit_grams(product_client):
    c=product_client;food=c.get('/api/planning/product/foods?q=米饭').json()[0]
    r=meal(c,food_id=food['id'],grams=150)
    assert r.status_code==200,r.text
    assert r.json()['nutrition']['energy_kcal']==round(food['nutrients_per_100g']['energy_kcal']*1.5,4)
    assert r.json()['food_source']['license']=='CC0-1.0'
    assert meal(c,food_id=food['id']).json()['nutrition']['energy_kcal'] is None
    summary=c.get('/api/planning/product/nutrition-summary').json()
    assert summary['nutrients']['energy_kcal']['complete_total'] is None
    assert summary['nutrients']['energy_kcal']['observed_entries']==1


def test_meal_replay_edit_and_retraction_preserve_audit(product_client):
    c=product_client;key=str(uuid4())
    first=meal(c,idempotency_key=key).json()
    assert meal(c,idempotency_key=key).json()==first
    assert meal(c,idempotency_key=key,grams=100).status_code==409
    edited=meal(c,record_id=first['record_id'],expected_revision=1,portion_text='更正份量')
    assert edited.status_code==200
    assert len(c.get('/api/planning/product/meals').json())==1
    assert meal(c,record_id=first['record_id'],expected_revision=1).status_code==409
    assert meal(c,record_id=first['record_id'],expected_revision=2,deleted=True).status_code==200
    assert c.get('/api/planning/product/meals').json()==[]
    assert len(c.get('/api/planning/product/meals/'+first['record_id']+'/history').json())==3


def test_label_scope_does_not_claim_allergen_free(product_client):
    c=product_client
    c.put('/api/planning/profile',json=dict(available_minutes=[20]*7,
        structured_constraints=dict(confirmed=True,allergy_status='known',allergen_ids=['milk'])))
    result=c.post('/api/planning/product/label-check',json=dict(ingredients='无牛奶说明待核对',label_complete=True)).json()
    assert result['status']=='possible_match'
    assert c.post('/api/planning/product/label-check',json={}).json()['status']=='unknown'
    assert c.post('/api/planning/product/label-check',json=dict(declared_allergens=['milk'])).json()['status']=='declared_match'


def test_product_migration_retries_without_rewriting_records(product_client):
    c=product_client;meal(c)
    c.app.state.planning.initialize();c.app.state.planning.initialize()
    assert len(c.get('/api/planning/product/meals').json())==1
    with c.app.state.store.connect() as db:
        assert db.execute('SELECT COUNT(*) FROM schema_migrations WHERE version=11').fetchone()[0]==1


def test_summary_covers_more_than_one_ui_page_without_losing_records(product_client):
    from backend.planning.nutrition import NutritionService,MealInput
    from uuid import uuid4
    service=NutritionService(product_client.app.state.planning)
    food=service.foods()[0];today=service.store.today()
    for i in range(301):
        service.record(MealInput(idempotency_key=uuid4(),date=today,meal='lunch',food_name=food['name'],food_id=food['id'],grams=100))
    assert len(service.entries(today,today))==300
    result=service.summary(today,today)
    assert result['recorded_entries']==301
    assert result['nutrients']['energy_kcal']['observed_entries']==301
    assert result['nutrients']['energy_kcal']['known_subtotal']==round(food['nutrients_per_100g']['energy_kcal']*301,4)


def test_actual_training_logs_reuse_versions_and_reject_future(product_client):
    c=product_client;body=dict(date='2026-11-10',kind='training',content='合成实际哑铃活动，时长未记录',version=0)
    first=c.post('/api/planning/product/training-logs',json=body);assert first.status_code==200
    assert first.json()['minutes'] is None
    assert c.post('/api/planning/product/training-logs',json=body).status_code==409
    assert c.post('/api/planning/product/training-logs',json=body|{'date':'2026-11-11'}).status_code==422
    assert len(c.get('/api/planning/logs').json())==1
