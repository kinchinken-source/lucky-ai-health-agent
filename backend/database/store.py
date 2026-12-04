import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from backend.errors import AppError

class Store:
    def __init__(self, path: Path, timezone: str, *, timed=False,lock_timeout=2,wal=False,batch_reads=False,connection_cache=False,write_fairness=False):
        self.path, self.timezone = path, timezone
        self.timed,self.lock_timeout,self.wal=timed,lock_timeout,wal
        self.batch_reads=batch_reads
        self.anchor=None
        self.connection_cache=self.read_cache=None
        if connection_cache:
            from backend.database.connections import ConnectionCache
            self.connection_cache=ConnectionCache(path,lock_timeout,fair_writes=write_fairness)
            self.read_cache=ConnectionCache(path,min(1,lock_timeout),readonly=True)

    @contextmanager
    def connect(self):
        if self.connection_cache is not None and self.connection_cache.path==self.path.resolve():
            with self.connection_cache.connect() as conn:
                try:
                    yield conn
                    if conn.in_transaction:conn.commit()
                except BaseException:conn.rollback();raise
            return
        from backend.database.timing import TimedConnection
        conn = sqlite3.connect(self.path, timeout=self.lock_timeout,factory=TimedConnection if self.timed else sqlite3.Connection)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        try:
            yield conn
            if conn.in_transaction:conn.commit()
        except BaseException:
            conn.rollback();raise
        finally:
            conn.close()

    def initialize(self):
        if self.connection_cache:self.connection_cache.reopen();self.read_cache.reopen()
        from backend.services.game_config import game_config
        from backend.services.shop_config import catalog
        from backend.services.travel_config import travel_config
        game_config(); catalog(); travel_config()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.wal:
            with self.connect() as db:
                db.execute('PRAGMA journal_mode=WAL')
                db.execute('PRAGMA synchronous=FULL')
            # Keep WAL open without holding a read transaction. Opening/closing
            # the last connection per request forces repeated cleanup/checkpoints.
            if self.anchor is None:self.anchor=sqlite3.connect(self.path,check_same_thread=False)
        with self.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY CHECK(id=1));
            INSERT OR IGNORE INTO users VALUES(1);
            CREATE TABLE IF NOT EXISTS pets(
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
                name TEXT NOT NULL, species TEXT NOT NULL CHECK(species IN ('cat','dog')),
                level INTEGER NOT NULL DEFAULT 1, total_xp REAL NOT NULL DEFAULT 0,
                stage TEXT NOT NULL DEFAULT 'baby', appearance_stage TEXT NOT NULL DEFAULT 'baby',
                mood TEXT NOT NULL DEFAULT '期待陪伴');
            CREATE TABLE IF NOT EXISTS daily_health(
                user_id INTEGER NOT NULL REFERENCES users(id), date TEXT NOT NULL,
                steps INTEGER CHECK(steps>=0), active_kcal REAL CHECK(active_kcal>=0),
                sleep_hours REAL CHECK(sleep_hours>=0 AND sleep_hours<=24),
                source TEXT NOT NULL CHECK(source IN ('manual','demo')),
                is_demo INTEGER NOT NULL CHECK(is_demo IN (0,1)),
                PRIMARY KEY(user_id,date));
            CREATE TABLE IF NOT EXISTS conversations(
                id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
            CREATE TABLE IF NOT EXISTS messages(
                id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id),
                role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id,id);
            ''')
        from backend.database.migrations import migrate
        from backend.services.game import GameService
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, self.now().isoformat())
            from backend.database.expansion import migrate_expansion
            migrate_expansion(db, self.now().isoformat())
            from backend.database.chat_metadata import migrate_chat_metadata
            migrate_chat_metadata(db,self.now().isoformat())
            from backend.database.memory import migrate_memory
            migrate_memory(db,self.now().isoformat())
            GameService(self).reconcile(db, 'real', 'startup_migration')
        self.path.chmod(0o600)

    def now(self):
        return datetime.now(timezone.utc)

    def close(self):
        if self.connection_cache:self.connection_cache.close();self.read_cache.close()
        if self.anchor is not None:self.anchor.close();self.anchor=None

    def today(self):
        return self.now().astimezone(ZoneInfo(self.timezone)).date()

    def pet(self):
        with self.connect() as db:
            row = db.execute('SELECT id,name,species,level,total_xp,stage,appearance_stage,mood FROM pets WHERE user_id=1').fetchone()
            return dict(row) if row else None

    def create_pet(self, pet):
        try:
            with self.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('INSERT INTO pets(user_id,name,species) VALUES(1,?,?)', (pet.name, pet.species))
                from backend.services.game import GameService
                GameService(self).reconcile(db, 'real', 'pet_created')
        except sqlite3.IntegrityError:
            raise AppError(409, 'PET_EXISTS', '你已经有一位伙伴了，请刷新页面。') from None
        return self.pet()

    @staticmethod
    def empty(day):
        return dict(date=str(day), steps=None, active_kcal=None, sleep_hours=None,
                    source=None, is_demo=False, recorded=False)

    def day(self, day):
        with self.connect() as db:
            row = db.execute('SELECT date,steps,active_kcal,sleep_hours,source,is_demo FROM daily_health WHERE user_id=1 AND date=?', (str(day),)).fetchone()
        if not row:
            return self.empty(day)
        return {**dict(row), 'is_demo': bool(row['is_demo']), 'recorded': True}

    def save_health(self, data):
        if data.date > self.today():
            raise AppError(422, 'FUTURE_DATE', '不能录入未来日期的健康数据。')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM daily_health WHERE user_id=1 AND date=?', (str(data.date),)).fetchone()
            if row and row['source'] != data.source and not data.confirm_replace:
                raise AppError(409, 'SOURCE_CONFLICT', '当天已有不同来源的记录，请确认覆盖或保留原记录。')
            db.execute('''INSERT INTO daily_health VALUES(1,?,?,?,?,?,?)
                ON CONFLICT(user_id,date) DO UPDATE SET steps=excluded.steps,
                active_kcal=excluded.active_kcal,sleep_hours=excluded.sleep_hours,
                source=excluded.source,is_demo=excluded.is_demo''',
                (str(data.date), data.steps, data.active_kcal, data.sleep_hours, data.source, int(data.source=='demo')))
            from backend.services.game import GameService
            game = GameService(self)
            before = dict(row) if row else None
            after = dict(db.execute('SELECT * FROM daily_health WHERE user_id=1 AND date=?', (str(data.date),)).fetchone())
            if before != after:
                game.event(db, 'real', 'health_revision', dict(before=before, after=after))
            game.reconcile(db, 'real', 'health_revision')
        return self.day(data.date)

    def summary(self):
        today = self.today()
        if self.batch_reads:
            start=today-timedelta(days=6)
            with self.connect() as db:
                rows={r['date']:dict(r) for r in db.execute('SELECT date,steps,active_kcal,sleep_hours,source,is_demo FROM daily_health WHERE user_id=1 AND date>=? AND date<=?',(str(start),str(today)))}
            days=[]
            for i in range(7):
                day=start+timedelta(days=i);row=rows.get(str(day))
                days.append(row|{'is_demo':bool(row['is_demo']),'recorded':True} if row else self.empty(day))
            return dict(timezone=self.timezone,today=str(today),days=days)
        return dict(timezone=self.timezone, today=str(today),
                    days=[self.day(today-timedelta(days=i)) for i in reversed(range(7))])

    def has_conversation(self, cid):
        with self.connect() as db:
            return db.execute('SELECT 1 FROM conversations WHERE id=? AND user_id=1', (cid,)).fetchone() is not None

    def history(self, cid, limit=20):
        with self.connect() as db:
            rows = db.execute('''SELECT role,content,created_at,metadata_json FROM
                (SELECT id,role,content,created_at,metadata_json FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?)
                ORDER BY id''', (cid, limit)).fetchall()
        result=[]
        for row in rows:
            item=dict(row);meta=json.loads(item.pop('metadata_json'))
            item.update({k:meta[k] for k in ('sources','tools_used','evidence_status','actions') if k in meta})
            result.append(item)
        return result

    def save_turn(self, cid, question, reply, metadata=None, expected_epoch=None, synthetic=False,request_key=None,result=None):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            from backend.tasks.context import guard
            guard(db)
            if request_key and db.execute('SELECT 1 FROM task_chat_receipts WHERE task_id=?',(request_key,)).fetchone():return
            from backend.memory.service import MemoryService
            memory=MemoryService(self,synthetic)
            if expected_epoch is not None and memory.control(db)['epoch']!=expected_epoch:
                raise AppError(409,'CONTEXT_CHANGED','记忆已更新，旧回复已丢弃，请重新发送。')
            db.execute('INSERT OR IGNORE INTO conversations VALUES(?,1)', (cid,))
            db.executemany('INSERT INTO messages(conversation_id,role,content,metadata_json) VALUES(?,?,?,?)',
                           [(cid,'user',question,'{}'),(cid,'assistant',reply,json.dumps(metadata or {},ensure_ascii=False))])

            message_id=db.execute('SELECT MAX(id)-1 FROM messages WHERE conversation_id=?',(cid,)).fetchone()[0]
            memory.propose(db,question,message_id,cid)
            if request_key:db.execute('INSERT INTO task_chat_receipts VALUES(?,?)',(request_key,json.dumps(result,ensure_ascii=False)))
