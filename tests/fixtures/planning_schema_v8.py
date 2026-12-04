"""Additive opt-in v7; workflow checkpoints deliberately use a separate file."""


def migrate(db, now):
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=7').fetchone():
        migrate_runs(db, now)
        return
    statements = [
        '''CREATE TABLE health_profiles(user_id INTEGER PRIMARY KEY REFERENCES users(id),
           version INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL)''',
        '''CREATE TABLE goals(id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
           body TEXT NOT NULL, version INTEGER NOT NULL, created_at TEXT NOT NULL)''',
        '''CREATE TABLE habit_logs(id INTEGER PRIMARY KEY, date TEXT NOT NULL, kind TEXT NOT NULL,
           version INTEGER NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
           UNIQUE(date,kind,version))''',
        '''CREATE TABLE evidence_references(id TEXT PRIMARY KEY, version TEXT NOT NULL,
           body TEXT NOT NULL, retrieved_at TEXT NOT NULL)''',
        '''CREATE TABLE plans(id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES goals(id),
           request_key TEXT NOT NULL UNIQUE, status TEXT NOT NULL, version INTEGER NOT NULL,
           snapshot TEXT NOT NULL, epoch INTEGER NOT NULL, published_version INTEGER,
           parent_id TEXT REFERENCES plans(id), created_at TEXT NOT NULL, error_code TEXT)''',
        '''CREATE TABLE plan_versions(plan_id TEXT NOT NULL REFERENCES plans(id), version INTEGER NOT NULL,
           body TEXT NOT NULL, feedback TEXT NOT NULL, created_at TEXT NOT NULL,
           PRIMARY KEY(plan_id,version))''',
        '''CREATE TABLE plan_approvals(id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id),
           version INTEGER NOT NULL, action TEXT NOT NULL, created_at TEXT NOT NULL)''',
        '''CREATE UNIQUE INDEX one_publication ON plan_approvals(plan_id) WHERE action='approve' ''',
        '''CREATE TABLE execution_logs(id INTEGER PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id),
           day INTEGER NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
           UNIQUE(plan_id,day,version))''',
        '''CREATE TABLE weekly_reviews(id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id),
           request_key TEXT NOT NULL UNIQUE, body TEXT NOT NULL, next_plan_id TEXT,
           created_at TEXT NOT NULL)''',
        '''CREATE TABLE workflow_leases(plan_id TEXT PRIMARY KEY, owner TEXT NOT NULL, expires_at REAL NOT NULL)''',
    ]
    for sql in statements:
        db.execute(sql)
    db.execute('INSERT INTO schema_migrations VALUES(7,?)', (now,))
    migrate_runs(db, now)


def migrate_runs(db, now):
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=8').fetchone():return
    db.execute('''CREATE TABLE plan_runs(run_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id),
        action TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
        error_code TEXT, trace_available INTEGER NOT NULL DEFAULT 1)''')
    db.execute('INSERT INTO schema_migrations VALUES(8,?)',(now,))
