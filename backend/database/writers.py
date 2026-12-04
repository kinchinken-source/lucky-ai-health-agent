"""Bounded FIFO admission for one process's explicit SQLite write transactions.

SQLite still arbitrates ALL processes and owns the transaction. This prevents
its busy-handler backoff from starving one of this process's waiting writers.
No side effects, database permits, middleware request locks or background tasks.
"""
from collections import deque
import sqlite3,threading,time
from backend.observability.performance import observe

class WriterAdmission:
    def __init__(self,capacity=64):
        self.capacity=capacity;self.condition=threading.Condition();self.waiters=deque();self.active=False
    def acquire(self,timeout):
        started=time.perf_counter();ticket=object();admitted=False;status='error'
        try:
            with self.condition:
                if len(self.waiters)>=self.capacity:raise sqlite3.OperationalError('database is locked: local writer queue full')
                self.waiters.append(ticket)
                try:
                    while self.active or self.waiters[0] is not ticket:
                        left=timeout-(time.perf_counter()-started)
                        if left<=0:raise sqlite3.OperationalError('database is locked: local writer queue timeout')
                        self.condition.wait(left)
                    if time.perf_counter()-started>=timeout:raise sqlite3.OperationalError('database is locked: local writer queue timeout')
                    self.waiters.popleft();self.active=True;admitted=True;status='ok'
                finally:
                    if not admitted:
                        self.waiters.remove(ticket);self.condition.notify_all()
        finally:observe('sqlite.writer_queue',time.perf_counter()-started,status=status)
    def release(self):
        with self.condition:self.active=False;self.condition.notify_all()
