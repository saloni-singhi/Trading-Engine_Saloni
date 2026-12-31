CREATE TABLE IF NOT EXISTS crypto_signals (
  id TEXT PRIMARY KEY, updated INTEGER NOT NULL, closed INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS crypto_events (
  seq INTEGER PRIMARY KEY, signal_id TEXT NOT NULL, observed INTEGER NOT NULL,
  status TEXT NOT NULL, price REAL, UNIQUE(signal_id,status)
);
CREATE INDEX IF NOT EXISTS crypto_events_signal ON crypto_events(signal_id,seq);
