"""Preserve all existing messages while adding source and tool metadata."""
def migrate_chat_metadata(db,now):
    if db.execute('SELECT 1 FROM schema_migrations WHERE version=5').fetchone():return
    db.execute("ALTER TABLE messages ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'")
    db.execute('INSERT INTO schema_migrations VALUES(5,?)',(now,))
