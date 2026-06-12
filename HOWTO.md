# Etsy Research Tool — A Friendly Guide

This tool helps you do market research on Etsy. You hand it a search phrase
(like the ones a buyer would type), and it collects the listings your
competitors have published, plus their reviews, photos, and videos. Everything
is saved to a file on **your own computer** so you can study it, compare it over
time, and build up a private research library.

You do **not** need to be a programmer to use this. Most of the time you'll run
one short command, then open the saved data file in a friendly database viewer
and read it. This guide walks you through both.

---

## 1. One-time setup

### a. Get your Etsy API keys

The tool talks to Etsy on your behalf, and Etsy requires you to register a free
"app" to get a key.

1. Go to **https://www.etsy.com/developers/register** and register an app.
2. Etsy gives you two strings: a **keystring** and a **shared secret**.

### b. Create your `.env` file

In the project folder there is a file called `.env.example`. Make a copy of it
named `.env` (the leading dot matters). Open your new `.env` in any text editor
and paste your two keys in:

```bash
ETSY_KEYSTRING=your_keystring_here
ETSY_SHARED_SECRET=your_shared_secret_here
```

> Keep `.env` private — it holds your personal keys. Never share it or post it
> online.

### c. (Optional) Choose where your data lives

The same `.env` file controls where things are stored. You can leave these at
their defaults:

| Setting | What it controls | Default |
| --- | --- | --- |
| `ETSY_DB_PATH` | The database file (your research library) | `data/etsy_research.sqlite` |
| `ETSY_MEDIA_DIR` | The folder where downloaded images/videos are saved | `media` |
| `ETSY_DEFAULT_MAX_AGE` | How long cached results stay "fresh," in seconds | `86400` (24 hours) |

The database and all media live **locally on your machine** — nothing is sent
to any third party except Etsy itself.

---

## 2. Running the tool (the easy way)

You run commands by typing `uv run etsy-research` followed by what you want.
Here are the three commands you'll use.

### Search for listings

```bash
uv run etsy-research search "carpenter funny dad shirts"
```

This searches Etsy's active listings for that phrase and stores the whole result
set in your database. It prints the first 20 matches so you get a quick look;
the rest are saved too.

Options you can add:

| Option | Meaning |
| --- | --- |
| `--max-age <seconds>` | How fresh the cached copy must be. `--max-age 0` forces a brand-new pull from Etsy. |
| `--limit <number>` | Cap how many results to collect (otherwise it gathers them all). |
| `--sort-on <field>` | Order results by `created`, `price`, or `score`. |

Example:

```bash
uv run etsy-research search "nurse life shirt" --max-age 0 --limit 50
```

### Enrich a single listing (get its reviews, images, and videos)

A plain search only stores the listings themselves. When you find one worth
studying closely, "enrich" it to also pull its reviews, photos, and videos:

```bash
uv run etsy-research enrich 1234567890
```

(`1234567890` is the listing's ID, which you'll see in your search results.)

Options:

| Option | Meaning |
| --- | --- |
| `--max-age <seconds>` | Same cache-freshness control as above (`0` forces a refetch). |
| `--no-download` | Record the image/video info but **don't** download the actual files. |

### Just the reviews for a listing

If you only want the reviews (not images/videos):

```bash
uv run etsy-research reviews 1234567890
```

Options:

| Option | Meaning |
| --- | --- |
| `--max-age <seconds>` | Cache-freshness control (`0` forces a refetch). |
| `--download-images` | Also download review photos (off by default). |

---

## 3. The cache: why repeating yourself is free

This is the most important idea in the whole tool, so here it is in plain words.

**Every query checks your local database first.** If you've run the *same*
search (or fetched the same listing) recently — within the `max_age` window —
the tool just hands you the saved copy instantly. **No call to Etsy happens at
all.** Only if there's no recent copy does it actually reach out to Etsy, save
everything, and then give you the result.

- The default freshness window is **24 hours** (`ETSY_DEFAULT_MAX_AGE`, 86400
  seconds). You can change it per command with `--max-age`.
- `--max-age 0` means "ignore the cache, get me a fresh pull from Etsy right now."

**Why this matters:** Etsy limits how often anyone can talk to its API — roughly
**10 requests per second** and about **10,000 requests per day** per app. The
cache means you can re-run the same search over and over while you're exploring,
tweaking, and learning, without burning through that daily budget. Iterating is
cheap.

---

## 4. Your data is a growing history (nothing is ever deleted)

The database is **append-only**. The tool *never* overwrites or deletes
anything. Every time you re-run a search or re-fetch a listing, it adds a **new
dated snapshot** alongside the old ones.

Why you'll love this: over weeks and months you naturally build a timeline. You
can ask questions like *"how has my ranking for this long-tail phrase changed
over the last six months?"* or *"did this competitor's favorite-count climb
after the holidays?"* — because every past observation is still sitting there,
stamped with the moment it was captured.

To make this easy, the database gives you two ways to look at things:

- **"Current state" views** (names starting with `v_latest_`) — show only the
  newest observation of each item. Use these when you just want *what's true
  now*.
- **Raw history tables** (the `*_snapshots` tables and `api_calls`) — keep
  *every* observation, forever. Use these when you want to compare across time.

A note on cost control: searching is deliberately **shallow** by default — it
stores listings only. Reviews, images, and videos are gathered *separately* (via
`enrich` or the review/image commands) so you don't accidentally spend your
daily Etsy budget pulling heavy media for thousands of listings at once.

> **One honest caveat:** Etsy's API returns at most **one image per review**, so
> even when you download review images you'll get a single photo per review,
> never a full gallery.

---

## 5. Using the tool from Python (optional)

If you'd rather script things, the same features are available in Python:

```python
from etsy_research import EtsyResearchClient

with EtsyResearchClient.from_env() as c:
    listings = c.search("carpenter funny dad shirts")
```

`from_env()` reads your `.env` automatically, and the `with` block makes sure
everything closes cleanly when you're done.

The main methods you can call on the client:

| Method | What it does |
| --- | --- |
| `search(keywords)` | Keyword-search active listings and store the full result set. |
| `get_listing(listing_id)` | Fetch one listing by its ID. |
| `get_listings(listing_ids)` | Fetch up to 100 listings at once by ID. |
| `get_listing_reviews(listing_id)` | Fetch all reviews for a listing. |
| `get_shop_reviews(shop_id)` | Fetch all reviews for a whole shop. |
| `get_listing_images(listing_id)` | Fetch (and optionally download) a listing's images. |
| `get_listing_videos(listing_id)` | Fetch (and optionally download) a listing's videos. |
| `get_shop(shop_id)` | Fetch a shop's profile. |
| `enrich_listing(listing_id)` | One call that grabs the listing plus its reviews, images, and videos. |

Every one of these accepts `max_age=` (in seconds) so you can control the cache
exactly as on the command line — `max_age=0` forces a fresh pull.

---

## 6. Reading the data with SQL

Your research library is a single file (by default `data/etsy_research.sqlite`).
You don't need the tool to read it — you can open it in any SQL browser and poke
around. Two easy options:

- **DB Browser for SQLite** — a free, point-and-click app
  (https://sqlitebrowser.org). Open the `.sqlite` file, click the "Execute SQL"
  tab, paste a query, and run it.
- **The `sqlite3` command line** — if you prefer the terminal:

  ```bash
  sqlite3 data/etsy_research.sqlite
  ```

Below are copy-and-paste queries for common questions. They use the real table
and column names, so they'll just work.

> **Reminder about the two layers:** the `v_latest_*` views give you the
> *current* state of each thing, while the raw `*_snapshots` tables (and the
> `api_calls` ledger) hold the *full history*. For power users, the
> `api_calls.response_json` column holds the complete, unmodified Etsy response
> for every call ever made.

> **About timestamps:** the `fetched_at` column (and other `*_timestamp`
> columns) are stored as **Unix epoch seconds** — a big number, not a readable
> date. Wrap them in `datetime(fetched_at,'unixepoch')` to see a normal
> date/time.

### 1. Every search I've ever run

```sql
SELECT id,
       keywords,
       result_count,
       datetime(fetched_at, 'unixepoch') AS searched_at
FROM searches
ORDER BY fetched_at DESC;
```

### 2. The listings from my most recent search for a phrase

This joins your searches to their result lists and then to each listing's
current details. Change the phrase in the `WHERE` line.

```sql
SELECT sr.position,
       l.title,
       l.price_amount * 1.0 / l.price_divisor AS price,
       l.currency_code,
       l.num_favorers,
       l.url
FROM searches      s
JOIN search_results sr ON sr.search_id = s.id
JOIN v_latest_listing l ON l.listing_id = sr.listing_id
WHERE s.keywords = 'carpenter funny dad shirts'
ORDER BY s.fetched_at DESC, sr.position ASC;
```

### 3. The full text of all reviews for a listing

```sql
SELECT rating,
       review_text,
       language,
       datetime(create_timestamp, 'unixepoch') AS written_at
FROM reviews
WHERE listing_id = 1234567890
ORDER BY create_timestamp DESC;
```

### 4. The search results for a phrase from about six months ago

`fetched_at` is Unix epoch seconds, so we filter on a range of those numbers.
The `datetime(... , 'unixepoch')` helpers below let you read and bound the dates
in plain calendar terms.

```sql
SELECT id,
       keywords,
       result_count,
       datetime(fetched_at, 'unixepoch') AS searched_at
FROM searches
WHERE keywords = 'carpenter funny dad shirts'
  AND fetched_at >= strftime('%s', '2025-11-01')
  AND fetched_at <  strftime('%s', '2025-12-31')
ORDER BY fetched_at;
```

(Adjust the two dates to the window you care about. `strftime('%s', ...)`
converts a calendar date into the epoch seconds stored in `fetched_at`.)

### 5. Top listings by popularity (favorites) for a phrase

```sql
SELECT l.title,
       l.num_favorers,
       l.price_amount * 1.0 / l.price_divisor AS price,
       l.url
FROM searches      s
JOIN search_results sr ON sr.search_id = s.id
JOIN v_latest_listing l ON l.listing_id = sr.listing_id
WHERE s.keywords = 'carpenter funny dad shirts'
ORDER BY l.num_favorers DESC
LIMIT 25;
```

### 6. Where the downloaded image/video files are on disk

```sql
SELECT source_type,
       local_path,
       content_type,
       bytes,
       datetime(downloaded_at, 'unixepoch') AS downloaded_at
FROM media_files
ORDER BY downloaded_at DESC;
```

The `local_path` column is the exact location of each saved file on your
computer (they live under your `ETSY_MEDIA_DIR`, `media` by default).

### 7. How much history I've collected per listing

Each row in `listing_snapshots` is one moment you observed a listing. Counting
them shows how deep your timeline goes.

```sql
SELECT listing_id,
       COUNT(*) AS snapshot_count,
       datetime(MIN(fetched_at), 'unixepoch') AS first_seen,
       datetime(MAX(fetched_at), 'unixepoch') AS last_seen
FROM listing_snapshots
GROUP BY listing_id
ORDER BY snapshot_count DESC;
```

### 8. Track how one listing's price and favorites changed over time

Because nothing is deleted, you can watch a single listing evolve:

```sql
SELECT datetime(fetched_at, 'unixepoch') AS observed_at,
       price_amount * 1.0 / price_divisor AS price,
       currency_code,
       num_favorers
FROM listing_snapshots
WHERE listing_id = 1234567890
ORDER BY fetched_at;
```

---

## Quick reference

- **Run a search:** `uv run etsy-research search "your phrase"`
- **Get reviews/photos for a winner:** `uv run etsy-research enrich <listing_id>`
- **Force fresh data:** add `--max-age 0`
- **Read your data:** open `data/etsy_research.sqlite` in DB Browser for SQLite
- **Current state:** the `v_latest_*` views — **Full history:** the
  `*_snapshots` tables and `api_calls`

Happy researching!
