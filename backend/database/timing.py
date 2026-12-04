"""Metadata-only SQLite timing. Never record SQL text or bound health values."""
import sqlite3,time
from backend.observability.performance import observe

class TimedConnection(sqlite3.Connection):
    def execute(self,sql,parameters=()):
        operation=(sql.lstrip().split(None,1) or [''])[0].upper()
        immediate=operation=='BEGIN' and 'IMMEDIATE' in sql.upper()
        write=operation in ('INSERT','UPDATE','DELETE','REPLACE')
        kind='sqlite.lock_acquire' if immediate else 'sqlite.write' if write else 'sqlite.query'
        started=time.perf_counter();status='ok';was_in_transaction=self.in_transaction
        try:
            gate=getattr(self,'_writer_gate',None)
            if immediate and not was_in_transaction and gate is not None:
                gate.acquire(self._busy_ms/1000);self._writer_admitted=True
                # Local wait and SQLite BEGIN wait share the original deadline.
                remaining=max(1,int(self._busy_ms-(time.perf_counter()-started)*1000))
                super().execute(f'PRAGMA busy_timeout={remaining}')
                try:result=super().execute(sql,parameters)
                finally:super().execute(f'PRAGMA busy_timeout={self._busy_ms}')
            else:result=super().execute(sql,parameters)
            if immediate or write and not was_in_transaction:
                # Acquisition is complete: include work/logging while the lock
                # is held, but not the wait to acquire BEGIN IMMEDIATE.
                self._write_started=time.perf_counter()
            if not self.in_transaction:self._release_writer()
            return result
        except sqlite3.Error:
            status='error'
            if not self.in_transaction:self._release_writer()
            raise
        finally:observe(kind,time.perf_counter()-started,status=status,detail='begin' if immediate else 'write' if write else 'read')
    def _end_transaction(self,method):
        started=time.perf_counter();status='ok';held=getattr(self,'_write_started',None)
        try:return method()
        except sqlite3.Error:status='error';raise
        finally:
            ended=time.perf_counter();self._write_started=None
            if not self.in_transaction:self._release_writer()
            observe('sqlite.commit' if method.__name__=='commit' else 'sqlite.rollback',ended-started,status=status)
            if held is not None:observe('sqlite.transaction',ended-held,status=status,detail='write')
    def commit(self):return self._end_transaction(super().commit)
    def rollback(self):return self._end_transaction(super().rollback)
    def _release_writer(self):
        if getattr(self,'_writer_admitted',False):
            self._writer_admitted=False;self._writer_gate.release()
    def close(self):
        try:return super().close()
        finally:self._release_writer()
