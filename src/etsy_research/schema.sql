-- Etsy research store: append-only. Nothing is ever UPDATEd or DELETEd.
-- Every fetch inserts a new row stamped with fetched_at (epoch seconds) so the
-- database accumulates a full history. "Current" state is read via the v_latest_* views.

PRAGMA foreign_keys = ON;

-- Provenance ledger: the complete raw JSON of every API response, forever.
CREATE TABLE IF NOT EXISTS api_calls (
    id            INTEGER PRIMARY KEY,
    operation_id  TEXT    NOT NULL,          -- e.g. findAllListingsActive
    method        TEXT    NOT NULL,
    url           TEXT    NOT NULL,
    params_json   TEXT    NOT NULL,          -- query params as JSON
    cache_key     TEXT    NOT NULL,          -- canonical hash of (operation_id, params)
    http_status   INTEGER NOT NULL,
    response_json TEXT,                      -- complete unmodified response body
    latency_ms    INTEGER,
    fetched_at    INTEGER NOT NULL           -- epoch seconds
);
CREATE INDEX IF NOT EXISTS ix_api_calls_cache  ON api_calls (cache_key, fetched_at);
CREATE INDEX IF NOT EXISTS ix_api_calls_op     ON api_calls (operation_id, fetched_at);

-- One row per keyword-search invocation (the cache unit for searches).
CREATE TABLE IF NOT EXISTS searches (
    id            INTEGER PRIMARY KEY,
    keywords      TEXT    NOT NULL,
    cache_key     TEXT    NOT NULL,
    sort_on       TEXT,
    sort_order    TEXT,
    min_price     REAL,
    max_price     REAL,
    taxonomy_id   INTEGER,
    result_count  INTEGER NOT NULL,
    fetched_at    INTEGER NOT NULL,
    api_call_id   INTEGER REFERENCES api_calls (id)
);
CREATE INDEX IF NOT EXISTS ix_searches_cache ON searches (cache_key, fetched_at);

-- Ordered membership of a search result set, capturing the ranking at that moment.
CREATE TABLE IF NOT EXISTS search_results (
    id             INTEGER PRIMARY KEY,
    search_id      INTEGER NOT NULL REFERENCES searches (id),
    listing_id     INTEGER NOT NULL,
    position       INTEGER NOT NULL,
    price_amount   INTEGER,
    price_divisor  INTEGER,
    currency_code  TEXT
);
CREATE INDEX IF NOT EXISTS ix_search_results_search  ON search_results (search_id);
CREATE INDEX IF NOT EXISTS ix_search_results_listing ON search_results (listing_id);

-- Normalized ShopListing observations. One row per time we saw the listing.
CREATE TABLE IF NOT EXISTS listing_snapshots (
    id                      INTEGER PRIMARY KEY,
    listing_id              INTEGER NOT NULL,
    shop_id                 INTEGER,
    user_id                 INTEGER,
    title                   TEXT,
    description             TEXT,
    state                   TEXT,
    price_amount            INTEGER,
    price_divisor           INTEGER,
    currency_code           TEXT,
    quantity                INTEGER,
    num_favorers            INTEGER,
    tags_json               TEXT,
    url                     TEXT,
    taxonomy_id             INTEGER,
    creation_timestamp      INTEGER,
    last_modified_timestamp INTEGER,
    raw_json                TEXT NOT NULL,
    fetched_at              INTEGER NOT NULL,
    api_call_id             INTEGER REFERENCES api_calls (id)
);
CREATE INDEX IF NOT EXISTS ix_listing_snap_listing ON listing_snapshots (listing_id, fetched_at);
CREATE INDEX IF NOT EXISTS ix_listing_snap_shop    ON listing_snapshots (shop_id);

-- Review observations (full text preserved for future NLI classification).
CREATE TABLE IF NOT EXISTS reviews (
    id                INTEGER PRIMARY KEY,
    shop_id           INTEGER,
    listing_id        INTEGER,
    transaction_id    INTEGER,
    buyer_user_id     INTEGER,
    rating            INTEGER,
    review_text       TEXT,
    language          TEXT,
    image_url         TEXT,
    create_timestamp  INTEGER,
    update_timestamp  INTEGER,
    raw_json          TEXT NOT NULL,
    fetched_at        INTEGER NOT NULL,
    api_call_id       INTEGER REFERENCES api_calls (id),
    media_file_id     INTEGER REFERENCES media_files (id)
);
CREATE INDEX IF NOT EXISTS ix_reviews_listing ON reviews (listing_id, fetched_at);
CREATE INDEX IF NOT EXISTS ix_reviews_shop    ON reviews (shop_id, fetched_at);

-- Downloaded binaries, deduplicated by content hash.
CREATE TABLE IF NOT EXISTS media_files (
    id            INTEGER PRIMARY KEY,
    source_type   TEXT    NOT NULL,          -- listing_image | listing_video | review_image
    source_url    TEXT    NOT NULL,
    local_path    TEXT    NOT NULL,
    sha256        TEXT    NOT NULL UNIQUE,
    bytes         INTEGER,
    content_type  TEXT,
    downloaded_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS listing_images (
    id                INTEGER PRIMARY KEY,
    listing_id        INTEGER NOT NULL,
    listing_image_id  INTEGER,
    rank              INTEGER,
    url_fullxfull     TEXT,
    full_width        INTEGER,
    full_height       INTEGER,
    hex_code          TEXT,
    alt_text          TEXT,
    media_file_id     INTEGER REFERENCES media_files (id),
    raw_json          TEXT NOT NULL,
    fetched_at        INTEGER NOT NULL,
    api_call_id       INTEGER REFERENCES api_calls (id)
);
CREATE INDEX IF NOT EXISTS ix_listing_images_listing ON listing_images (listing_id, fetched_at);

CREATE TABLE IF NOT EXISTS listing_videos (
    id             INTEGER PRIMARY KEY,
    listing_id     INTEGER NOT NULL,
    video_id       INTEGER,
    video_url      TEXT,
    thumbnail_url  TEXT,
    width          INTEGER,
    height         INTEGER,
    video_state    TEXT,
    media_file_id  INTEGER REFERENCES media_files (id),
    raw_json       TEXT NOT NULL,
    fetched_at     INTEGER NOT NULL,
    api_call_id    INTEGER REFERENCES api_calls (id)
);
CREATE INDEX IF NOT EXISTS ix_listing_videos_listing ON listing_videos (listing_id, fetched_at);

-- Shop observations.
CREATE TABLE IF NOT EXISTS shops (
    id           INTEGER PRIMARY KEY,
    shop_id      INTEGER NOT NULL,
    shop_name    TEXT,
    raw_json     TEXT NOT NULL,
    fetched_at   INTEGER NOT NULL,
    api_call_id  INTEGER REFERENCES api_calls (id)
);
CREATE INDEX IF NOT EXISTS ix_shops_shop ON shops (shop_id, fetched_at);

-- "Current state" views: the newest observation of each entity. Raw history stays intact.
CREATE VIEW IF NOT EXISTS v_latest_listing AS
    SELECT * FROM (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY listing_id ORDER BY fetched_at DESC, id DESC) AS rn
        FROM listing_snapshots
    ) WHERE rn = 1;

CREATE VIEW IF NOT EXISTS v_latest_shop AS
    SELECT * FROM (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY shop_id ORDER BY fetched_at DESC, id DESC) AS rn
        FROM shops
    ) WHERE rn = 1;

CREATE VIEW IF NOT EXISTS v_latest_search AS
    SELECT * FROM (
        SELECT *, ROW_NUMBER() OVER (PARTITION BY cache_key ORDER BY fetched_at DESC, id DESC) AS rn
        FROM searches
    ) WHERE rn = 1;
