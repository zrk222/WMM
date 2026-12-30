CREATE TABLE IF NOT EXISTS pre_spend_inventories (
    app_id TEXT NOT NULL REFERENCES apps(id), owner TEXT NOT NULL, id TEXT NOT NULL,
    source TEXT NOT NULL, currency TEXT NOT NULL, minimum_window_days INTEGER NOT NULL,
    artifact TEXT NOT NULL, sha256 TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY (app_id, owner, id)
);
CREATE INDEX IF NOT EXISTS pre_spend_inventories_hash
ON pre_spend_inventories(app_id, owner, sha256);

CREATE TABLE IF NOT EXISTS pre_spend_scores (
    app_id TEXT NOT NULL REFERENCES apps(id), owner TEXT NOT NULL, id TEXT NOT NULL,
    inventory_sha256 TEXT NOT NULL, model TEXT NOT NULL,
    artifact TEXT NOT NULL, sha256 TEXT NOT NULL, created TEXT NOT NULL,
    PRIMARY KEY (app_id, owner, id)
);
CREATE INDEX IF NOT EXISTS pre_spend_scores_inventory
ON pre_spend_scores(app_id, owner, inventory_sha256, created);
