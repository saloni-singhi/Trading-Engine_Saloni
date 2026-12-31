CREATE TABLE IF NOT EXISTS scans (
    source TEXT NOT NULL,
    symbol TEXT NOT NULL,
    candle_end INTEGER NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (source, symbol, candle_end)
);
