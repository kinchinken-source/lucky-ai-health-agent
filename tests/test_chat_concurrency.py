"""Deterministic in-process chat concurrency; only tmp_path SQLite and fake LLMs."""
import asyncio
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from backend.api.app import create_app
from backend.config import Settings


class ControlledProvider:
    """Each synthetic question has an explicit entry/release barrier, no network."""

    def __init__(self):
        self.gates = {}
        self.seen = []

    def hold(self, question):
        entered, release = threading.Event(), threading.Event()
        self.gates[question] = (entered, release)
        return entered, release

    async def complete(self, messages, allow_tools):
        question = messages[-1]['content']
        self.seen.append(json.loads(json.dumps(messages)))
        if question in self.gates:
            entered, release = self.gates[question]
            entered.set()
            if not await asyncio.to_thread(release.wait, 10):
                raise AssertionError('Test did not release the fake provider')
        return {'role': 'assistant', 'content': 'synthetic reply: ' + question}, {
            'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}

    async def close(self):
        pass


@pytest.fixture
def isolated(tmp_path):
    provider = ControlledProvider()
    app = create_app(Settings(db_path=tmp_path / 'chat.db', synthetic=True), provider)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client, app.state.store, provider


def seed(store, marker):
    cid = str(uuid4())
    store.save_turn(cid, marker, 'synthetic seed reply', synthetic=True)
    return cid


def post(client, cid, question):
    return client.post('/api/chat', json={'conversation_id': cid, 'message': question})


def contents(store, cid):
    with store.connect() as db:
        return [tuple(row) for row in db.execute(
            'SELECT role,content FROM messages WHERE conversation_id=? ORDER BY id', (cid,))]


def trace(client, response):
    rid = response.headers['x-lucky-run-id']
    events = [json.loads(line) for line in client.app.state.trace_sink.path.read_text().splitlines()]
    events = [event for event in events if event['run_id'] == rid]
    assert len([event for event in events if event['event'] == 'terminal']) == 1
    return events


@pytest.mark.parametrize('blocked_phase', ['provider', 'save'])
def test_same_cid_rejected_until_generation_and_save_finish(isolated, monkeypatch, blocked_phase):
    client, store, provider = isolated
    cid = seed(store, 'synthetic seed same')
    before = contents(store, cid)
    if blocked_phase == 'provider':
        entered, release = provider.hold('synthetic first')
    else:
        entered, release = threading.Event(), threading.Event()
        original = store.save_turn

        def gated_save(cid, question, *args, **kwargs):
            if question == 'synthetic first':
                entered.set()
                assert release.wait(10), 'Test did not release save'
            return original(cid, question, *args, **kwargs)

        monkeypatch.setattr(store, 'save_turn', gated_save)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(post, client, cid, 'synthetic first')
        try:
            assert entered.wait(5), 'First request never reached the barrier'
            assert not first.done()
            rejected = post(client, cid, 'synthetic rejected')
            assert rejected.status_code == 409
            assert rejected.json()['error']['code'] == 'CONVERSATION_BUSY'
            assert len(provider.seen) == 1
            assert contents(store, cid) == before
            rejected_trace = trace(client, rejected)
            assert rejected_trace[-1]['persisted'] is False
            assert not any(event['stage'] == 'llm' for event in rejected_trace)
        finally:
            release.set()
        first_response = first.result(timeout=10)
    assert first_response.status_code == 200, first_response.text
    retry = post(client, cid, 'synthetic retry')
    assert retry.status_code == 200, retry.text
    assert len(provider.seen) == 2
    assert contents(store, cid) == before + [
        ('user', 'synthetic first'), ('assistant', 'synthetic reply: synthetic first'),
        ('user', 'synthetic retry'), ('assistant', 'synthetic reply: synthetic retry')]
    assert all('synthetic rejected' not in json.dumps(messages) for messages in provider.seen)
    assert len({response.headers['x-lucky-run-id'] for response in (rejected, first_response, retry)}) == 3
    assert trace(client, first_response)[-1]['persisted'] is True
    assert trace(client, retry)[-1]['persisted'] is True


def test_different_cids_overlap_without_history_or_persistence_mix(isolated):
    client, store, provider = isolated
    a, b = seed(store, 'synthetic seed A'), seed(store, 'synthetic seed B')
    before_a, before_b = contents(store, a), contents(store, b)
    entered_a, release_a = provider.hold('synthetic question A')
    entered_b, release_b = provider.hold('synthetic question B')
    with ThreadPoolExecutor(max_workers=2) as pool:
        future_a = pool.submit(post, client, a, 'synthetic question A')
        future_b = pool.submit(post, client, b, 'synthetic question B')
        try:
            assert entered_a.wait(5) and entered_b.wait(5)
            assert not future_a.done() and not future_b.done()
            assert len(provider.seen) == 2
            for messages in provider.seen:
                own = messages[-1]['content'][-1]
                other = 'B' if own == 'A' else 'A'
                text = json.dumps(messages)
                assert 'synthetic seed ' + own in text
                assert 'synthetic seed ' + other not in text
            # B must finish and commit while A is still held in generation.
            release_b.set()
            response_b = future_b.result(timeout=5)
            assert response_b.status_code == 200, response_b.text
            assert not future_a.done()
            assert contents(store, a) == before_a
            assert contents(store, b) == before_b + [
                ('user', 'synthetic question B'), ('assistant', 'synthetic reply: synthetic question B')]
        finally:
            release_a.set()
            release_b.set()
        response_a = future_a.result(timeout=10)
    assert response_a.status_code == 200, response_a.text
    assert contents(store, a) == before_a + [
        ('user', 'synthetic question A'), ('assistant', 'synthetic reply: synthetic question A')]
    assert response_a.json()['conversation_id'] == a
    assert response_b.json()['conversation_id'] == b
    assert response_a.json()['run_id'] != response_b.json()['run_id']
    for response in (response_a, response_b):
        end = trace(client, response)[-1]
        assert end['outcome'] == 'succeeded' and end['persisted'] is True


def test_real_sqlite_write_lock_times_out_then_same_cid_recovers(isolated, monkeypatch):
    client, store, provider = isolated
    cid = seed(store, 'synthetic lock seed')
    before = contents(store, cid)
    entered, release = provider.hold('synthetic lock question')
    original = store.save_turn
    observed = {}

    def measured_save(*args, **kwargs):
        started = time.perf_counter()
        try:
            return original(*args, **kwargs)
        except sqlite3.OperationalError as exc:
            observed['error'] = str(exc)
            raise
        finally:
            observed['seconds'] = time.perf_counter() - started

    monkeypatch.setattr(store, 'save_turn', measured_save)
    with store.connect() as db:
        assert db.execute('PRAGMA busy_timeout').fetchone()[0] == 2000
    # A separate real connection holds the lock AFTER context construction.
    locker = sqlite3.connect(store.path, timeout=2)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(post, client, cid, 'synthetic lock question')
            try:
                assert entered.wait(5)
                locker.execute('BEGIN IMMEDIATE')
                release.set()
                response = future.result(timeout=10)
                assert response.status_code == 503, response.text
                assert response.json()['error']['code'] == 'DATABASE_UNAVAILABLE'
                assert 'database is locked' not in response.text
                assert observed['error'] == 'database is locked'
                assert 1.8 <= observed['seconds'] < 10
                print(f"SQLite write-lock wait: {observed['seconds']:.3f}s")
                assert contents(store, cid) == before
                events = trace(client, response)
                assert any(event['stage'] == 'persistence' and
                           event.get('error_code') == 'DATABASE_UNAVAILABLE' for event in events)
                assert events[-1]['outcome'] == 'failed'
                assert events[-1]['persisted'] is False
                assert len(provider.seen) == 1
            finally:
                release.set()
                locker.rollback()
    finally:
        locker.close()
    retry = post(client, cid, 'synthetic recovered')
    assert retry.status_code == 200, retry.text
    assert len(provider.seen) == 2
    assert contents(store, cid) == before + [
        ('user', 'synthetic recovered'), ('assistant', 'synthetic reply: synthetic recovered')]
    assert trace(client, retry)[-1]['persisted'] is True
