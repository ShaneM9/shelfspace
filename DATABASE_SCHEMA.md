# Database schema

Shelfspace uses SQLite with foreign keys, WAL mode and a five-second busy timeout. Alembic applies migrations at application startup. User data is written to the per-user data directory.

| Tables | Purpose |
| --- | --- |
| `media_titles`, `game_details`, `movie_details`, `tv_details` | Shared title metadata and one-to-one type-specific records |
| `collection_items`, `television_ownership` | Separately owned or desired copies, copy attributes, ratings, progress and TV ownership scope |
| `tv_seasons` | Per-copy season numbers, episode counts, watch status and optional provider episode details |
| `tv_season_edits` | Local season posters and individual episode names, summaries and images |
| `tv_season_artwork` | Provider image links to stored WebP assets by copy, season and episode |
| `platforms`, `formats` | Seeded and custom browse and display preferences, case ratios, provider mappings and logo references |
| `collection_categories`, `item_categories` | User-ordered Sports & Events or Artists and their many-to-many copy assignments |
| `genres`, `media_genres` | Shared genre names and title associations |
| `people`, `media_credits`, `companies`, `media_companies` | Role and order for normalised credits, with display text stored in the type-specific detail records |
| `external_metadata`, `metadata_overrides`, `provider_fields` | Unique provider identity, user edits, field-level source and optional cache expiry |
| `artwork_assets`, `title_artwork` | Content-addressed WebP files, image attribution and gallery associations |
| `custom_lists`, `custom_list_items` | Mixed-media lists, ordering, independent artwork references and membership timestamps |
| `app_settings`, `provider_usage` | Preferences and aggregate request counts |

Copy-level ratings use a five-point scale. Community ratings keep their original scale and count. Monetary inputs are stored as integer minor units plus a three-letter currency code. The application currently converts currency amounts using two decimal places.

Title identifiers link to any number of edition records. Duplicate copies are allowed after a warning. Deleting an edition cascades to its membership and TV ownership records. Unreferenced titles can be cleared in **Storage and maintenance**. Deleting a list cascades to its membership records. Artwork deletion checks references from titles, copies, list covers and platform logos before removing a file.

Cover and thumbnail references are independent at title and edition level, and lists may reference an existing cover directly. Gallery links provide backdrop and screenshot roles. WebP MIME type is implicit in the processed image format. Artwork paths are relative to the data directory. Role and SHA-256 digest determine an asset's identity.

## Revisions

- `0001` creates the collection schema and lookup indexes.
- `0002` seeds the default platforms and formats.
- `0003` creates normalised credit and company relationships and backfills existing detail records.
- `0004` adds a user-entered fallback title and per-field provider retention tracking.
- `0005` adds provider identity and source URLs to field provenance, external identifier data, and image attribution.

- `0006` adds optional copy-level progress fields and normalises selected game and television progress statuses.
- `0007` adds `tv_seasons` keyed by collection item and season number. Existing TV ownership selections and series metadata remain intact. TV and game details gain optional age classifications. The nullable `watch_position_seconds` and `watch_duration_seconds` columns on `collection_items` are reserved for playback. Changing manual progress leaves both untouched.
- `0008` adds `tv_season_edits` for local edits keyed by collection item, season and episode. Episode zero identifies the season poster. Provider expiry leaves these edits intact.
- `0009` adds `tv_season_artwork` without changing any existing seasons or edits. Episode zero is a poster. Other rows are stills. Links are removed with their season or expired artwork. Browsing reads only local assets, with uploads taking priority.

- `0011` adds a singleton `jellyfin_config`, an indexed `jellyfin_media` snapshot and `jellyfin_matches` keyed by copy with a cascading foreign key and state index. Each match holds a map of recording IDs to match methods, exclusions, suggestions and compact coverage. All three tables belong to one server and user and are cleared before changing identity. Tokens live outside SQLite. Portable archives carry empty tables.

- `0010` adds category and membership tables, a reverse lookup index and a nullable `custom_lists.origin_kind`. No existing rows are rewritten. Category IDs are never reused. Name keys collapse whitespace and use NFKC normalisation and Unicode case folding within each collection. Deleting either endpoint cascades to its links only. The origin keeps a newly created, empty list in its section. All custom lists can still mix collections.

`media_titles.media_type` now accepts `sports` and `music`. The current video metadata adapters reuse `movie_details` for shared fields and `tv_details` for series-only extras. The physical format remains on each copy. For the two new collections, `external_metadata.media_type` uses a scoped key such as `music:tv` or `sports:movie`. The existing provider, ID and type uniqueness constraint continues to distinguish movie and TV catalogues. Previous keys stay unchanged.

Libretro platform data and conditional request validators live in a separate `libretro-catalogue.sqlite3` file. A platform refresh replaces only its index rows after parse validation. It does not write to the collection database.

Use `python -m flask --app shelfspace db check` to compare models against the migrated database. Backups use SQLite's online backup operation. Restore validates against the installed schema before applying a snapshot.


## Edition compatibility

Both editions use the same Alembic lineage and shared core tables. Stage 5A adds no schema revision. Startup checks the installed revision before upgrading and rejects newer, unknown and unversioned populated databases. A known older collection gets a SQLite online snapshot under `backups/pre-migration-*.sqlite3` before the forward migration runs in the existing explicit transaction. These snapshots contain the database only. Keep artwork alongside the profile and use the existing ZIP backup for complete recovery. Restore a snapshot only with the application stopped and a compatible runtime. Keep a separate copy of the current profile before recovery.

Title, copy, list and artwork IDs are preserved in a database snapshot. They are stable within that collection. A future merge between collections would need an explicit identity mapping because IDs are local to each database. Assets use content hashes and relative paths. OS credentials, process environment, logs, SQLite WAL sidecars, process locks, temporary data and downloadable Libretro indexes are separate from the portable collection. Settings are stored with the collection today, including provider enablement and order. Provider enablement can be restored, but a provider still needs credentials or its local index on the target.

Future edition-exclusive data should use server-owned storage keyed by shared IDs, with an independent schema and explicit lifecycle rules. Keep the core schema independently usable and avoid server migrations that require Desktop to understand server data. See the [Stage 5A Transfer proposal](STAGE_5A.md#proposed-shelfspace-transfer-format) for import, rollback and extension rules.

Stage 5B adds no migration. [Shelfspace Transfer](TRANSFER.md) validates a staged database against the expected revision before applying forward migrations there. Confirmed activation uses SQLite's online backup API to replace the destination database after verified, hash-addressed artwork is in place. A durable marker and verified local recovery ZIP protect interrupted activation.

Stage 5C adds no collection migration. The production owner account, signing key, rate-limit state and session hashes live in a separate `security.sqlite3` file within the persistent profile. Transfer and legacy ZIP restore only operate on the collection and artwork. A complete Server Edition backup must include both databases with the application stopped.
