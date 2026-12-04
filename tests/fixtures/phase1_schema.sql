-- Original Phase 1 schema, no user data.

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
            