"""Offline LangChain harness comparison. No real model or business writes."""
import json
from typing import Any
from langchain.agents import create_agent
from langchain.agents.middleware import AgentMiddleware
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage,ToolMessage
from langchain_core.outputs import ChatGeneration,ChatResult
from langchain_core.tools import tool
from backend.agent.tools import BusinessTools


class ScriptedChat(BaseChatModel):
    calls: int = 0

    @property
    def _llm_type(self):return 'synthetic-contract-model'

    def bind_tools(self,tools,**kwargs):return self

    def _generate(self,messages,stop=None,run_manager=None,**kwargs):
        self.calls+=1
        if isinstance(messages[-1],ToolMessage):
            message=AIMessage(content='Synthetic observation: '+messages[-1].content)
        else:
            message=AIMessage(content='',tool_calls=[{'name':'get_today_health','args':{},'id':'synthetic-call','type':'tool_call'}])
        return ChatResult(generations=[ChatGeneration(message=message)])


class BudgetMiddleware(AgentMiddleware):
    def before_model(self,state,runtime):
        if sum(isinstance(m,AIMessage) for m in state['messages'])>=2:
            raise ValueError('Model request budget exceeded')


def langchain_agent(store):
    @tool
    def get_today_health() -> dict:
        """Read actual synthetic SQLite day; no write operations."""
        return BusinessTools(store).execute('get_today_health')
    model=ScriptedChat()
    return create_agent(model,tools=[get_today_health],middleware=[BudgetMiddleware()]),model
