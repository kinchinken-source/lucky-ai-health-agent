import threading,time,sqlite3
from concurrent.futures import ThreadPoolExecutor
import pytest
from backend.database.writers import WriterAdmission
from backend.database.connections import ConnectionCache

def test_fifo_capacity_and_timeout_remove_waiter():
 gate=WriterAdmission(capacity=2);gate.acquire(1);order=[]
 def enter(n):
  gate.acquire(1)
  try:order.append(n)
  finally:gate.release()
 with ThreadPoolExecutor(3) as pool:
  a=pool.submit(enter,1)
  end=time.monotonic()+1
  while len(gate.waiters)!=1 and time.monotonic()<end:time.sleep(.001)
  b=pool.submit(enter,2)
  while len(gate.waiters)!=2 and time.monotonic()<end:time.sleep(.001)
  with pytest.raises(sqlite3.OperationalError,match='queue full'):gate.acquire(.01)
  gate.release();a.result();b.result()
 assert order==[1,2]
 gate.acquire(1)
 try:
  with pytest.raises(sqlite3.OperationalError,match='timeout'):gate.acquire(.01)
  assert not gate.waiters
 finally:gate.release()
 gate.acquire(1);gate.release()

def test_begin_failure_rollback_sql_commit_and_close_release_admission(tmp_path):
 cache=ConnectionCache(tmp_path/'fair.sqlite',timeout=.05,fair_writes=True)
 with cache.connect() as c:c.execute('CREATE TABLE counts(n)');c.commit()
 with sqlite3.connect(cache.path) as external:
  external.execute('BEGIN IMMEDIATE')
  with cache.connect() as c:
   with pytest.raises(sqlite3.OperationalError):c.execute('BEGIN IMMEDIATE')
  assert not cache.writer_admission.active
  external.rollback()
 for end in ('commit','rollback','sql_commit','close'):
  with cache.connect() as c:
   c.execute('BEGIN IMMEDIATE');c.execute('INSERT INTO counts VALUES(1)')
   if end=='sql_commit':c.execute('COMMIT')
   else:getattr(c,end)()
  assert not cache.writer_admission.active
 cache.close()

def test_twenty_writers_commit_without_losing_idempotency_or_durability(tmp_path):
 cache=ConnectionCache(tmp_path/'twenty.sqlite',fair_writes=True)
 with cache.connect() as c:c.execute('CREATE TABLE receipts(key TEXT PRIMARY KEY)');c.commit()
 def work(i):
  for _ in range(10):
   with cache.connect() as c:
    c.execute('BEGIN IMMEDIATE');c.execute('INSERT OR IGNORE INTO receipts VALUES(?)',(str(i),));c.commit()
 with ThreadPoolExecutor(20) as pool:list(pool.map(work,range(20)))
 with cache.connect() as c:
  assert c.execute('SELECT COUNT(*) FROM receipts').fetchone()[0]==20
  assert c.execute('PRAGMA synchronous').fetchone()[0]==2
  assert c.execute('PRAGMA foreign_keys').fetchone()[0]==1
 assert not cache.writer_admission.active and not cache.writer_admission.waiters
 cache.close()
