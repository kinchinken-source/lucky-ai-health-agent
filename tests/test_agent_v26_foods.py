import hashlib,json
from uuid import uuid4
from pathlib import Path
import pytest
from backend.config import ROOT
from test_planning_v23_nutrition import product_client

def test_official_food_snapshot_has_traceable_values_and_units():
 from scripts.data.build_foods_v26 import FIELDS,normalize
 folder=ROOT/'knowledge/v26';foods=json.loads((folder/'foods.json').read_text());raw=json.loads((folder/'fdc_selected_raw.json').read_text())
 assert len(foods)>=50 and {'grains','protein','vegetables','fruit','legumes','dairy'}<=set(f['food_group'] for f in foods)
 for food,record in zip(foods,raw):
  assert food['fdc_id']==record['fdcId'] and food['license']=='CC0-1.0'
  assert food['raw_sha256']==hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
  assert food['reference_amount']==100 and food['reference_unit']=='g'
  by_id={n['nutrient']['id']:n for n in record['foodNutrients']}
  for key,value in food['nutrients_per_100g'].items():
   if value is None:continue
   ref=food['nutrient_provenance'][key];assert by_id[ref['nutrient_id']]['amount']==value
   assert by_id[ref['nutrient_id']]['nutrient']['unitName'].lower()==ref['unit']
 sample=dict(record,foodNutrients=[dict(nutrient=dict(id=1003,unitName='mg'),amount=20)])
 with pytest.raises(ValueError):normalize(sample,dict(name='invalid',food_group='protein',allergen_candidates=[]),dict(retrieved_at='2026-11-14',archive_sha256='x',dataset_release='test'))

def test_composed_meal_sums_known_parts_preserves_unknown_and_audit(product_client):
 c=product_client;foods=c.get('/api/planning/product/foods').json();assert len(foods)>=58
 rice=next(f for f in foods if f['id']=='FDC:168878');key=str(uuid4())
 body=dict(idempotency_key=key,date='2026-11-10',meal='lunch',food_name='合成组合午餐',components=[
  dict(food_name='熟米饭',food_id=rice['id'],grams=200),dict(food_name='未称重配菜',food_group='vegetables')])
 r=c.post('/api/planning/product/meals',json=body);assert r.status_code==200,r.text
 data=r.json();assert data['nutrition']['energy_kcal'] is None
 assert data['nutrition_details']['energy_kcal']['known_subtotal']==260
 assert data['nutrition_details']['energy_kcal']['unknown_components']==1
 assert c.post('/api/planning/product/meals',json=body).json()==data
 stats=c.get('/api/planning/product/nutrition-summary').json();assert stats['nutrients']['energy_kcal']['known_subtotal']==260
 assert stats['nutrients']['energy_kcal']['complete_total'] is None
 assert stats['food_group_entry_counts']['grains']==1 and stats['unrecorded_days']==6
 edit=body|dict(idempotency_key=str(uuid4()),record_id=data['record_id'],expected_revision=1)
 edit['components']=[dict(food_name='熟米饭',food_id=rice['id'],grams=100)]
 assert c.post('/api/planning/product/meals',json=edit).status_code==200
 assert len(c.get('/api/planning/product/meals/'+data['record_id']+'/history').json())==2
 assert c.get('/api/planning/product/nutrition-summary').json()['nutrients']['energy_kcal']['known_subtotal']==130

def test_composition_cannot_double_count_top_level_weight(product_client):
 c=product_client
 r=c.post('/api/planning/product/meals',json=dict(idempotency_key=str(uuid4()),date='2026-11-10',meal='dinner',food_name='组合',grams=100,components=[dict(food_name='unknown')]))
 assert r.status_code==422

def test_legacy_request_replay_keeps_original_fingerprint(product_client):
 from backend.planning.nutrition import MealInput
 from backend.planning.repository import encode
 c=product_client;repo=c.app.state.planning.repo;key=str(uuid4());data=MealInput(idempotency_key=key,date='2026-11-10',meal='lunch',food_name='历史未知食品')
 payload=data.model_dump(mode='json',exclude={'idempotency_key','components'});old=payload|dict(record_id=str(uuid4()),revision=1,nutrition={})
 with c.app.state.store.connect() as db:
  db.execute('INSERT INTO meal_events(user_id,record_id,revision,request_key,payload_hash,body,created_at) VALUES(1,?,1,?,?,?,?)',(old['record_id'],key,repo.digest(payload),encode(old),repo.stamp()))
 assert c.post('/api/planning/product/meals',json=data.model_dump(mode='json')).json()==old
