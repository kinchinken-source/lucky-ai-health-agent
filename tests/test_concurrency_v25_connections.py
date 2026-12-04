import sqlite3,threading
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import pytest
from backend.database.store import Store
from backend.database.connections import ConnectionCache


def test_cached_connection_commits_rolls_back_and_old_handles_expire(tmp_path):
 store=Store(tmp_path/'pool.sqlite','Asia/Shanghai',connection_cache=True);store.initialize()
 with store.connect() as db:
  db.execute('CREATE TABLE lease_test(n)');db.execute('INSERT INTO lease_test VALUES(1)');cursor=db.execute('SELECT * FROM lease_test')
 with pytest.raises(sqlite3.ProgrammingError):cursor.fetchone()
 with pytest.raises(sqlite3.ProgrammingError):db.execute('SELECT 1')
 with pytest.raises(ValueError):
  with store.connect() as c:c.execute('INSERT INTO lease_test VALUES(2)');raise ValueError('synthetic rollback')
 with store.connect() as c:
  assert c.execute('SELECT n FROM lease_test').fetchall()[0][0]==1
  assert c.execute('PRAGMA synchronous').fetchone()[0]==2
  assert c.execute('PRAGMA foreign_keys').fetchone()[0]==1
 assert store.connection_cache.reused>0;store.close()


def test_nested_connections_do_not_wait_for_an_idle_pool_slot(tmp_path):
 cache=ConnectionCache(tmp_path/'nested.sqlite',max_idle=1)
 with cache.connect() as a:
  a.execute('CREATE TABLE data(n)');a.commit()
  a.execute('BEGIN IMMEDIATE');a.execute('INSERT INTO data VALUES(1)')
  with cache.connect() as b:assert b.execute('SELECT COUNT(*) FROM data').fetchone()[0]==0
  a.commit()
 cache.close()


def test_temp_state_callbacks_and_readonly_permissions_do_not_leak(tmp_path):
 cache=ConnectionCache(tmp_path/'state.sqlite')
 with cache.connect() as a:a.execute('CREATE TABLE main_data(n)');a.commit()
 with cache.connect() as a:a.execute('CREATE TEMPORARY TABLE private_temp(n)');a.commit()
 with cache.connect() as b:
  with pytest.raises(sqlite3.OperationalError):b.execute('SELECT * FROM private_temp')
 ro=ConnectionCache(cache.path,readonly=True)
 with ro.connect() as b:
  with pytest.raises(sqlite3.OperationalError):b.execute('INSERT INTO main_data VALUES(2)')
 cache.close();ro.close()


def test_exclusive_thread_leases_and_database_isolation(tmp_path):
 cache=ConnectionCache(tmp_path/'concurrent.sqlite',max_idle=2);active=set();lock=threading.Lock()
 with cache.connect() as c:c.execute('CREATE TABLE counter(n)');c.execute('INSERT INTO counter VALUES(0)');c.commit()
 def work(_):
  for _ in range(20):
   with cache.connect() as c:
    with lock:assert id(c._raw) not in active;active.add(id(c._raw))
    c.execute('BEGIN IMMEDIATE');c.execute('UPDATE counter SET n=n+1');c.commit()
    with lock:active.remove(id(c._raw))
 with ThreadPoolExecutor(5) as pool:list(pool.map(work,range(5)))
 with cache.connect() as c:assert c.execute('SELECT n FROM counter').fetchone()[0]==100
 other=ConnectionCache(tmp_path/'other.sqlite')
 with other.connect() as c:
  with pytest.raises(sqlite3.OperationalError):c.execute('SELECT n FROM counter')
 cache.close();other.close()


def test_cross_thread_use_and_replaced_database_invalidate_handles(tmp_path):
 cache=ConnectionCache(tmp_path/'replace.sqlite')
 with cache.connect() as c:
  c.execute('CREATE TABLE original(n)');c.commit()
  def illegal():
   with pytest.raises(sqlite3.ProgrammingError):c.execute('SELECT 1')
  with ThreadPoolExecutor(1) as pool:pool.submit(illegal).result()
 replacement=tmp_path/'new.sqlite'
 with sqlite3.connect(replacement) as c:c.execute('CREATE TABLE replacement(n)')
 replacement.replace(cache.path)
 with cache.connect() as c:
  assert c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchone()[0]=='replacement'
 cache.close();cache.reopen()
 with cache.connect() as c:assert c.execute('SELECT COUNT(*) FROM replacement').fetchone()[0]==0
 cache.close()


def test_task_cache_duplicate_submission_claim_and_fencing(tmp_path):
 from backend.tasks.repository import TaskRepository
 from backend.tasks.context import JOB,guard
 from backend.errors import AppError
 cache=ConnectionCache(tmp_path/'tasks.sqlite');repo=TaskRepository(cache.path,connection_cache=cache);repo.initialize()
 with ThreadPoolExecutor(10) as pool:
  tasks=list(pool.map(lambda _:repo.submit('chat',{'message':'synthetic'},'same-key'),range(20)))
 assert len({t['id'] for t in tasks})==1
 with ThreadPoolExecutor(10) as pool:claims=list(pool.map(lambda n:repo.claim(str(n)),range(10)))
 old=next(t for t in claims if t);assert sum(t is not None for t in claims)==1
 with repo.connect() as db:db.execute('UPDATE durable_tasks SET lease_until=0')
 new=repo.claim('replacement');assert new['fence']==old['fence']+1
 token=JOB.set(old)
 try:
  with repo.connect() as db:
   with pytest.raises(AppError) as error:guard(db)
   assert error.value.code=='TASK_LEASE_LOST'
 finally:JOB.reset(token)
 assert not repo.finish(old,'succeeded',{})
 assert repo.finish(new,'succeeded',{'synthetic':True})
 cache.close()


def test_metric_append_handle_preserves_every_sample_across_threads_and_reopen(tmp_path):
 import json
 from backend.observability.performance import Metrics
 m=Metrics('v25','B',tmp_path/'metrics.jsonl',True)
 with ThreadPoolExecutor(10) as pool:list(pool.map(lambda _:m.observe('sqlite.write',1,'/api/health/daily'),range(500)))
 m.close();assert m._fd is None
 m.observe('api',2,'/api/health/daily');m.close()
 records=[json.loads(l) for l in m.path.read_text().splitlines()]
 assert len(records)==501 and m.sink_errors==0
 assert len([r for r in records if r['metric']=='sqlite.write'])==500
