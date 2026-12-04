"""Additive Phase 2 schema. Never drop or rewrite Phase 1 tables."""

def migrate(db, now):
    db.execute('CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=2').fetchone():
        return
    statements = [
        '''CREATE TABLE game_state(
            scope TEXT PRIMARY KEY CHECK(scope IN ('real','demo')),
            total_xp REAL NOT NULL DEFAULT 0 CHECK(total_xp>=0),
            steps_total INTEGER NOT NULL DEFAULT 0 CHECK(steps_total>=0),
            level INTEGER NOT NULL DEFAULT 1 CHECK(level>=1),
            stage TEXT NOT NULL DEFAULT 'baby' CHECK(stage IN ('baby','youth','adult')),
            appearance_stage TEXT NOT NULL DEFAULT 'baby' CHECK(appearance_stage IN ('baby','youth','adult')),
            manual_appearance INTEGER NOT NULL DEFAULT 0 CHECK(manual_appearance IN (0,1)),
            closeness INTEGER NOT NULL DEFAULT 0 CHECK(closeness BETWEEN 0 AND 100),
            balance INTEGER NOT NULL DEFAULT 0 CHECK(balance>=0),
            demo_species TEXT NOT NULL DEFAULT 'dog' CHECK(demo_species IN ('cat','dog')))''',
        '''CREATE TABLE user_goals(scope TEXT NOT NULL REFERENCES game_state(scope),
            effective_date TEXT NOT NULL, steps INTEGER NOT NULL CHECK(steps>0),
            active_kcal REAL NOT NULL CHECK(active_kcal>0), PRIMARY KEY(scope,effective_date))''',
        '''CREATE TABLE task_days(scope TEXT NOT NULL REFERENCES game_state(scope), day TEXT NOT NULL,
            timezone TEXT NOT NULL, steps_goal INTEGER NOT NULL, kcal_goal REAL NOT NULL,
            logged_in INTEGER NOT NULL DEFAULT 0 CHECK(logged_in IN (0,1)),
            interacted INTEGER NOT NULL DEFAULT 0 CHECK(interacted IN (0,1)),
            rest_day INTEGER NOT NULL DEFAULT 0 CHECK(rest_day IN (0,1)), PRIMARY KEY(scope,day))''',
        '''CREATE TABLE coin_ledger(id INTEGER PRIMARY KEY, scope TEXT NOT NULL REFERENCES game_state(scope),
            event_key TEXT NOT NULL, event_type TEXT NOT NULL, reference_id TEXT NOT NULL,
            period TEXT NOT NULL, amount INTEGER NOT NULL CHECK(amount>0),
            balance_after INTEGER NOT NULL CHECK(balance_after>=0), created_at TEXT NOT NULL,
            evidence_json TEXT NOT NULL, UNIQUE(scope,event_key))''',
        '''CREATE TABLE achievements(scope TEXT NOT NULL REFERENCES game_state(scope),
            achievement_id TEXT NOT NULL, unlocked_at TEXT NOT NULL, reward INTEGER NOT NULL CHECK(reward>=0),
            PRIMARY KEY(scope,achievement_id))''',
        '''CREATE TABLE game_events(id INTEGER PRIMARY KEY,scope TEXT NOT NULL,
            kind TEXT NOT NULL,created_at TEXT NOT NULL,details_json TEXT NOT NULL)''',
        '''CREATE TABLE demo_health(date TEXT PRIMARY KEY,steps INTEGER NOT NULL CHECK(steps>=0),
            active_kcal REAL NOT NULL CHECK(active_kcal>=0))''',
        'CREATE INDEX coin_ledger_scope_period ON coin_ledger(scope,period)',
    ]
    for statement in statements:
        db.execute(statement)
    db.execute("INSERT INTO game_state(scope) VALUES('real'),('demo')")
    # Preserve existing Phase 1 unlocked stage; recomputation follows in the same transaction.
    row = db.execute('SELECT stage,appearance_stage FROM pets WHERE user_id=1').fetchone()
    if row:
        db.execute("UPDATE game_state SET stage=?,appearance_stage=? WHERE scope='real'", (row['stage'],row['appearance_stage']))
    db.execute('INSERT INTO schema_migrations VALUES(2,?)',(now,))
