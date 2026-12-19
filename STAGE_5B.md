# Stage 5B completion report

> Historical report. See [current release instructions](RELEASING.md) and [Transfer compatibility](TRANSFER.md) for today’s version and schema policy.

## Baseline and design

Work started on `feature/server-edition` at clean revision `4995f541549c40535355ce6834f566a5c4c2aaa3`. That commit is the recoverable pre-5B baseline. All 40 existing tests passed before changes. The audit confirmed a shared Flask and SQLite application, separate locked Desktop and SE profiles, Alembic through revision 0006, hash-addressed WebP artwork, legacy ZIP backup and restore, and separate OS Keyring or process-environment provider secrets.

Both editions now use the same [Shelfspace Transfer workflow](TRANSFER.md). Preparation and validation are separate from replacement. Validated previews and download tokens are bound to the browser session and expire after 30 minutes. An empty Home shelf links to Transfer. Settings links to the feature alongside the existing ZIP backup. Forms report the operation in progress and prevent repeat submissions. A prepared export is downloaded through a standard attachment response, so the browser does not buffer it in JavaScript.

## Archive format

Transfer version 1 is an ordinary single-disk ZIP without comments or ZIP64 extensions. Shelfspace exports stored entries. The importer also accepts bounded DEFLATE entries. `manifest.json` is required at the root, encoded as UTF-8. File names are lowercase ASCII and case-insensitive duplicates are invalid. The core manifest fields are:

| Field | Version 1 contract |
| --- | --- |
| `format` | Literal `shelfspace-transfer` |
| `version` | Integer `1` |
| `created_at` | UTC timestamp in `YYYY-MM-DDThh:mm:ssZ` |
| `source_version` | Shelfspace application version |
| `source_edition` | `desktop` or `server` |
| `schema` | Alembic revision `0004`, `0005` or `0006` |
| `entries` | List of `path`, uncompressed `size` in bytes and lowercase SHA-256 strings in `sha256` |
| `extensions` | Optional list of `id`, integer `version` and boolean `required` |

Exactly one `collection.sqlite3` is required. This is a consistent SQLite snapshot with portable preferences inside it. Each referenced asset is a WebP at `artwork/<role-directory>/<sha256>.webp`. The path, digest, recorded size and image dimensions must agree across the archive and database. The archive may contain bounded optional extension entries under `extensions/<id>/<name>.json`. No extensions are implemented in version 1. Unknown optional entries are checksum-verified as streams and reported in the preview. They are neither extracted nor applied. Unknown required extensions stop validation. A future implemented extension must define its own data and privacy rules. Checksums detect corruption and do not authenticate the sender.

Revision 0006 is the current export schema. Imports from 0004 or 0005 are compared with a locally generated reference schema, upgraded in staging using the existing Alembic lineage, and rechecked. Newer and unknown revisions are rejected before activation. There is no new migration. The stored ZIP export avoids recompressing WebP and makes the resource limits predictable. This chooses one of the representations proposed in Stage 5A without changing the manifest or portability goals.

## Portability inventory

| Classification | Treatment |
| --- | --- |
| Collection and identity | Preserve games, movies, TV, copy and title IDs, platform and format definitions, copies, TV ownership, wishlist entries, favourites, custom lists and memberships, purchases, ratings, notes, manually entered progress, metadata overrides and provider attribution. |
| Artwork | Preserve referenced covers, thumbnails, backdrops, screenshots, platform logos and list images. Unreferenced rows and files stay out of export. Artwork is usable offline immediately after replacement. Existing metadata retention rules still apply. |
| Portable settings | The allowlist covers startup, sorting, shelf and grid presentation, labels, indicators, motion, colour, currency, language, confirmations, title retention, artwork options and provider enablement, order and native artwork settings. Recognised achievement timestamps are portable. Other analytics are calculated again from the collection. |
| Machine-specific | Exclude undeclared settings, profile and mount paths, launcher state, process locks and deployment configuration. Keep public destinations in declared URL fields while dropping local and non-web URLs, embedded credentials, query strings and fragments. Recognised structured platform mappings, provider identifiers and attribution fields are retained. |
| Sensitive | Omit Keyring data, provider environment credentials, passwords, session secrets and undeclared secret fields. The exported snapshot is compacted after sanitisation to remove stale SQLite pages. Archive contents are not encrypted. User-authored free text survives, including anything a user deliberately pasted into notes. |
| Rebuildable and operational | Exclude the Libretro catalogue database, provider usage counters, caches, temporary files, logs, WAL sidecars and other backups. Keep provider enablement and preference order while requiring destination credentials or indexes where applicable. |

## Activation and recovery

The request gate coordinates export, validation, replacement and legacy restore with other application requests. Normal requests still run concurrently during ordinary use. Launchers retain the profile instance lock. Offline administrative commands should run with the application stopped. A live launcher also prevents a second app factory from starting recovery or migration against the profile.

1. Export takes an online SQLite snapshot, sanitises it in staging, verifies required artwork, and writes and verifies the archive. The source database remains untouched.
2. Preview extracts only declared core files into a controlled directory, verifies checksums, compares SQLite schema objects with a trusted reference, checks values and integrity, migrates an older database in staging and verifies the artwork. The browser receives counts and an opaque preview token.
3. Confirmed activation rechecks the exact staged database, artwork and available space. It creates and verifies a full legacy recovery ZIP and writes a durable copy of the previous database. It records the backup name and digest in `transfer-pending.json`.
4. Verified artwork is installed atomically by digest. Existing artwork is never overwritten or removed during replacement. SQLite's online backup API then replaces the live database transactionally, after checked-out app database connections are released. It uses SQLite's normal WAL recovery and runs integrity and reference checks afterward. The durable marker is cleared only after that succeeds. The app resets provider and storage-analysis caches.
5. A failed activation rolls back while requests remain excluded. If recovery cannot finish, the application stops serving profile requests and prompts for a restart. Startup handles an interrupted marker before loading the database or running migrations. Recovery can retry using the verified ZIP if the standalone rollback snapshot is unavailable. A crash after the marker is cleared keeps the replacement. Unreferenced artwork left after interruption can be removed through the existing maintenance action. Keep the pre-Transfer ZIP until the replacement has been checked.

On POSIX systems the application flushes files and affected directories for durable renames. On Windows it uses write-through moves. Process termination was tested locally. Sudden power loss and NAS filesystem durability have not been tested.

## Limits and security

| Resource | Limit |
| --- | --- |
| Transfer archive and upload | 768 MiB archive. The upload endpoint allows an additional 1 MiB for multipart overhead. Existing limits for unrelated requests are unchanged. |
| ZIP contents | 2 GiB expanded, 20,000 members, 8 MiB central directory and 4 MiB manifest. Plain stored entries or DEFLATE only. Entries larger than 1 MiB may not expand more than 250 times. |
| SQLite | 512 MiB collection snapshot, bounded statement inspection and normalisation, 16 MiB SQLite value/row length limit in staging. |
| Artwork and extensions | Up to 20 MiB per image, at most 1,600 pixels per side and 4 billion decoded pixels across the collection. Optional extension entries are limited to 1 MiB each. |
| Temporary resources | One pending import and one prepared export per process. Staging and archive verification use streaming reads and keep temporary files on the profile volume. Checks reserve working space before upload parsing, extraction and activation. Cancelled, failed and completed imports are cleared. Expired drafts are reclaimed on later Transfer operations or restart. |

Archive processing rejects unsafe and undeclared paths, ZIP links, duplicate names, unexpected database objects, malformed values and invalid hashes. SQLite inspection is read-only with trusted schema disabled. The staged DB must match locally generated schema SQL before being migrated or changed. Confirmed imports require an explicit checkbox and existing CSRF protection. SE keeps its Stage 5A loopback and Host checks. This is the trust model for the preview. An upstream WSGI server may buffer an upload before the application sees it.

## Files and verification

- `transfer_archive.py`, `transfer_data.py` and `snapshots.py` implement the format, staging, sanitisation and shared SQLite backup operation.
- `transfer_activation.py` and `profile_access.py` coordinate replacement and durable recovery. Application factory, launchers and legacy backup code share that profile lifecycle.
- `transfer_routes.py`, shared templates and `app.js` provide the settings workflow. Desktop and Server builds include it with no new dependencies.
- `tests/test_transfer.py` and the browser smoke suite cover cross-edition transfer, sanitisation, corruption and recovery. CI now includes Transfer tests in the Linux server validation job. The user guide, edition guide, database notes and README describe supported use.

| Verification | Result |
| --- | --- |
| Windows pytest | 65 passed, including all four edition directions, both older supported revisions, legacy archive restore, corruption and checksum handling, unsafe ZIP paths and links, malformed DBs, expiry, missing artwork, resource failures, competing requests and rollback. |
| Windows browser and packages | Full Edge smoke from Desktop source, the built Windows executable and the extracted Server archive. It exercised export, browser download, upload, preview, cancellation, explicit replacement and existing ZIP restore. |
| Process interruption | Subprocess termination after verified backup, marker, artwork, database replacement and commit. Restart retained or restored the correct collection at each point. |
| Larger fixture | 10,000 titles and 160 covers generated a 17.9 MiB archive. Local Windows timings were approximately 2.2 seconds for export, 2.3 seconds for preview and 1.0 second for activation. The benchmark process peaked at 144 MiB of working set, including pytest and its in-memory HTTP client. These are synthetic fixture measurements on one machine. |
| Linux and NAS | Linux CI is configured but has not run in this workspace. No NAS deployment, filesystem power-loss check or production network validation was performed. |

For manual acceptance, start Desktop and SE with separate disposable profiles. Create a title in each media category, add artwork, progress and a list, and export from Desktop. Transfer into SE, verify the preview before confirmation, cancel once, then revalidate and import. Check the source collection is still present and the previous destination has a verified ZIP. Repeat in the other direction and between same-edition profiles. Shut down the source provider network and check local artwork, lists and analytics. In addition, run the updated `tests/browser_smoke.py` against the Windows executable and extracted SE archive using the [Stage 5A test settings](STAGE_5A.md#validation-results).

## Stage 5C sequence

1. Introduce authenticated sessions and explicit admin permission for Transfer, backup, restore and maintenance. Define archive ownership before supporting multiple accounts.
2. Define proxy and trusted-origin settings, TLS expectations, persistent session secrets, upload timeouts, quotas, and request and archive abuse limits. Restrict who can download prepared archives. Review retention and secure deletion of temporary and recovery files.
3. Establish the production process model, persistent volume layout and service restart behaviour. Keep one writer per profile and verify SQLite and filesystem locking, rollback durability and storage requirements in the deployment environment.
4. Add Docker and Compose, expand Linux and browser CI, and validate an upgraded test profile in the container. Set up release publishing separately after validation.

Stage 5B makes no remote changes. Containerisation, network deployment, accounts, NAS setup and media integrations remain outside this pass.
