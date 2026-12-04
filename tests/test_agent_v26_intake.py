from test_planning_v23_nutrition import product_client
from test_planning_v23_intake import proposal,chat_proposal


def test_current_intake_is_not_an_existing_cycle_target(product_client):
 c=product_client
 first=chat_proposal(c,dict(title='活动习惯',primary_domain='activity'))
 iid=first['actions'][0]['intake_id'];cid=first['conversation_id']
 wrong=chat_proposal(c,proposal(mode='create',target_plan_id=iid),cid=cid)
 assert wrong['tools_used'][0]['status']=='error'
 card=c.get('/api/planning/product/intakes/'+iid).json()
 assert card['revision']==1 and not c.get('/api/planning/rolling/cycles').json()
 corrected=chat_proposal(c,proposal(mode='create',target_plan_id=None),cid=cid)
 assert corrected['actions'][0]['intake_id']==iid
 assert c.get('/api/planning/product/intakes/'+iid).json()['missing_fields_count']==0


def test_date_requires_explicit_confirmation_even_when_minutes_are_known(product_client):
 c=product_client;body=proposal();body.pop('start_date')
 first=chat_proposal(c,body);iid=first['actions'][0]['intake_id']
 card=c.get('/api/planning/product/intakes/'+iid).json()
 assert card['missing_fields_count']>0 and not card['start_date_confirmed']
 assert any('日期' in q for q in card['questions'])
 again=chat_proposal(c,dict(start_date='2026-11-10'),cid=first['conversation_id'])
 card=c.get('/api/planning/product/intakes/'+again['actions'][0]['intake_id']).json()
 assert card['start_date_confirmed'] and not card['missing_fields_count']


def test_status_lookup_preserves_confirmed_constraints_without_repeating_old_drafts(product_client,monkeypatch):
 from backend.planning.intake import IntakeService
 from backend.context.builder import estimate
 from test_planning_v23_rich import rich_ready
 c=product_client
 cy=rich_ready(c,structured_constraints=dict(confirmed=True,legacy_reviewed=True,equipment_known=True,
     equipment_ids=['wall','chair','dumbbell'],experience_confirmed=True,allergy_status='known',excluded_activity_ids=['cycle_easy']))
 memory=c.post('/api/memories',json={'slot':'activity','content':'偏好舒适步行，仍遵守已确认时间和排除动作'}).json()
 planning=c.app.state.planning
 monkeypatch.setattr(planning.repo,'cycles',lambda:[dict(cy,id=f'synthetic-history-{i}') for i in range(6)])
 result=IntakeService(planning).context('synthetic-conversation','查询已有周期状态')
 assert len(result['cycles'])==6 and all('latest_draft' not in item for item in result['cycles'])
 assert result['profile']['structured_constraints']['excluded_activity_ids']==['cycle_easy']
 assert any(m['id']==memory['id'] and m['content']==memory['content'] for m in result['confirmed_memories'])
 assert result['personalization']['health_30d']['metrics']['sleep_hours']['mean'] is None
 assert result['latest_cycle_calendar']['days'][0]['date']==cy['start_date']
 assert result['latest_cycle_calendar']['days'][0]['day_offset']==0
 assert estimate(result)<c.app.state.settings.context_tool_budget


def test_cycle_day_zero_is_not_implicitly_monday(product_client):
 from backend.planning.intake import IntakeService
 service=IntakeService(product_client.app.state.planning)
 service.repo.cycles=lambda:[dict(id='synthetic-saturday',start_date='2026-11-14')]
 data=service.context('synthetic-calendar')
 assert data['latest_cycle_calendar']['days'][0]==dict(day_offset=0,date='2026-11-14',weekday='周六')
 assert data['latest_cycle_calendar']['days'][2]['weekday']=='周一'
