# etsy-research

An Etsy Open API v3 client that collects market-research data — competitor
listings, reviews, images, and videos — into an **append-only SQLite store**
using a **cache-aside** pattern. Built for single-user, local data hoarding to
support a Print-on-Demand (PoD) business.

---

## Table of contents

1. [Overview](#1-overview)
2. [Install / setup](#2-install--setup)
3. [Architecture / module map](#3-architecture--module-map)
4. [The cache-aside flow](#4-the-cache-aside-flow)
5. [Database schema](#5-database-schema)
6. [Etsy API notes](#6-etsy-api-notes)
7. [Testing](#7-testing)
8. [Extending](#8-extending)

---

## 1. Overview

`etsy-research` is a personal research tool. It pulls public market data from
Etsy and accumulates it locally so you can analyze competitor pricing, tags,
review sentiment, and product imagery for a Print-on-Demand business — without
re-querying Etsy every time and without ever losing past observations.

Two ideas define the design:

- **Cache-aside.** Every read first checks the local SQLite store. If a recent
  enough result is present (within a per-call `max_age`), it is returned with no
  network call. Otherwise the API is queried, the result is persisted, and the
  fresh data is returned.
- **Durable, append-only backing store.** Nothing is ever `UPDATE`d or
  `DELETE`d. Each fetch `INSERT`s a new row stamped with `fetched_at` (epoch
  seconds), so the database accumulates a full history of how listings, shops,
  and search rankings changed over time. "Current" state is read through
  `v_latest_*` views.

### No OAuth

All of the market-research endpoints this client uses are **scope-free** —
they require only an application API key, not user authorization. There is **no
OAuth flow** anywhere in the codebase. Authentication is a single header:

```
x-api-key: keystring:shared_secret
```

The header value is `keystring` and `shared_secret` joined by a colon
(`Config.api_key_header`).

### Tech stack

| Concern        | Choice |
|----------------|--------|
| Language       | Python 3.14 (`requires-python = ">=3.14"`) |
| Package / env  | [uv](https://docs.astral.sh/uv/) (`uv_build` backend) |
| HTTP           | [httpx](https://www.python-httpx.org/) (sync `httpx.Client`) |
| Models         | [pydantic](https://docs.pydantic.dev/) v2 (`>=2.13.4`) |
| CLI            | [typer](https://typer.tiangolo.com/) (`>=0.26.7`) |
| Storage        | stdlib `sqlite3` (no ORM) |
| Tests          | `pytest` + `respx` (httpx mocking) |

The distribution exposes one console script, `etsy-research`, mapped to
`etsy_research.cli:app`.

---

## 2. Install / setup

```bash
# 1. Install dependencies into a virtual environment.
uv sync

# 2. Create your local config from the template.
cp .env.example .env

# 3. Edit .env and fill in your Etsy app credentials.
```

Register an app at <https://www.etsy.com/developers/register> to obtain your
keystring and shared secret.

### Environment variables

Configuration is resolved by `Config.from_env()`, which optionally loads a
`.env` file first (via `_load_dotenv`, using `os.environ.setdefault` so real
environment variables always win) and then reads:

| Variable               | Required | Default                       | Meaning |
|------------------------|----------|-------------------------------|---------|
| `ETSY_KEYSTRING`       | **yes**  | —                             | App keystring (first half of `x-api-key`). |
| `ETSY_SHARED_SECRET`   | **yes**  | —                             | App shared secret (second half of `x-api-key`). |
| `ETSY_DB_PATH`         | no       | `data/etsy_research.sqlite`   | Path to the SQLite file. |
| `ETSY_MEDIA_DIR`       | no       | `media`                       | Directory for downloaded media binaries. |
| `ETSY_DEFAULT_MAX_AGE` | no       | `86400` (24h)                 | Default cache freshness threshold, seconds (float). |
| `ETSY_RATE_PER_SECOND` | no       | `10`                          | Token-bucket refill rate (float). |
| `ETSY_RATE_PER_DAY`    | no       | `10000`                       | Rolling daily request cap (int). |

`Config.base_url` is fixed to `https://openapi.etsy.com` (not env-driven).

`Config.from_env()` raises `RuntimeError` if either credential is missing.
Code that only touches the local database (and never the network) can construct
a `Config` directly instead of going through `from_env()`.

---

## 3. Architecture / module map

The package lives under `src/etsy_research/`. The public entry point is
`etsy_research.client.EtsyResearchClient` (re-exported lazily from
`__init__.py` along with `Config` via a module-level `__getattr__`).

```
Config ─┐
        ├─► Transport ─► RateLimiter        (HTTP + throttling)
        │       │
        │       └─► paginate                (full result-set gathering)
        │
        ├─► Store  ◄── schema.sql            (append-only SQLite)
        │
        ├─► MediaDownloader ─► Store         (content-addressed binaries)
        │
        └─► EtsyResearchClient               (public facade, cache-aside)
                │
                └─► models (pydantic)        (typed views, extra="allow")
```

### `config.py`

- **`Config`** — a frozen dataclass holding `keystring`, `shared_secret`,
  `db_path`, `media_dir`, `default_max_age`, `rate_per_second`, `rate_per_day`,
  and `base_url` (default `https://openapi.etsy.com`).
- **`Config.api_key_header`** (property) — returns `f"{keystring}:{shared_secret}"`,
  the value sent in the `x-api-key` header.
- **`Config.from_env(dotenv=".env")`** (classmethod) — loads the dotenv file
  (unless `dotenv=None`), reads the environment, and builds a `Config`. Raises
  `RuntimeError` if credentials are absent.
- **`_load_dotenv(path)`** — a minimal `KEY=value` parser. Skips blanks and
  `#` comments, strips surrounding quotes, and uses `os.environ.setdefault`
  (never overwrites existing env vars). Silently no-ops if the file is missing.

### `ratelimit.py`

- **`RateLimiter(per_second, per_day, *, sleep, monotonic, wallclock)`** — a
  thread-safe (`threading.Lock`) **token bucket** combined with a **rolling
  per-day cap**. Bucket capacity is `max(1.0, per_second)`; tokens refill at
  `per_second` tokens/sec. `acquire()` blocks (sleeps) until a token is
  available, decrements it, and increments the day counter. The day boundary is
  computed as `int(wallclock // 86400)`; when the day rolls over, the counter
  resets to 0. The injectable `sleep`/`monotonic`/`wallclock` callables make the
  limiter fully deterministic in tests.
- **`DailyLimitExceeded(RuntimeError)`** — raised by `acquire()` when the
  configured `per_day` budget is exhausted, so a long enrichment run fails
  loudly rather than hammering Etsy into 429s.

### `transport.py`

- **`Transport(config, *, client, rate_limiter, max_retries=5, sleep=time.sleep)`** —
  wraps an `httpx.Client` configured with `base_url`, the `x-api-key` header
  (from `config.api_key_header`), and a 30s timeout. Owns a `RateLimiter`.
- **`Transport.get(path, params=None)`** — drops `None`-valued params, calls
  `rate_limiter.acquire()`, issues the GET, and measures latency in ms. On
  `200` returns a `Response`. On a **retryable** status (`429` or any `5xx`) it
  sleeps `_backoff(...)` and retries up to `max_retries`. On a `4xx` it raises
  `EtsyAPIError` immediately; exhausting retries on a `429`/`5xx` also raises
  `EtsyAPIError`.
- **`_backoff(resp, attempt)`** — honors the `Retry-After` header (parsed as
  seconds) when present; otherwise exponential backoff `min(2**attempt, 30.0)`.
- **`Response`** — a dataclass: `status_code`, `json`, `text` (the raw body,
  preserved so the store can hoard it), `url`, `latency_ms`.
- **`EtsyAPIError(RuntimeError)`** — carries `status_code`; message is
  `Etsy API {status}: {message}`.

### `paginate.py`

- **`PAGE_SIZE = 100`** — Etsy's maximum page size.
- **`paginate(fetch, *, max_results=None, page_size=PAGE_SIZE)`** — drives
  offset pagination over a `{"count": N, "results": [...]}` endpoint.
  `fetch(limit, offset)` performs one request and returns its `Response`.
  Accumulates all `results` and returns `(results, responses)` — the second
  element is every page `Response`, kept for provenance. Stops when it reaches
  `count`, hits an empty/short page, or collects `max_results` items (the final
  list is sliced to `max_results`). The per-page `limit` shrinks to request only
  the remaining items when a `max_results` cap is set.

### `models.py`

Pydantic v2 models that provide a typed view of the fields the project cares
about, while **`model_config = ConfigDict(extra="allow")`** on the shared
`_Base` keeps any extra/future Etsy fields. (The full raw JSON is stored
regardless, so these models never cause data loss.)

- **`Money`** — `amount`, `divisor`, `currency_code`, plus
  `as_float()` which returns `amount / divisor` (or `None` if `amount is None`
  or the divisor is falsy).
- **`ShopListing`** — `listing_id` (required), `shop_id`, `user_id`, `title`,
  `description`, `state`, `quantity`, `num_favorers`, `tags`, `url`,
  `taxonomy_id`, and `price: Money | None`.
- **`ListingReview`** — `shop_id`, `listing_id`, `transaction_id`,
  `buyer_user_id`, `rating`, `review`, `language`, `image_url_fullxfull`.
- **`ListingImage`** — `listing_id`, `listing_image_id`, `rank`,
  `url_fullxfull`, `full_width`, `full_height`, `alt_text`.
- **`ListingVideo`** — `video_id`, `video_url`, `thumbnail_url`, `width`,
  `height`, `video_state`.
- **`Shop`** — `shop_id` (required), `shop_name`.

### `media.py`

- **`MediaDownloader(store, media_dir, *, client)`** — uses its own
  `httpx.Client` (60s timeout, `follow_redirects=True`).
- **`MediaDownloader.download(url, *, source_type)`** — downloads `url`, hashes
  the bytes with **sha256**, and consults `store.find_media_by_hash`. If the
  content was already stored, returns the existing `media_files.id` (dedup).
  Otherwise it derives a file extension from the `Content-Type` header (falling
  back to the URL suffix, else `.bin`), writes the bytes to
  `media_dir/{sha256}{ext}` (content-addressed filename), and inserts a
  `media_files` row, returning its id. Returns `None` for a falsy URL.

### `cache.py`

- **`cache_key(operation_id, params)`** — a stable cache key: it drops
  `None`-valued params, then hashes `operation_id + "\n" +
  json.dumps(params, sort_keys=True)` with **sha256**. So the same logical
  request always maps to the same key regardless of dict ordering or `None`s.
- **`is_fresh(fetched_at, max_age, *, now=None)`** — `True` if
  `now - fetched_at <= max_age`. `max_age <= 0` always misses (forces a
  refetch); `max_age == inf` always hits if any record exists.

### `store.py`

- **`Store`** — a thin, ORM-free, **append-only** wrapper over an
  `sqlite3.Connection`. The constructor sets `row_factory = sqlite3.Row`,
  enables `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`, then runs
  the schema. The schema text is loaded from `schema.sql` packaged alongside the
  module via `importlib.resources` (`resources.files("etsy_research")`). Every
  method `INSERT`s; nothing updates or deletes. Each insert commits and stamps
  `fetched_at` (epoch seconds via `_now()`); JSON is serialized with
  `_dumps` (sorted keys, `ensure_ascii=False`).
  - **`Store.open(path)`** (classmethod) — creates parent dirs (unless
    `:memory:`) and connects.
  - Provenance: **`record_api_call(...)`** (inserts an `api_calls` row; computes
    `cache_key` if not supplied), **`latest_api_call(key)`** (newest **200-only**
    row for a cache key).
  - Searches: **`insert_search(...)`**, **`latest_search(key)`**,
    **`insert_search_results(search_id, listings)`** (positional membership),
    **`search_listings(search_id)`** (joins each `search_results` row to the
    newest matching `listing_snapshots` row, in result order).
  - Normalized entities: **`insert_listing_snapshot(listing, api_call_id)`**,
    **`insert_review(review, api_call_id, media_file_id=None)`**,
    **`insert_listing_image(image, api_call_id, media_file_id=None)`**,
    **`insert_listing_video(video, listing_id, api_call_id, media_file_id=None)`**,
    **`insert_shop(shop, api_call_id)`**.
  - Media: **`find_media_by_hash(sha256)`**, **`insert_media_file(...)`** (also
    deduplicates by hash, returning the existing id if present).

### `client.py`

- **`EtsyResearchClient(config, *, transport, store, media)`** — the single
  public surface. It wires together a `Store` (opened at `config.db_path`), a
  `Transport`, and a `MediaDownloader`, each of which can be injected (used in
  tests). `from_env()` builds one from `Config.from_env()`. It is a context
  manager; `close()` closes transport, media, and store.

  Two private cache-aside helpers back most methods:

  - **`_single(...)`** → `(data, hit, api_call_id)` — for single-object
    endpoints. Computes the key, checks `latest_api_call`; on a fresh hit returns
    the parsed stored JSON with `hit=True`, `api_call_id=None`. On a miss it
    issues one GET, records the raw response in `api_calls`, and returns the
    parsed body plus the new call id.
  - **`_collection(...)`** → `_Collection(items, hit, api_call_id)` — for any
    `{count, results}` endpoint. On a fresh hit it returns `results` parsed from
    the stored aggregate JSON (`api_call_id=None`, because normalized rows
    already exist). On a miss it **paginates the full set**, records **one
    aggregated** `api_calls` row (`{"count": len(items), "results": items}`), and
    returns the items plus that call id so the caller can write normalized rows.

  `search()` does **not** use these helpers — it has a dedicated path that caches
  on the **`searches`** table (via `latest_search`) rather than on
  `api_calls.cache_key`.

  Public methods:

  | Method | Etsy `operationId` | Endpoint (under `/v3/application`) |
  |--------|--------------------|-------------------------------------|
  | `search(keywords, *, max_age=None, max_results=None, sort_on=None, sort_order=None, min_price=None, max_price=None, taxonomy_id=None) -> list[ShopListing]` | `findAllListingsActive` | `GET /listings/active` |
  | `get_listing(listing_id, *, max_age=None) -> ShopListing` | `getListing` | `GET /listings/{listing_id}` |
  | `get_listings(listing_ids, *, max_age=None) -> list[ShopListing]` | `getListingsByListingIds` | `GET /listings/batch` (≤100 ids; raises `ValueError` if more) |
  | `get_listing_reviews(listing_id, *, max_age=None, max_results=None, download_images=False) -> list[ListingReview]` | `getReviewsByListing` | `GET /listings/{listing_id}/reviews` |
  | `get_shop_reviews(shop_id, *, max_age=None, max_results=None, download_images=False) -> list[ListingReview]` | `getReviewsByShop` | `GET /shops/{shop_id}/reviews` |
  | `get_listing_images(listing_id, *, max_age=None, download=True) -> list[ListingImage]` | `getListingImages` | `GET /listings/{listing_id}/images` |
  | `get_listing_videos(listing_id, *, max_age=None, download=True) -> list[ListingVideo]` | `getListingVideos` | `GET /listings/{listing_id}/videos` |
  | `get_shop(shop_id, *, max_age=None) -> Shop` | `getShop` | `GET /shops/{shop_id}` |
  | `enrich_listing(listing_id, *, max_age=None, download=True) -> dict` | — | convenience: calls `get_listing` + `get_listing_reviews` + `get_listing_images` + `get_listing_videos` and returns them under keys `listing`, `reviews`, `images`, `videos` |

  Notes on individual methods:

  - `get_listings` sorts and comma-joins the ids before building params, so the
    cache key is order-independent.
  - `get_listing` / `get_shop` unwrap a `{"results": [...]}` envelope if Etsy
    returns one, otherwise treat the body as the object directly.
  - `download_images` / `download` flags control whether `MediaDownloader`
    fetches the binaries; review images come from `image_url_fullxfull`, listing
    images from `url_fullxfull`, videos from `video_url`.
  - `max_age` is per call: `0` forces a refetch; `None` uses
    `config.default_max_age`.

### `cli.py`

A thin Typer wrapper. `app = typer.Typer(add_completion=False, ...)`; each
command opens an `EtsyResearchClient.from_env()` context manager.

- **`search KEYWORDS [--max-age S] [--limit N] [--sort-on ...]`** — searches
  active listings, stores the full result set, and prints the first 20 with id,
  price, and title (`sort_on` accepts `created | price | score`).
- **`enrich LISTING_ID [--max-age S] [--no-download]`** — fetches a listing plus
  its reviews, images, and videos; prints counts. `--no-download` skips media
  binaries.
- **`reviews LISTING_ID [--max-age S] [--download-images]`** — fetches and stores
  all reviews for a listing; prints the count.

### `schema.sql`

The complete SQLite DDL (tables, indexes, and the three `v_latest_*` views).
See [Database schema](#5-database-schema).

---

## 4. The cache-aside flow

Every read decides **hit vs. miss** the same way, differing only in *which*
table holds the cache record.

1. **Compute the cache key.** `cache_key(operation_id, params)` produces a
   sha256 over the operation id and the sorted, non-`None` params.
2. **Look up the latest matching row.**
   - For **search**: `store.latest_search(key)` — the newest row in the
     **`searches`** table with that `cache_key`.
   - For **everything else** (single + collection): `store.latest_api_call(key)`
     — the newest **HTTP 200** row in **`api_calls`** with that `cache_key`.
3. **Check freshness.** `is_fresh(row["fetched_at"], max_age)` compares the
   row's `fetched_at` against the resolved `max_age` (per-call override or
   `config.default_max_age`).
4. **On a hit**, return parsed stored data with **no network call**:
   - search → re-reads listings via `store.search_listings(...)` and parses each
     `raw_json` into a `ShopListing`.
   - `_single` → parses `api_calls.response_json`.
   - `_collection` → parses `results` out of the stored aggregate JSON.
5. **On a miss**, hit Etsy (paginating the *full* set for list/search
   endpoints), then **persist before returning**:
   - Record the raw response (`api_calls.response_json`; for collections/search,
     one aggregated `{"count", "results"}` row).
   - Insert the normalized typed rows (`listing_snapshots`, `reviews`,
     `listing_images`, `listing_videos`, `shops`) and, for search, the
     `searches` + `search_results` rows.
   - Return the freshly parsed models.

Because the store is append-only, a miss never overwrites prior data — it adds
a new observation. **Searches cache on the `searches` table; single/collection
endpoints cache on `api_calls.cache_key`.**

---

## 5. Database schema

Defined in `src/etsy_research/schema.sql`. **Append-only design:** every fetch
`INSERT`s a new row stamped with **`fetched_at`** (epoch seconds), so the
database preserves full history — nothing is ever updated or deleted. The
three **`v_latest_*` views** expose the newest observation of each entity using
a `ROW_NUMBER() OVER (PARTITION BY ... ORDER BY fetched_at DESC, id DESC)`
window, filtered to `rn = 1`.

**Hybrid storage:** the full, unmodified raw JSON is kept in
`api_calls.response_json` *and* in each entity's per-object `raw_json` column,
alongside normalized, typed columns for convenient SQL. So unknown/future Etsy
fields are never lost (see `test_unknown_fields_survive_in_raw_json` and
`test_raw_json_preserves_unknown_fields`) while common fields stay queryable.

### `api_calls` — provenance ledger (raw JSON of every response, forever)

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `operation_id` | TEXT NOT NULL | e.g. `findAllListingsActive` |
| `method` | TEXT NOT NULL | |
| `url` | TEXT NOT NULL | |
| `params_json` | TEXT NOT NULL | query params as JSON |
| `cache_key` | TEXT NOT NULL | canonical hash of `(operation_id, params)` |
| `http_status` | INTEGER NOT NULL | |
| `response_json` | TEXT | complete unmodified response body |
| `latency_ms` | INTEGER | |
| `fetched_at` | INTEGER NOT NULL | epoch seconds |

Indexes: `(cache_key, fetched_at)`, `(operation_id, fetched_at)`.

### `searches` — one row per keyword-search invocation (the cache unit for searches)

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `keywords` | TEXT NOT NULL | |
| `cache_key` | TEXT NOT NULL | |
| `sort_on` | TEXT | |
| `sort_order` | TEXT | |
| `min_price` | REAL | |
| `max_price` | REAL | |
| `taxonomy_id` | INTEGER | |
| `result_count` | INTEGER NOT NULL | |
| `fetched_at` | INTEGER NOT NULL | |
| `api_call_id` | INTEGER → `api_calls(id)` | |

Index: `(cache_key, fetched_at)`.

### `search_results` — ordered membership / ranking of a search at that moment

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `search_id` | INTEGER NOT NULL → `searches(id)` | |
| `listing_id` | INTEGER NOT NULL | |
| `position` | INTEGER NOT NULL | rank within the result set |
| `price_amount` | INTEGER | |
| `price_divisor` | INTEGER | |
| `currency_code` | TEXT | |

Indexes: `(search_id)`, `(listing_id)`.

### `listing_snapshots` — normalized `ShopListing` observations (one row per sighting)

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `listing_id` | INTEGER NOT NULL | |
| `shop_id` | INTEGER | |
| `user_id` | INTEGER | |
| `title` | TEXT | |
| `description` | TEXT | |
| `state` | TEXT | |
| `price_amount` | INTEGER | |
| `price_divisor` | INTEGER | |
| `currency_code` | TEXT | |
| `quantity` | INTEGER | |
| `num_favorers` | INTEGER | |
| `tags_json` | TEXT | tags serialized to JSON |
| `url` | TEXT | |
| `taxonomy_id` | INTEGER | |
| `creation_timestamp` | INTEGER | |
| `last_modified_timestamp` | INTEGER | |
| `raw_json` | TEXT NOT NULL | full listing JSON |
| `fetched_at` | INTEGER NOT NULL | |
| `api_call_id` | INTEGER → `api_calls(id)` | |

Indexes: `(listing_id, fetched_at)`, `(shop_id)`.

### `reviews` — review observations (full text preserved for later NLI/classification)

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `shop_id` | INTEGER | |
| `listing_id` | INTEGER | |
| `transaction_id` | INTEGER | |
| `buyer_user_id` | INTEGER | |
| `rating` | INTEGER | |
| `review_text` | TEXT | from the review's `review` field |
| `language` | TEXT | |
| `image_url` | TEXT | from `image_url_fullxfull` |
| `create_timestamp` | INTEGER | accepts `create_timestamp`/`created_timestamp` |
| `update_timestamp` | INTEGER | accepts `update_timestamp`/`updated_timestamp` |
| `raw_json` | TEXT NOT NULL | |
| `fetched_at` | INTEGER NOT NULL | |
| `api_call_id` | INTEGER → `api_calls(id)` | |
| `media_file_id` | INTEGER → `media_files(id)` | set when the review image is downloaded |

Indexes: `(listing_id, fetched_at)`, `(shop_id, fetched_at)`.

### `media_files` — downloaded binaries, deduplicated by content hash

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `source_type` | TEXT NOT NULL | `listing_image` \| `listing_video` \| `review_image` |
| `source_url` | TEXT NOT NULL | |
| `local_path` | TEXT NOT NULL | `media_dir/{sha256}{ext}` |
| `sha256` | TEXT NOT NULL **UNIQUE** | content hash → enables dedup |
| `bytes` | INTEGER | |
| `content_type` | TEXT | |
| `downloaded_at` | INTEGER NOT NULL | |

**Dedup:** the `sha256 UNIQUE` constraint plus `find_media_by_hash` means
identical bytes are stored once on disk and once in this table, even across
different source URLs (see `test_media_dedup_by_hash` and
`test_download_writes_file_and_dedupes`).

### `listing_images`

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `listing_id` | INTEGER NOT NULL | |
| `listing_image_id` | INTEGER | |
| `rank` | INTEGER | |
| `url_fullxfull` | TEXT | |
| `full_width` | INTEGER | |
| `full_height` | INTEGER | |
| `hex_code` | TEXT | |
| `alt_text` | TEXT | |
| `media_file_id` | INTEGER → `media_files(id)` | |
| `raw_json` | TEXT NOT NULL | |
| `fetched_at` | INTEGER NOT NULL | |
| `api_call_id` | INTEGER → `api_calls(id)` | |

Index: `(listing_id, fetched_at)`.

### `listing_videos`

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `listing_id` | INTEGER NOT NULL | |
| `video_id` | INTEGER | |
| `video_url` | TEXT | |
| `thumbnail_url` | TEXT | |
| `width` | INTEGER | |
| `height` | INTEGER | |
| `video_state` | TEXT | |
| `media_file_id` | INTEGER → `media_files(id)` | |
| `raw_json` | TEXT NOT NULL | |
| `fetched_at` | INTEGER NOT NULL | |
| `api_call_id` | INTEGER → `api_calls(id)` | |

Index: `(listing_id, fetched_at)`.

### `shops` — shop observations

| Column | Type | Notes |
|--------|------|-------|
| `id` | INTEGER PK | |
| `shop_id` | INTEGER NOT NULL | |
| `shop_name` | TEXT | |
| `raw_json` | TEXT NOT NULL | |
| `fetched_at` | INTEGER NOT NULL | |
| `api_call_id` | INTEGER → `api_calls(id)` | |

Index: `(shop_id, fetched_at)`.

### Views — "current state"

Each selects the newest row per entity via a window function (`rn = 1`), leaving
the full history intact in the base tables.

| View | Partitioned by | Newest row of |
|------|----------------|---------------|
| `v_latest_listing` | `listing_id` | `listing_snapshots` |
| `v_latest_shop` | `shop_id` | `shops` |
| `v_latest_search` | `cache_key` | `searches` |

---

## 6. Etsy API notes

All endpoints used are **scope-free** market-research endpoints — they need only
the app `x-api-key`, no OAuth/user token:

| `operationId` | Purpose |
|---------------|---------|
| `findAllListingsActive` | keyword-search active listings (`search`) |
| `getListing` | one listing by id |
| `getListingsByListingIds` | batch up to 100 listings by id |
| `getReviewsByListing` | reviews for a listing |
| `getReviewsByShop` | reviews for a shop |
| `getListingImages` | a listing's images |
| `getListingVideos` | a listing's videos |
| `getShop` | one shop by id |

**Rate limits.** Etsy enforces roughly **10 requests/second** and **10,000
requests/day** per app. The `RateLimiter` throttles to stay under the
per-second rate and raises `DailyLimitExceeded` before exceeding the daily
budget. The `Transport` additionally retries `429`/`5xx` with backoff, honoring
`Retry-After`.

**Review images.** A review exposes at most one image, via
`image_url_fullxfull` — stored in `reviews.image_url` and optionally downloaded
to `media_files` (`source_type="review_image"`).

**N+1 enrichment.** Search results (`findAllListingsActive`) do **not** embed
media. To collect a listing's images and videos you must make follow-up calls
per listing (`get_listing_images`, `get_listing_videos`) — i.e. enrichment is an
N+1 pattern. `enrich_listing` bundles the per-listing calls for convenience.

---

## 7. Testing

```bash
uv run pytest
```

Tests use **`respx`** to mock `httpx`, so **no live Etsy API calls** are made
(the real API key is withheld). The pytest config sets `testpaths = ["tests"]`
and `-q`. The `config` fixture (`tests/conftest.py`) builds a `Config` with dummy
credentials (`ks`/`ss`), a `tmp_path` DB and media dir, and a very high
per-second rate so throttling never slows tests.

| Test file | Covers |
|-----------|--------|
| `tests/test_store.py` | append-only inserts and lookups; `latest_api_call` ignores non-200; snapshots keep history while `v_latest_listing` shows the newest; `raw_json` preserves unknown fields; search round-trip ordering; media dedup by hash. |
| `tests/test_transport.py` | `x-api-key` header is sent and `None` params dropped; retry-then-succeed on `429` honoring `Retry-After`; `4xx` raises `EtsyAPIError` immediately; `RateLimiter` per-second blocking; `RateLimiter` daily-cap raising. |
| `tests/test_paginate.py` | gathers all pages in order; respects `max_results` (and shrinks the last page); stops on a short page. |
| `tests/test_media.py` | download writes the file, derives the extension, and dedupes identical bytes; falsy URL returns `None`. |
| `tests/test_client.py` | search miss-then-hit uses no network; `max_age=0` forces refetch; search is append-only (history + multiple `searches` rows); search paginates the full set; reviews cache and store text; listing images download media; unknown fields survive in `api_calls.response_json`. |

---

## 8. Extending

To add a new Etsy endpoint:

1. **Add a client method** in `client.py`. Reuse a cache-aside helper:
   - **`_single`** for a single-object endpoint (like `getListing`/`getShop`).
   - **`_collection`** for any `{count, results}` list endpoint (it paginates the
     full set and records one aggregated `api_calls` row). On a miss, write the
     normalized rows using the returned `api_call_id`.
   - Follow the existing pattern: parse the result into a pydantic model and only
     insert normalized rows when `not hit`.
2. **Add storage** in `schema.sql` — a new table (or columns) with the standard
   `raw_json`, `fetched_at`, and `api_call_id` columns and a `(key, fetched_at)`
   index — plus a matching `insert_*` helper in `store.py`. If you want a
   "current state" view, add a `v_latest_*` view using the same
   `ROW_NUMBER() OVER (PARTITION BY <entity_id> ORDER BY fetched_at DESC, id DESC)`
   pattern.
3. **Add a model** in `models.py`, subclassing `_Base` so `extra="allow"` keeps
   any unanticipated fields.
4. (Optional) **Expose a CLI command** in `cli.py`, and **add tests** using
   `respx` mocks mirroring the existing ones.

If the endpoint returns downloadable media, route the URL through
`MediaDownloader.download(url, source_type=...)` and store the returned
`media_file_id` on your normalized row (as `reviews`, `listing_images`, and
`listing_videos` do).
