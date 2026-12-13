CREATE TABLE IF NOT EXISTS store_intel_snapshots (
    app_id TEXT NOT NULL REFERENCES apps(id),
    captured_at TEXT NOT NULL,
    storefront TEXT NOT NULL,
    category TEXT NOT NULL,
    feed TEXT NOT NULL,
    rank INTEGER NOT NULL,
    store_app_id TEXT NOT NULL,
    name TEXT NOT NULL,
    PRIMARY KEY (app_id, captured_at, storefront, category, feed, rank)
);

CREATE INDEX IF NOT EXISTS store_intel_snapshots_chart
ON store_intel_snapshots(app_id, storefront, category, feed, captured_at);

CREATE TABLE IF NOT EXISTS store_intel_keyword_ranks (
    app_id TEXT NOT NULL REFERENCES apps(id),
    observed_on TEXT NOT NULL,
    storefront TEXT NOT NULL,
    keyword TEXT NOT NULL,
    store_app_id TEXT NOT NULL,
    rank INTEGER,
    PRIMARY KEY (app_id, observed_on, storefront, keyword, store_app_id)
);

CREATE TABLE IF NOT EXISTS store_intel_review_runs (
    app_id TEXT NOT NULL REFERENCES apps(id),
    observed_at TEXT NOT NULL,
    storefront TEXT NOT NULL,
    store_app_id TEXT NOT NULL,
    sample INTEGER NOT NULL,
    topics TEXT NOT NULL,
    PRIMARY KEY (app_id, observed_at, storefront, store_app_id)
);
