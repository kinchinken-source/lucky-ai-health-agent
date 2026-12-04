import asyncio
from types import SimpleNamespace
import httpx
import pytest
from openai import APIConnectionError, APITimeoutError, BadRequestError, RateLimitError
from backend.agent.runtime import DeepSeekProvider
from backend.config import Settings
from backend.errors import AppError

@pytest.mark.parametrize('exception,code,status',[
    (APITimeoutError(request=httpx.Request('POST','https://api.deepseek.com')), 'MODEL_TIMEOUT',504),
    (APIConnectionError(request=httpx.Request('POST','https://api.deepseek.com')), 'MODEL_CONNECTION',502),
    (BadRequestError('unavailable model',response=httpx.Response(400,request=httpx.Request('POST','https://api.deepseek.com')),body={}), 'MODEL_UNAVAILABLE',502),
    (RateLimitError('rate limit',response=httpx.Response(429,request=httpx.Request('POST','https://api.deepseek.com')),body={}), 'MODEL_UNAVAILABLE',503),
])
def test_sdk_failure_mapping_no_retry(exception,code,status):
    class Completions:
        count=0
        async def create(self,**kwargs):
            self.count+=1
            assert kwargs['model']=='explicit-unavailable-model'
            raise exception
    completion=Completions()
    provider=DeepSeekProvider(Settings(api_key='placeholder',model='explicit-unavailable-model'))
    provider.client=SimpleNamespace(chat=SimpleNamespace(completions=completion))
    with pytest.raises(AppError) as error:asyncio.run(provider.complete([{'role':'user','content':'test'}],True))
    assert error.value.code==code and error.value.status==status and completion.count==1


def test_missing_sdk_usage_remains_unknown():
    class Completions:
        async def create(self,**kwargs):
            return SimpleNamespace(usage=None,choices=[SimpleNamespace(message=SimpleNamespace(model_dump=lambda **k:{'role':'assistant','content':'fake'}))])
    provider=DeepSeekProvider(Settings(api_key='placeholder'))
    provider.client=SimpleNamespace(chat=SimpleNamespace(completions=Completions()))
    message,usage=asyncio.run(provider.complete([],False))
    assert usage=={} and message['content']=='fake'
