"""Reuse idle SQLite handles, with exclusive, thread-bound context leases.

This is not a writer queue: overflow opens a normal independent connection,
so a nested read cannot deadlock behind writers waiting on SQLite itself.
Only idle handles are bounded/cached. Transaction, busy timeout and FULL
synchronization policies are unchanged. No rows or query results are cached.
"""
import re,sqlite3,threading,time,weakref
from contextlib import contextmanager
from pathlib import Path
from backend.database.timing import TimedConnection
from backend.observability.performance import observe

class CursorLease:
    def __init__(self,lease,cursor):self._lease,self._cursor=lease,cursor
    def __getattr__(self,name):
        self._lease.check()
        if name=='connection':return self._lease
        value=getattr(self._cursor,name)
        if not callable(value) or name=='row_factory':return value
        def call(*args,**kw):
            self._lease.check()
            if name in ('execute','executemany','executescript'):
                self._lease.inspect_sql(args[0]);value(*args,**kw);return self
            return value(*args,**kw)
        return call
    def __setattr__(self,name,value):
        if name.startswith('_'):object.__setattr__(self,name,value)
        else:self._lease.check();self._lease._dirty=True;setattr(self._cursor,name,value)
    def __iter__(self):
        self._lease.check();return self
    def __next__(self):
        self._lease.check();return next(self._cursor)

class ConnectionLease:
    def __init__(self,raw):
        object.__setattr__(self,'_raw',raw);object.__setattr__(self,'_owner',threading.get_ident())
        object.__setattr__(self,'_active',True);object.__setattr__(self,'_dirty',False);object.__setattr__(self,'_cursors',weakref.WeakSet())
    def check(self):
        if not self._active or self._owner!=threading.get_ident():raise sqlite3.ProgrammingError('SQLite lease is closed or belongs to another thread')
    def inspect_sql(self,sql):
        # Connection-local state must not survive into another request. Schema
        # migrations/scripts and unusual PRAGMAs simply retire their handle.
        text=re.sub(r'/\*.*?\*/|--[^\n]*',' ',sql,flags=re.S).lstrip().upper()
        if text.startswith(('PRAGMA','ATTACH','DETACH')) or re.search(r'\b(?:TEMP|TEMPORARY)\b',text):self._dirty=True
    def __setattr__(self,name,value):
        if name.startswith('_'):object.__setattr__(self,name,value)
        else:self.check();self._dirty=True;setattr(self._raw,name,value)
    def __getattr__(self,name):
        self.check();value=getattr(self._raw,name)
        if not callable(value) or name in ('row_factory','text_factory'):return value
        def call(*args,**kw):
            self.check()
            if name in ('execute','executemany'):self.inspect_sql(args[0])
            if name not in ('execute','executemany','cursor','commit','rollback','backup','serialize'):self._dirty=True
            result=value(*args,**kw)
            if isinstance(result,sqlite3.Cursor):self._cursors.add(result);return CursorLease(self,result)
            return result
        return call
    def retire(self):
        self._active=False
        for cursor in list(self._cursors):cursor.close()
        self._cursors.clear()

class ConnectionCache:
    def __init__(self,path,timeout=2,max_idle=16,readonly=False,fair_writes=False):
        self.path=Path(path).resolve();self.timeout,self.max_idle,self.readonly=timeout,max_idle,readonly
        self._lock=threading.Lock();self._idle=[];self._generation=0;self._identity=None;self._closed=False
        self.created,self.reused,self.discarded=0,0,0
        from backend.database.writers import WriterAdmission
        self.writer_admission=WriterAdmission() if fair_writes and not readonly else None
    def identity(self):
        try:r=self.path.stat();return (r.st_dev,r.st_ino)
        except FileNotFoundError:return None
    def reopen(self):
        with self._lock:self._closed=False
    @contextmanager
    def connect(self):
        started=time.perf_counter();old=[];identity=self.identity()
        with self._lock:
            if self._identity is not None and identity!=self._identity:
                old,self._idle=self._idle,[];self._generation+=1;self._identity=identity
            generation=self._generation
            raw=self._idle.pop() if self._idle and not self._closed else None
            if raw:self.reused+=1
        for conn in old:conn.close()
        hit=raw is not None
        if raw is None:
            target=self.path.as_uri()+'?mode=ro' if self.readonly else str(self.path)
            raw=sqlite3.connect(target,uri=self.readonly,timeout=self.timeout,check_same_thread=False,factory=TimedConnection)
            raw.row_factory=sqlite3.Row;raw.execute('PRAGMA foreign_keys=ON')
            raw._writer_gate=self.writer_admission;raw._busy_ms=int(self.timeout*1000)
            if self.readonly:raw.execute('PRAGMA query_only=ON')
            with self._lock:self.created+=1;self._identity=self.identity()
        observe('sqlite.connection',time.perf_counter()-started,detail='hit' if hit else 'miss')
        lease=ConnectionLease(raw)
        try:yield lease
        finally:
            reusable=not lease._dirty
            try:
                lease.retire()
                if raw.in_transaction:raw.rollback()
                else:raw._release_writer()
            except sqlite3.Error:reusable=False
            with self._lock:
                if reusable and not self._closed and generation==self._generation and self.identity()==self._identity and len(self._idle)<self.max_idle:
                    self._idle.append(raw);raw=None
                else:self.discarded+=1
            if raw is not None:raw.close()
    def close(self):
        with self._lock:self._closed=True;self._generation+=1;idle,self._idle=self._idle,[]
        for conn in idle:conn.close()
