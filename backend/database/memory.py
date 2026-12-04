"""Additive v6. No modification of historical messages or game tables."""
def migrate_memory(db, now):
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=6').fetchone():
        return
    db.execute('''CREATE TABLE memory_control(
        user_id INTEGER PRIMARY KEY REFERENCES users(id), epoch INTEGER NOT NULL DEFAULT 0,
        history_floor INTEGER NOT NULL DEFAULT 0)''')
    db.execute('INSERT INTO memory_control(user_id) VALUES(1)')
    db.execute('''CREATE TABLE memories(
        id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
        kind TEXT NOT NULL CHECK(kind IN ('preference','event')), slot TEXT NOT NULL,
        content TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','active','superseded','deleted')),
        source TEXT NOT NULL, source_message_id INTEGER REFERENCES messages(id),
        conversation_id TEXT REFERENCES conversations(id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        expires_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
        synthetic INTEGER NOT NULL CHECK(synthetic IN (0,1)))''')
    db.execute("CREATE UNIQUE INDEX memory_active_slot ON memories(user_id,slot) WHERE status='active'")
    db.execute("CREATE UNIQUE INDEX memory_candidate_source ON memories(source_message_id,slot) WHERE source_message_id IS NOT NULL AND status='pending'")
    db.execute('''CREATE TABLE memory_tombstones(user_id INTEGER NOT NULL REFERENCES users(id),
        slot TEXT NOT NULL, deleted_at TEXT NOT NULL, PRIMARY KEY(user_id,slot))''')
    db.execute('''CREATE TABLE context_summaries(conversation_id TEXT PRIMARY KEY REFERENCES conversations(id),
        epoch INTEGER NOT NULL, through_id INTEGER NOT NULL, summary_json TEXT NOT NULL,
        updated_at TEXT NOT NULL)''')
    db.execute('INSERT INTO schema_migrations VALUES(6,?)',(now,))
