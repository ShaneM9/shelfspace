# Stage 5A completion report

> Historical report. See [current release instructions](RELEASING.md) and [Transfer compatibility](TRANSFER.md) for today’s version and schema policy.

## Architectural audit

| Area | Findings before Stage 5A |
| --- | --- |
| Application | Flask app factory and shared route blueprint, with Jinja templates, browser JavaScript, local Chart.js, SQLAlchemy and SQLite. Collection CRUD, artwork upload, search, settings, backup and analytics were already browser-based. No native file picker is required. |
| Desktop runtime | `launcher.py` opens the default browser, coordinates instances using a lock and readiness file, picks a loopback port and provides browser-initiated Exit. Windows adds a startup message box and PyInstaller executable metadata. `launch.vbs` and `setup.ps1` support the existing workflow. |
| Collection data | Alembic tracks revisions in `alembic_version`. The current branch already had revision `0006`, including stored progress. The collection database uses WAL and foreign keys. Cover, thumbnail, backdrop, screenshot, logo and list artwork files are hash-addressed relative to a profile. |
| Other profile data | SQLite also stores preferences, lists, metadata provenance and provider counters. The separate Libretro database is a rebuildable catalogue index. Profiles include temporary files, logs, backups and launcher state. OS Keyring holds optional provider secrets. |
| Integrations | TVmaze, Wikidata and Libretro can operate without credentials; IGDB and TMDB use optional credentials. LaunchBox is blocked. Downloads use provider-specific URL boundaries, timeouts and byte limits, and artwork is processed into local WebP files. |
| Packaging and tests | PyInstaller builds the Windows single-file desktop release. Existing pytest tests cover migrations, backups, metadata, collection workflows, analytics and retention. The Edge smoke test exercises the desktop launcher and app with isolated fixtures. The checkout had no GitHub Actions workflows. |
| Network assumptions | Routes assume a trusted local user. They include collection mutations, imports, maintenance, provider administration and desktop shutdown. Host validation, CSRF, request limits and CSP help protect the local HTTP interface. User authentication and authorization are absent. |

The baseline was taken at `43f3b77` with the existing tracked modifications and untracked Stage 5 files. A local recovery copy contains the original commit ID, binary-capable Git patches and the non-ignored file contents. The existing Collection Experience work was committed separately during this pass and remains intact.

## What changed

- `shelfspace/editions.py` defines typed edition profiles and capability states. The existing app factory selects the profile. Server read-only runtime details appear in About. The shared templates and backend gate Desktop Exit and credential editing consistently.
- `server.py` starts the same Flask app under Waitress with an explicit Server profile, independent data defaults and strict loopback binding. No browser launch or desktop shutdown callback is needed. `shelfspace/instance.py` holds the lock code now used by both launchers.
- `shelfspace/desktop_credentials.py` keeps existing Keyring behaviour in the Desktop build. Shared providers read server-supplied environment credentials in SE. Provider result handling, collection logic, UI and storage stay shared. Server settings omit local filesystem paths and interactive credential stores.
- `shelfspace/schema.py` guards startup upgrades and snapshots existing older databases through SQLite's online backup API. The existing Alembic transaction applies the forward migration. An unsupported schema is rejected before upgrade. No migration or media-specific table was added in Stage 5A.
- `build_server.py` assembles an extract-and-run Server ZIP. The requirements files split shared dependencies from Desktop Keyring. No new runtime dependencies were introduced. `.github/workflows/edition-validation.yml` validates the Windows Desktop build and an extracted Server target on Ubuntu. It has no publishing job.
- `tests/test_editions.py` covers edition restrictions, runtime configuration, database safety, backup interoperability and package contents. The existing browser suite can run against each distribution.

## Validation results

| Check | Local result |
| --- | --- |
| Baseline pytest | 34 passed before Stage 5A changes. |
| Current pytest | 40 passed with Python 3.11 on Windows. |
| Desktop from source | Full Edge smoke passed. |
| Windows Desktop executable | PyInstaller build succeeded. Full Edge smoke passed after copying the executable outside the checkout. |
| Server ZIP | Build succeeded. Full Edge smoke passed against the extracted ZIP, including adding and browsing games, films and TV, artwork, analytics, backup and restore. The second process was refused while the profile lock was held. |
| Collection portability | The existing ZIP backup round-tripped between disposable Desktop and Server profiles. Tests preserved IDs and verified artwork delivery. Earlier-revision restore coverage still passes. |
| Startup migration safety | An isolated `0005` profile migrated to `0006` with its preferences intact and a readable pre-migration snapshot. An injected DDL failure kept the prior schema and passed SQLite integrity checking. A synthetic newer revision was refused. |
| CI and production targets | CI configuration is included for subsequent GitHub runs. Ubuntu CI, production containers, NAS behaviour and live authenticated provider connections were outside local verification. |

Repeat the browser checks with Playwright and Edge installed, from the repository root with the development virtual environment active. Each run creates disposable data.

```powershell
python tests/browser_smoke.py

python -m PyInstaller --noconfirm Shelfspace.spec
$env:SHELFSPACE_SMOKE_PACKAGED = '1'
python tests/browser_smoke.py
Remove-Item Env:SHELFSPACE_SMOKE_PACKAGED

python build_server.py
$env:SHELFSPACE_SMOKE_SERVER_ZIP = (Get-Item dist/shelfspace-server-0.2.0-beta.1.zip).FullName
python tests/browser_smoke.py
Remove-Item Env:SHELFSPACE_SMOKE_SERVER_ZIP
```

For manual validation, use separate temporary profile directories. Launch Desktop and confirm its home blades, artwork, analytics and Exit. Launch SE at port 8766 and confirm the same collection functions, its About label and the absence of Exit. Confirm a wildcard bind is rejected. Export a sample ZIP from one edition and import it into a disposable profile of the other. Compare the titles, copies, lists, progress, preferences and artwork before returning to a real profile.

## Security boundaries and remaining risks

SE has no account or authorization layer. A local process with access to its HTTP listener can act as the collection owner. The launch target enforces loopback addresses, the app checks allowed Host values and same-origin mutations use CSRF. Payload limits, constrained artwork formats, confined file delivery and existing staged archive validation remain in place. SE keeps credentials out of browser forms and responses. Local administrative operations such as restore and orphan cleanup continue to act on the selected profile. The current upload maximum is appropriate only for trusted local backup and restore.

Before enabling network access, Stage 5C needs authenticated sessions, authorization for maintenance and data downloads, security review of proxy and origin handling, TLS deployment guidance, persistent session-secret management, per-operation quotas and abuse controls, and a review of logs and secret handling. The shared in-process write lock and SQLite profile lock assume one process per profile on persistent storage. Test filesystem permissions and restart behaviour on the NAS, and validate durable database and artwork recovery. Browser-facing endpoints should continue to operate on IDs and uploaded streams. Filesystem media actions need separate, explicitly configured roots.

## Proposed Shelfspace Transfer format

This section specifies a Stage 5B proposal. The current ZIP backup and its restore endpoint still use their existing format.

- Use a ZIP container with a `.shelfspace` extension. Place a required UTF-8 `manifest.json` at its root. Define format identifier `shelfspace-transfer`, integer format version `1`, UTC creation time, producer app version, producer edition, shared Alembic revision, and a list of content entries. Each entry supplies a normalised relative path, uncompressed byte size and SHA-256 of its exact bytes. Checksums detect corruption. They do not establish who created the archive.
- Include `collection.sqlite3` as a consistent SQLite online snapshot with no WAL sidecar. Include each referenced asset at `artwork/<role-directory>/<sha256>.webp`. Preserve title and copy IDs, metadata overrides and attribution, progress, lists, wishlists, custom platform and format data, and preferences classified as portable. Portable settings can live in the snapshot in format 1. Reset operational counters and normalise machine-dependent preferences in the staged snapshot according to an explicit allowlist. Preserve derived artwork when referenced so restored shelves work offline.
- Exclude credentials, session keys and tokens, local paths and mount configuration, application logs, caches, catalogue indexes, lock files, and existing backup archives. Treat stored provider enablement as a preference, and report missing credentials or machine-specific resources without clearing collection metadata. Redownload catalogue indexes when needed.
- Validate format and revision before opening the staged SQLite file. Reject duplicate and escaping paths, links, unexpected files, unsupported compression, oversized metadata, unbounded decompressed payloads and inconsistent hashes. Open imported databases in staging under least privilege, verify integrity, foreign keys, expected schema and valid artwork paths and hashes, and validate settings before accepting them. Reject newer or unknown schemas with a compatibility message. Upgrade supported older cores in staging using forward migrations, then recheck the upgraded database. Start with format version 1 and explicitly test each source revision promised by the importer.
- Import as a confirmed replacement transaction for an entire collection. Stage content on the target filesystem, create a verified pre-import backup, suspend writes and coordinate database and artwork activation under the profile lock. Use a durable recovery marker with idempotent rollback or resume after a failure or restart. Keep the old profile recoverable through activation and post-import checks. Verify available disk space for both copies. Preserve the shared identifiers during replacement. Archive merging and conflict resolution require a separate design.
- Future optional server-only content belongs in declared, versioned extension entries. Desktop can import compatible core data while explicitly reporting ignored extensions. Reject unknown required extensions. Server-to-Server imports only restore recognised, compatible extensions, with their own validation and rollback. Secrets and machine deployment configuration remain external in all directions.

## Stage 5B implementation sequence

1. Inventory settings and profile files against the proposed portability rules. Finalise the manifest, limits, minimum supported revision and compatibility decisions.
2. Build and test snapshot creation, manifest generation and archive validation independently of the UI. Reuse proven SQLite and artwork routines from the existing ZIP backup.
3. Implement staged replacement and durable recovery. Test malformed archives, unsupported revisions, disk errors, interrupted activation and failed recovery using disposable profiles.
4. Add export, import preview and confirmation, recovery messages, and cross-edition acceptance tests in all four directions. Keep legacy ZIP support until its migration path is documented and verified.

## Remaining Stage 5 roadmap

| Stage | Scope |
| --- | --- |
| 5B | Shelfspace Transfer, portable archives, migration and restore |
| 5C | Production web runtime, authentication, Docker, Compose, CI and GHCR publishing |
| 5D | Validate persistent application storage and collection migration on the UGREEN NASync DXP2800 GT running UGOS Pro |
| 5E | Connect to independently installed Jellyfin, synchronise its library and match collection entries |
| 5F | Integrated playback, progress synchronisation, track selection, subtitles and media analytics |
| 5G | TV-friendly browsing, controller navigation, remote playback and discovery |
