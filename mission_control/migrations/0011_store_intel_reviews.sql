CREATE TABLE IF NOT EXISTS store_intel_reviews (
    app_id TEXT NOT NULL REFERENCES apps(id),
    storefront TEXT NOT NULL,
    store_app_id TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    attempts INTEGER NOT NULL,
    reviews TEXT NOT NULL,
    PRIMARY KEY (app_id, storefront, store_app_id)
);
