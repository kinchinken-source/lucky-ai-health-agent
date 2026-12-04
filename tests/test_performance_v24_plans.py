from test_planning_v22_api import client
from test_planning_v22_workflow import ready,approve
from backend.planning.rolling import RollingPlanningService

def test_batched_publication_projection_matches_original(client):
 cycle=approve(client,ready(client)).json();store=client.app.state.store;service=RollingPlanningService(client.app.state.planning)
 store.batch_reads=False;before=service.get(cycle['id']);store.batch_reads=True;assert service.get(cycle['id'])==before

import pytest
from test_planning_v22_boundaries import test_committed_publication_survives_checkpoint_failure_and_explicit_recovery as checkpoint_scenario

@pytest.mark.parametrize('method',['put','put_writes'])
def test_optimized_receipt_keeps_committed_publish_on_checkpoint_failure(client,monkeypatch,method):
 client.app.state.store.batch_reads=True
 checkpoint_scenario(client,monkeypatch,method)
