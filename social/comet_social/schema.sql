PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, scope TEXT NOT NULL, state TEXT NOT NULL,
 kickoff TEXT NOT NULL, due TEXT NOT NULL, version TEXT, fingerprint TEXT,
 stage TEXT NOT NULL, fixtures TEXT NOT NULL, options TEXT NOT NULL,
 override_due TEXT, error TEXT, retry_at TEXT, attempts INTEGER NOT NULL DEFAULT 0,
 edited INTEGER NOT NULL DEFAULT 0, updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS due_jobs ON jobs(scope,state,due);
CREATE TABLE IF NOT EXISTS versions(
 id TEXT PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id), created TEXT NOT NULL,
 facts TEXT NOT NULL, caption TEXT NOT NULL, images TEXT NOT NULL, options TEXT NOT NULL,
 evidence TEXT NOT NULL, policy TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS png(sha TEXT PRIMARY KEY, data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS reviews(
 id INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id), version TEXT NOT NULL REFERENCES versions(id),
 decision TEXT NOT NULL, time TEXT NOT NULL, due TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts(
 id INTEGER PRIMARY KEY, job TEXT NOT NULL REFERENCES jobs(id), version TEXT NOT NULL REFERENCES versions(id),
 started TEXT NOT NULL, outcome TEXT NOT NULL, detail TEXT, evidence TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reservations(
 fixture_key TEXT PRIMARY KEY, attempt INTEGER NOT NULL REFERENCES attempts(id)
);
CREATE TABLE IF NOT EXISTS posts(
 job TEXT PRIMARY KEY REFERENCES jobs(id), version TEXT NOT NULL REFERENCES versions(id),
 page TEXT NOT NULL, post_id TEXT NOT NULL, published TEXT NOT NULL,
 receipt TEXT NOT NULL, simulated INTEGER NOT NULL, UNIQUE(page,post_id,simulated)
);
CREATE TABLE IF NOT EXISTS events(
 id INTEGER PRIMARY KEY, time TEXT NOT NULL, job TEXT, kind TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS excluded(fixture_key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS checkpoints(fixture_key TEXT, stage TEXT, kickoff TEXT, time TEXT,
 PRIMARY KEY(fixture_key,stage,kickoff));
CREATE TABLE IF NOT EXISTS ai(
 cache_key TEXT PRIMARY KEY, day TEXT, reserve REAL NOT NULL, cost REAL, usage TEXT, caption TEXT
);
CREATE TABLE IF NOT EXISTS recaps(
 recap_key TEXT PRIMARY KEY, page TEXT NOT NULL, kind TEXT NOT NULL,
 season TEXT NOT NULL, gw INTEGER NOT NULL, night_bkk TEXT,
 state TEXT NOT NULL, post_id TEXT, published TEXT,
 detail TEXT NOT NULL, updated TEXT NOT NULL
);
PRAGMA user_version=1;
