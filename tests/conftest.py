"""Regression tests cannot accidentally reach a paid DeepSeek endpoint."""
import httpx
import pytest


@pytest.fixture(autouse=True)
def no_paid_deepseek(monkeypatch):
    sync=httpx.Client.send;asynchronous=httpx.AsyncClient.send
    def blocked(client,request):
        return (request.url.host or '').endswith('deepseek.com') and not isinstance(client._transport,httpx.MockTransport)
    def send(client,request,*args,**kwargs):
        if blocked(client,request):raise AssertionError('Paid DeepSeek network prohibited in pytest')
        return sync(client,request,*args,**kwargs)
    async def async_send(client,request,*args,**kwargs):
        if blocked(client,request):raise AssertionError('Paid DeepSeek network prohibited in pytest')
        return await asynchronous(client,request,*args,**kwargs)
    monkeypatch.setattr(httpx.Client,'send',send)
    monkeypatch.setattr(httpx.AsyncClient,'send',async_send)
