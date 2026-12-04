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
    if not db.execute('SELECT 1 FROM schema_migrations WHERE version=8').fetchone():
        db.execute('''CREATE TABLE plan_runs(run_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id),
        action TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, ended_at TEXT,
        error_code TEXT, trace_available INTEGER NOT NULL DEFAULT 1)''')
        db.execute('INSERT INTO schema_migrations VALUES(8,?)',(now,))
    if not db.execute('SELECT 1 FROM schema_migrations WHERE version=9').fetchone():
        db.execute('''CREATE TABLE plan_attempts(id INTEGER PRIMARY KEY, plan_id TEXT NOT NULL REFERENCES plans(id),
            body TEXT NOT NULL, created_at TEXT NOT NULL)''')
        db.execute('INSERT INTO schema_migrations VALUES(9,?)',(now,))


def migrate_rolling(db, now):
    """Opt-in v10. All DDL rolls back together, including index replacement.

    Legacy initialization remains v9 unless rolling planning is explicitly enabled.
    Calling this repeatedly, or after a rolled-back attempt, is safe.
    """
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=10').fetchone():
        return
    db.execute('SAVEPOINT planning_v10')
    try:
        statements = [
            '''CREATE TABLE rolling_cycles(
                plan_id TEXT PRIMARY KEY REFERENCES plans(id),
                user_id INTEGER NOT NULL REFERENCES users(id),
                previous_plan_id TEXT REFERENCES plans(id),
                primary_domain TEXT NOT NULL CHECK(primary_domain IN ('activity','nutrition')),
                plan_window INTEGER NOT NULL DEFAULT 7 CHECK(plan_window=7),
                start_date TEXT NOT NULL, end_date TEXT NOT NULL, timezone TEXT NOT NULL,
                template_id TEXT NOT NULL,
                phase TEXT NOT NULL CHECK(phase IN ('planning','scheduled','active','awaiting_review','closed')),
                revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
                final_review_id TEXT REFERENCES weekly_reviews(id), closed_at TEXT,
                close_reason TEXT CHECK(close_reason IN ('window_ended','early_end')),
                close_cutoff_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                CHECK(date(start_date,'+0 days') IS NOT NULL AND date(end_date,'+0 days') IS NOT NULL
                      AND date(start_date,'+0 days')=start_date AND date(end_date,'+0 days')=end_date
                      AND julianday(end_date)-julianday(start_date)=6),
                CHECK(previous_plan_id IS NULL OR previous_plan_id!=plan_id))''',
            '''CREATE UNIQUE INDEX rolling_one_open_cycle ON rolling_cycles(user_id)
               WHERE phase!='closed' ''',
            '''CREATE UNIQUE INDEX rolling_one_successor ON rolling_cycles(previous_plan_id)
               WHERE previous_plan_id IS NOT NULL''',
            '''CREATE TABLE planning_operations(
                id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
                kind TEXT NOT NULL, request_key TEXT NOT NULL, plan_id TEXT REFERENCES plans(id),
                payload_hash TEXT NOT NULL, input_hash TEXT, state TEXT NOT NULL,
                result_refs TEXT NOT NULL DEFAULT '{}',
                calls_reserved INTEGER NOT NULL DEFAULT 0 CHECK(calls_reserved>=0),
                call_limit INTEGER NOT NULL DEFAULT 0 CHECK(call_limit>=0 AND calls_reserved<=call_limit),
                revision INTEGER NOT NULL DEFAULT 1, owner_token TEXT, fence INTEGER NOT NULL DEFAULT 0,
                error_code TEXT, audit_metadata TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                UNIQUE(user_id,kind,request_key))''',
            '''CREATE UNIQUE INDEX rolling_semantic_operation ON planning_operations(plan_id,kind,input_hash)
               WHERE input_hash IS NOT NULL AND kind IN ('generation','review_final')''',
            '''CREATE TABLE slot_execution_events(
                id INTEGER PRIMARY KEY AUTOINCREMENT, record_id TEXT NOT NULL,
                plan_id TEXT NOT NULL REFERENCES rolling_cycles(plan_id), slot_id TEXT NOT NULL,
                assigned_plan_version INTEGER NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
                status TEXT NOT NULL CHECK(status IN ('completed','partial','skipped','not_recorded')),
                actual_minutes INTEGER CHECK(actual_minutes>=0 AND actual_minutes<=1440),
                difficulty TEXT CHECK(difficulty IN ('easy','appropriate','hard')),
                reason_code TEXT CHECK(reason_code IN ('time_shortage','fatigue','pain_or_discomfort','other','unknown')),
                feedback TEXT NOT NULL DEFAULT '', recorded_at TEXT NOT NULL,
                source TEXT NOT NULL CHECK(source='user_manual'),
                operation_id TEXT NOT NULL REFERENCES planning_operations(id), observed_at TEXT,
                corrects_revision INTEGER,
                UNIQUE(plan_id,slot_id,revision),
                FOREIGN KEY(plan_id,assigned_plan_version) REFERENCES plan_versions(plan_id,version),
                CHECK(status!='not_recorded' OR (actual_minutes IS NULL AND difficulty IS NULL AND reason_code IS NULL)),
                CHECK(status!='skipped' OR ((actual_minutes IS NULL OR actual_minutes=0) AND difficulty IS NULL)))''',
            'CREATE INDEX rolling_execution_watermark ON slot_execution_events(plan_id,id)',
            "ALTER TABLE plan_approvals ADD COLUMN contract_family TEXT NOT NULL DEFAULT 'legacy' CHECK(contract_family IN ('legacy','rolling_v22'))",
            'ALTER TABLE plan_approvals ADD COLUMN snapshot_digest TEXT',
            'ALTER TABLE plan_approvals ADD COLUMN cycle_revision INTEGER',
            'ALTER TABLE plan_approvals ADD COLUMN effective_from TEXT',
            "ALTER TABLE plan_approvals ADD COLUMN review_acknowledgements TEXT NOT NULL DEFAULT '{}'",
            'DROP INDEX one_publication',
            "CREATE UNIQUE INDEX one_publication ON plan_approvals(plan_id) WHERE action='approve' AND contract_family='legacy'",
            "CREATE UNIQUE INDEX rolling_version_publication ON plan_approvals(plan_id,version) WHERE action='approve' AND contract_family='rolling_v22'",
            '''CREATE TRIGGER rolling_approval_family BEFORE INSERT ON plan_approvals
               WHEN (NEW.contract_family='rolling_v22') != EXISTS(
                   SELECT 1 FROM rolling_cycles WHERE plan_id=NEW.plan_id)
               BEGIN SELECT RAISE(ABORT,'Approval contract mismatch'); END''',
            '''CREATE TRIGGER rolling_parent_match BEFORE INSERT ON rolling_cycles
               WHEN (SELECT parent_id FROM plans WHERE id=NEW.plan_id) IS NOT NEW.previous_plan_id
               BEGIN SELECT RAISE(ABORT,'Cycle predecessor mismatch'); END''',
        ]
        for sql in statements:
            db.execute(sql)
        db.execute('INSERT INTO schema_migrations VALUES(10,?)', (now,))
        db.execute('RELEASE planning_v10')
    except BaseException:
        db.execute('ROLLBACK TO planning_v10')
        db.execute('RELEASE planning_v10')
        raise


def migrate_product(db, now):
    """Opt-in v11, atomic and retryable; never run by the legacy app path."""
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=11').fetchone():
        migrate_product_layout(db,now);return
    db.execute('SAVEPOINT planning_v11')
    try:
        db.execute('''CREATE TABLE planning_intakes(id TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),
            conversation_id TEXT NOT NULL UNIQUE,revision INTEGER NOT NULL,epoch INTEGER NOT NULL,
            profile_version INTEGER NOT NULL,body TEXT NOT NULL,status TEXT NOT NULL,
            plan_id TEXT REFERENCES plans(id),created_at TEXT NOT NULL,updated_at TEXT NOT NULL)''')
        db.execute('''CREATE TABLE meal_events(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id),
            record_id TEXT NOT NULL,revision INTEGER NOT NULL,request_key TEXT NOT NULL UNIQUE,payload_hash TEXT NOT NULL,
            body TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(record_id,revision))''')
        db.execute('''CREATE TABLE food_references(id TEXT PRIMARY KEY,body TEXT NOT NULL,updated_at TEXT NOT NULL)''')
        db.execute("ALTER TABLE slot_execution_events ADD COLUMN reason_detail TEXT CHECK(reason_detail IS NULL OR reason_detail='active_rest')")
        db.execute('INSERT INTO schema_migrations VALUES(11,?)',(now,))
        db.execute('RELEASE planning_v11')
    except BaseException:
        db.execute('ROLLBACK TO planning_v11');db.execute('RELEASE planning_v11');raise
    migrate_product_layout(db,now)


def migrate_product_layout(db,now):
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=12').fetchone():return
    db.execute('SAVEPOINT planning_v12')
    try:
        db.execute("ALTER TABLE rolling_cycles ADD COLUMN product_layout TEXT NOT NULL DEFAULT '{}'")
        db.execute('INSERT INTO schema_migrations VALUES(12,?)',(now,))
        db.execute('RELEASE planning_v12')
    except BaseException:
        db.execute('ROLLBACK TO planning_v12');db.execute('RELEASE planning_v12');raise
