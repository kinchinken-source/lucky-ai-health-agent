from uuid import uuid4
from datetime import timedelta
import pytest

from backend.planning.rich import RichOutput, CATALOG
from backend.planning.structured import request_data
from test_planning_v22_api import client
from test_planning_v22_workflow import approve


class RichFixturePlanner:
    synthetic=True
    def generate(self,context,correction=None):
        data=request_data(context,correction);out=[];habits=['balanced_plate','fruit_variety','whole_grain','protein_variety','ingredient_check','meal_routine','legume_habit']
        for s in data['slots']:
            role=s['role'].rstrip('12')
            options=[(k,e) for k,e in CATALOG.items() if role in e['roles'] and e['review_status']=='source_note_checked' and not set(e['equipment'])-set(data['constraints']['equipment_ids'])]
            if role=='habit':k=habits[(s['day']-1)%len(habits)];e=CATALOG[k]
            else:k,e=options[(s['day']+int(s['role'][-1]) if s['role'][-1:].isdigit() else s['day'])%len(options)]
            out.append(dict(slot_id=s['slot_id'],catalog_id=k,action_type=e['action_type'],evidence_ids=e['evidence_ids_allowed']))
        return RichOutput(selections=out),{}


def rich_ready(client,domain='activity',focus='strength',**profile_changes):
    client.app.state.planning.provider=RichFixturePlanner()
    profile=dict(age_years=34,available_minutes=[30]*7,adult_confirmed=True,general_lifestyle_confirmed=True,
        suitability_confirmed=True,training_days=[0,1,3,4,5],structured_constraints=dict(confirmed=True,
        legacy_reviewed=True,equipment_known=True,equipment_ids=['wall','chair','dumbbell','resistance_band','bicycle'],
        experience_confirmed=True,allergy_status='known'))|profile_changes
    assert client.put('/api/planning/profile',json=profile).status_code==200
    result=client.post('/api/planning/rolling/goals',json=dict(contract_version='planning-v2.3',title='合成丰富习惯目标',primary_domain=domain,focus=focus))
    assert result.status_code==201,result.text
    response=client.post('/api/planning/rolling/cycles',json=dict(goal_id=result.json()['id'],start_date=str(client.app.state.store.today()),idempotency_key=str(uuid4())))
    assert response.status_code==201,response.text
    return response.json()


def test_rich_activity_is_multislot_and_uses_confirmed_budget_not_fifteen_cap(client):
    cycle=rich_ready(client)
    draft=cycle['latest_draft']
    assert draft['contract_version']=='planning-v2.3' and cycle['status']=='awaiting_approval'
    assert len(draft['days'][0]['items'])==4
    assert sum(i['minutes'] for i in draft['days'][0]['items'])==30
    assert draft['weekly_summary']['planned_actionable_slots']==20
    assert all(e['id']!='who-activity-older-1' for e in draft['input_snapshot']['evidence'])
    assert approve(client,cycle).status_code==200


def test_nutrition_has_actual_record_tasks_and_varied_habits(client):
    cycle=rich_ready(client,'nutrition','balanced_foods')
    choices=cycle['latest_draft']['selections']
    assert len(choices)==14
    assert sum(c['catalog_id']=='record_meal' for c in choices)==7
    assert len({c['catalog_id'] for c in choices if c['action_type']=='habit'})>=3
    assert cycle['status']=='awaiting_approval'


def test_symptoms_are_not_cleared_by_general_confirmation(client):
    cycle=rich_ready(client,symptom_flags=['knee_discomfort'])
    assert cycle['status']=='needs_review'
    assert approve(client,cycle).status_code==422


def test_second_slot_execution_and_future_amendment_keep_past_version(client):
    cycle=rich_ready(client)
    published=approve(client,cycle).json()
    item=published['effective_schedule'][0]['items'][1]
    response=client.post('/api/planning/rolling/cycles/'+cycle['id']+'/executions',json=dict(
        idempotency_key=str(uuid4()),slot_id=item['slot_id'],assigned_plan_version=1,status='partial',actual_minutes=None,reason_code='time_shortage'))
    assert response.status_code==200,response.text
    assert len(response.json()['execution'])==20
    choices=published['latest_draft']['selections']
    edit=client.put('/api/planning/rolling/cycles/'+cycle['id']+'/slots',json=dict(
        idempotency_key=str(uuid4()),version=1,expected_cycle_revision=published['revision'],output={'selections':choices}))
    assert edit.status_code==200,edit.text
    assert edit.json()['latest_draft']['days'][0]==cycle['latest_draft']['days'][0]
    assert approve(client,edit.json()).status_code==200
    review=client.post('/api/planning/rolling/cycles/'+cycle['id']+'/reviews',json=dict(idempotency_key=str(uuid4()),mode='interim'))
    assert review.status_code==200,review.text
    assert review.json()['summary']['elapsed_actionable_slots']==4
    assert review.json()['summary']['status_counts']['not_recorded']==3


def test_rich_repair_context_keeps_constraints_and_excludes_catalog_boilerplate(client):
    from backend.context.builder import estimate
    from backend.planning.rolling import RollingPlanningService
    from backend.planning.snapshot import capture_manifest
    cy=rich_ready(client);service=RollingPlanningService(client.app.state.planning)
    with service.store.connect() as db:_,_,context=capture_manifest(service,db,cy['id'])
    data=request_data(context,{'slot_ids':[c['slot_id'] for c in cy['latest_draft']['selections']],
        'previous_selections':cy['latest_draft']['selections'],'errors':[{'rule':'slot_completeness','path':'selections','expected':['repeated-slot']*100,'actual':'bad'}]})
    assert data['constraints']['equipment_ids']==context['profile']['structured_constraints']['equipment_ids']
    assert all('evidence_ids_allowed' in e and 'instruction' not in e for e in data['catalog'].values())
    assert data['correction']['errors']==[{'rule':'slot_completeness','path':'selections'}]
    assert estimate(data)<20000


def test_vegan_habit_wording_uses_confirmed_restrictions(client):
    cycle=rich_ready(client,'nutrition','varied_protein',structured_constraints=dict(confirmed=True,
        legacy_reviewed=True,equipment_known=True,experience_confirmed=True,dietary_ids=['vegan'],allergy_status='unknown'))
    item=next(i for d in cycle['latest_draft']['days'] for i in d['items'] if i['catalog_id']=='protein_variety')
    assert '植物蛋白' in item['instruction'] and '蛋奶' not in item['instruction']


def test_short_activity_edit_uses_persisted_rich_contract_instead_of_union_guess(client):
    cy=rich_ready(client,available_minutes=[0,0,0,0,0,20,0],training_days=[5])
    assert len(cy['latest_draft']['selections'])==3
    r=client.put('/api/planning/rolling/cycles/'+cy['id']+'/slots',json=dict(idempotency_key=str(uuid4()),version=1,
        expected_cycle_revision=cy['revision'],output={'selections':cy['latest_draft']['selections']}))
    assert r.status_code==200,r.text
    assert r.json()['latest_draft']['contract_version']=='planning-v2.3' and r.json()['version']==2
