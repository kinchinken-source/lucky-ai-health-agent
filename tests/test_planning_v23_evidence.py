from backend.planning.population import applicability, eligible
from test_planning_v22_api import client
from test_planning_v22_workflow import ready


def test_older_population_requires_confirmed_age():
    old={'id':'who-activity-older-1'}
    assert applicability(old,{'adult_confirmed':True})=='age_confirmation_required'
    assert applicability(old,{'age_years':32})=='population_mismatch'
    assert applicability(old,{'age_years':70}) is None
    assert eligible([old],{'age_years':32})==[]


def test_newly_rendered_rest_does_not_claim_strength_support(client):
    cycle=ready(client)
    rest=[d for d in cycle['latest_draft']['days'] if d['items'][0]['kind']=='rest']
    assert len(rest)==2
    assert all(d['items'][0]['evidence_ids']==[] and d['items'][0]['principle'] is None for d in rest)


def test_metadata_population_issue_is_not_hidden_by_matching_topic(client):
    from backend.planning import structured
    from backend.planning.models import SlotOutput
    from backend.planning.snapshot import capture_manifest
    from backend.planning.rolling import RollingPlanningService
    cycle=ready(client)
    service=RollingPlanningService(client.app.state.planning)
    with service.store.connect() as db:
        _,_,ctx=capture_manifest(service,db,cycle['id'])
    choices=cycle['latest_draft']['selections']
    choices[0]['evidence_ids']=['who-activity-older-1']
    assert any(e['id']=='who-activity-older-1' for e in ctx['evidence'])
    result=structured.assess(SlotOutput(selections=choices),ctx)
    assert any(x['rule']=='age_confirmation_required' for x in result['review_issues'])
