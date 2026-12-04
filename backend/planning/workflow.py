"""Durable graph stores references ONLY. Private context is reloaded inside nodes."""
from typing import TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.types import interrupt


class PlanState(TypedDict, total=False):
    plan_id: str
    action: str
    approval_key: str
    approved_version: int
    operation_id: str
    candidate_version: int
    approval_intent_id: str
    gate: str


def compile_workflow(service, saver):
    if getattr(service, 'rolling_contract', False):
        return compile_rolling_workflow(service, saver)
    def collect(state):
        service.check_current(state['plan_id'])
        return {}

    def draft(state):
        service.generate(state['plan_id'])
        return {}

    def validate(state):
        service.validate_saved(state['plan_id'])
        return {}

    def approval(state):
        # Re-executes on resume. Never write a side effect before interrupt().
        service.check_current(state['plan_id'])
        decision=interrupt({'plan_id':state['plan_id'],'action_required':'review_in_plan_center'})
        return {'action':decision['action'],'approval_key':decision['idempotency_key'],
                'approved_version':decision['version']}

    def publish(state):
        service.publish(state['plan_id'],state['approved_version'],state['approval_key'])
        return {}

    graph=StateGraph(PlanState)
    for name,fn in [('collect',collect),('draft',draft),('validate',validate),('approval',approval),('publish',publish)]:
        graph.add_node(name,service.node(name,fn))
    graph.add_edge(START,'collect');graph.add_edge('collect','draft');graph.add_edge('draft','validate')
    graph.add_edge('validate','approval')
    graph.add_conditional_edges('approval',lambda s:'publish' if s['action']=='approve' else END,{'publish':'publish',END:END})
    graph.add_edge('publish',END)
    return graph.compile(checkpointer=saver)


def compile_rolling_workflow(service, saver):
    def approval(state):
        with service.store.connect() as db:
            committed = service.publication_receipt(db, state['plan_id'], state['operation_id'])
            if committed:return {'approval_intent_id': committed['intent_id']}
        service.validate_candidate(state)
        decision = interrupt({'plan_id': state['plan_id'], 'version': state['candidate_version'],
                              'generation_id': state['operation_id'], 'action_required': 'review_in_plan_center'})
        service.check_intent(state, decision['intent_id'])
        return {'approval_intent_id': decision['intent_id']}

    graph = StateGraph(PlanState)
    for name, fn in [('collect', service.collect), ('research', service.research_node), ('draft', service.draft_node),
                     ('validate', service.validate_node), ('approval', approval), ('publish', service.publish_node)]:
        graph.add_node(name, service.planning.node(name, fn))
    graph.add_edge(START, 'collect')
    graph.add_edge('collect', 'research')
    graph.add_edge('research', 'draft')
    graph.add_edge('draft', 'validate')
    graph.add_conditional_edges('validate', lambda s: 'approval' if s['gate'] == 'awaiting_approval' else END,
                                {'approval': 'approval', END: END})
    graph.add_edge('approval', 'publish')
    graph.add_edge('publish', END)
    return graph.compile(checkpointer=saver)
