import sqlite3
from uuid import uuid4

import pytest

from backend.database.store import Store
from backend.planning.database import migrate_rolling
from backend.planning.models import Goal
from backend.planning.repository import Repository


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / 'isolated.db', 'Asia/Shanghai')
    store.initialize()
    Repository(store).initialize()
    return store


def plan(db, gid, parent=None):
    pid = str(uuid4())
    db.execute("INSERT INTO plans VALUES(?,?,?,'awaiting_approval',1,'snapshot',0,NULL,?,'now',NULL)",
               (pid, gid, str(uuid4()), parent))
    for version in (1, 2):
        db.execute('INSERT INTO plan_versions VALUES(?,?,?,?,?)', (pid, version, '{}', '', 'now'))
    return pid


def cycle(db, pid, parent=None, start='2026-11-09', end='2026-11-15'):
    db.execute('''INSERT INTO rolling_cycles(plan_id,user_id,previous_plan_id,primary_domain,
        start_date,end_date,timezone,template_id,phase,created_at,updated_at)
        VALUES(?,1,?,'activity',?,?,'Asia/Shanghai','activity-basic-v1','planning','now','now')''',
               (pid, parent, start, end))


def test_retry_preserves_legacy_rows_and_publication_guards(store):
    gid = Repository(store).create_goal(Goal(title='旧目标', weeks=4, start_date='2026-11-09'))['id']
    with store.connect() as db:
        pid = plan(db, gid)
        db.execute('INSERT INTO plan_approvals VALUES(?,?,?,?,?)', ('old-key', pid, 1, 'approve', 'before'))
        bodies = [tuple(row) for row in db.execute('SELECT * FROM plan_versions')]
        migrate_rolling(db, 'first')
        migrate_rolling(db, 'second')
        assert db.execute('SELECT applied_at FROM schema_migrations WHERE version=10').fetchone()[0] == 'first'
        assert [tuple(row) for row in db.execute('SELECT * FROM plan_versions')] == bodies
        assert db.execute('SELECT contract_family FROM plan_approvals WHERE id=?', ('old-key',)).fetchone()[0] == 'legacy'
        with pytest.raises(sqlite3.IntegrityError):
            db.execute('INSERT INTO plan_approvals(id,plan_id,version,action,created_at) VALUES(?,?,?,?,?)',
                       ('second-old', pid, 2, 'approve', 'now'))
        new = plan(db, gid)
        cycle(db, new)
        for version in (1, 2):
            db.execute('''INSERT INTO plan_approvals(id,plan_id,version,action,created_at,contract_family)
                VALUES(?,?,?,'approve','now','rolling_v22')''', (str(uuid4()), new, version))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute('''INSERT INTO plan_approvals(id,plan_id,version,action,created_at,contract_family)
                VALUES('duplicate',?,2,'approve','now','rolling_v22')''', (new,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO plan_approvals(id,plan_id,version,action,created_at) VALUES('wrong-family',?,2,'reject','now')", (new,))


def test_partial_migration_rolls_back_and_can_retry(store):
    class Fault:
        def __init__(self, db):
            self.db = db

        def execute(self, sql, args=()):
            if sql.startswith('ALTER TABLE'):
                raise sqlite3.OperationalError('synthetic migration fault')
            return self.db.execute(sql, args)

    with store.connect() as db:
        with pytest.raises(sqlite3.OperationalError):
            migrate_rolling(Fault(db), 'fault')
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='rolling_cycles'").fetchone()
        assert len(db.execute('PRAGMA table_info(plan_approvals)').fetchall()) == 5
        migrate_rolling(db, 'retry')
        assert db.execute('SELECT 1 FROM schema_migrations WHERE version=10').fetchone()


def test_window_open_cycle_and_successor_constraints(store):
    gid = Repository(store).create_goal(Goal(title='目标', start_date='2026-11-09'))['id']
    with store.connect() as db:
        migrate_rolling(db, 'now')
        a = plan(db, gid)
        cycle(db, a)
        b = plan(db, gid, a)
        with pytest.raises(sqlite3.IntegrityError):
            cycle(db, b, a)
        db.execute("UPDATE rolling_cycles SET phase='closed' WHERE plan_id=?", (a,))
        with pytest.raises(sqlite3.IntegrityError):
            cycle(db, b, a, end='2026-11-16')
        with pytest.raises(sqlite3.IntegrityError):
            cycle(db, b, a, start='not-a-date', end='also-not-a-date')
        cycle(db, b, a, start='2026-11-16', end='2026-11-22')
        db.execute("UPDATE rolling_cycles SET phase='closed' WHERE plan_id=?", (b,))
        c = plan(db, gid, a)
        with pytest.raises(sqlite3.IntegrityError):
            cycle(db, c, a, start='2026-11-23', end='2026-11-29')
