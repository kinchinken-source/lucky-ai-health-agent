"""Additive Phase 3 migrations; original ledger amounts stay positive magnitudes."""
def migrate_expansion(db, now):
    if not db.execute('SELECT 1 FROM schema_migrations WHERE version=3').fetchone():
        db.execute('ALTER TABLE coin_ledger ADD COLUMN direction INTEGER NOT NULL DEFAULT 1 CHECK(direction IN (-1,1))')
        db.execute('''CREATE TABLE inventory(scope TEXT NOT NULL REFERENCES game_state(scope),item_id TEXT NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity>0), acquired_at TEXT NOT NULL, PRIMARY KEY(scope,item_id))''')
        db.execute('''CREATE TABLE purchases(id TEXT PRIMARY KEY,scope TEXT NOT NULL REFERENCES game_state(scope),
            request_id TEXT NOT NULL,item_id TEXT NOT NULL,item_name TEXT NOT NULL,price INTEGER NOT NULL CHECK(price>0),
            ledger_id INTEGER NOT NULL UNIQUE REFERENCES coin_ledger(id),created_at TEXT NOT NULL,UNIQUE(scope,request_id))''')
        db.execute('''CREATE TABLE city_unlocks(scope TEXT NOT NULL REFERENCES game_state(scope),city_id TEXT NOT NULL,
            unlocked_at TEXT NOT NULL,reward INTEGER NOT NULL CHECK(reward>=0),PRIMARY KEY(scope,city_id))''')
        db.execute('INSERT INTO schema_migrations VALUES(3,?)',(now,))
    if not db.execute('SELECT 1 FROM schema_migrations WHERE version=4').fetchone():
        db.execute('''CREATE TABLE trips(id TEXT PRIMARY KEY,scope TEXT NOT NULL REFERENCES game_state(scope),
            request_id TEXT NOT NULL,route_id TEXT NOT NULL,route_snapshot TEXT NOT NULL,
            started_at TEXT NOT NULL,start_day TEXT NOT NULL,timezone TEXT NOT NULL,
            start_steps INTEGER CHECK(start_steps>=0),status TEXT NOT NULL CHECK(status IN ('active','completed')),
            eligible_steps INTEGER NOT NULL DEFAULT 0 CHECK(eligible_steps>=0),
            completed_nodes INTEGER NOT NULL DEFAULT 0 CHECK(completed_nodes>=0),completed_at TEXT,
            UNIQUE(scope,request_id))''')
        db.execute("CREATE UNIQUE INDEX one_active_trip ON trips(scope) WHERE status='active'")
        db.execute('''CREATE TABLE travel_events(id INTEGER PRIMARY KEY,scope TEXT NOT NULL REFERENCES game_state(scope),
            trip_id TEXT NOT NULL REFERENCES trips(id),kind TEXT NOT NULL CHECK(kind IN ('started','city','completed')),
            node_index INTEGER NOT NULL,city_id TEXT,created_at TEXT NOT NULL,reward INTEGER NOT NULL CHECK(reward>=0),
            eligible_steps INTEGER NOT NULL CHECK(eligible_steps>=0),UNIQUE(trip_id,kind,node_index))''')
        db.execute('INSERT INTO schema_migrations VALUES(4,?)',(now,))
