# Development status

The shared product version is defined in [version.py](shelfspace/version.py). The [README roadmap](README.md#-beta-status-and-roadmap) lists proposed follow-up work.

## Stage 6A

Optional [Jellyfin discovery](JELLYFIN.md) uses schema `0011` in both editions. Availability and matching are local. Playback and watch-state sync remain outside this stage.

## Metadata provider revision

The local-first collection, launcher, virtual shelves, artwork storage, wishlist and lists remain in place. Searches can use a preferred provider, pick an enabled provider or query all enabled providers. Provider metadata was introduced in schema `0005`. The Stage 5F schema is `0010`. Sports and Music share the existing movie and TV provider orders and support user-defined categories. Metadata fields and artwork carry source provenance, with attribution in JSON and CSV exports and portable backups. Archives from schema `0004` are validated against that schema and upgraded in staging before restore.

| Provider | Status |
| --- | --- |
| TVmaze | Implemented and enabled by default for TV. Live search, details, poster listing and image download/decoding verified. |
| Wikidata | Implemented and enabled for game, movie and TV catalogues. Live film search and structured details verified. Commons licensing and selection are covered by mocked tests. |
| Libretro | Implemented for regional title metadata on supported retro platforms. Live NES catalogue download, local search and refresh verified. The separate cache supports conditional requests. Artwork is unavailable pending documented license and hosting permission. |
| LaunchBox | Disabled pending permission. The provider is listed with its status and makes no requests. The archive workflow is pending permission. |
| IGDB and TMDB | Retained as opt-in providers with personal Keyring credentials. The test suite uses mocked responses. |

## Design and constraints

- Preferred and all-provider searches run in a deterministic order, with bounded requests and results. Provider duplicates are removed within each search. Results from different providers remain distinct.
- New fields are imported only when supplied. On an existing title, user-edited fields are unchecked in the review by default and require explicit selection to replace.
- The artwork picker can search a different provider without changing title metadata. A selected cover is applied to the copy. Selected screenshots and backdrops join the title's gallery. Files are validated and processed locally.
- TVmaze and Libretro licensed data exports carry their provider license, source, and modification notice. Individually licensed Commons artwork carries source, creator and license per asset. Backups are for local portability. The Libretro index is downloaded separately after restore if needed.
- Libretro uses a user-initiated platform catalogue refresh. It has no periodic background refresh. The index includes only fields available in the selected source DAT. Its platform list is intentionally narrower than Shelfspace's full list of platforms.
- Wikidata resolves direct instances and immediate subclasses with bounded queries. A search can miss sparsely classified titles, and Commons images require a supported license with available attribution.
- The Windows build produces a single executable that can be copied to another folder. Live authenticated requests require personal credentials. Installer signing and testing on other Windows machines remain outstanding.

## Verification

All 17 pytest tests pass. The automated suite covers collection and migration regressions, provider configuration defaults and priority, deduplication and fallback, explicit selection, independent artwork, licensing and provenance, offline catalogue search and refresh, metadata overrides, title expiry, and restore of current and previous-schema backups. Browser smoke tests use isolated data and mocked provider results. See the test commands in [README.md](README.md).

## Collection Analytics and Insights

Stats for Nerds has six direct-linked tabs covering overview, catalogue, media, ratings, storage and health. It uses existing SQLite data and local Chart.js with accessible data tables. Storage scans run in a background worker with a five-minute cache. Health remediation is paginated and opens the standard record modal.

Just for Fun includes artwork-led collection summaries, genre-based personalities, a slideshow, Pick a Year, expanded recommendations, top-five rankings, Community Favourites and achievement groups. Achievement IDs and recognition timestamps from the first pass are preserved in existing settings. No migration was required.

The reference images are ignored by Git and excluded from PyInstaller packaging. [ANALYTICS.md](ANALYTICS.md) describes counting, projections, scoring and current data limitations.

Synthetic tests exercise empty, incomplete, 1,000-entry and 10,000-entry collections. A local 10,000-entry check loaded Overview in about 0.16 seconds and Just for Fun in about 0.30 seconds. These timings measure server responses on one machine. Edge smoke coverage includes the analytics tabs, year sampling and title modals, slideshow keyboard navigation, reduced-motion settings, and viewport widths from 390 to 3,840 pixels.

## Stage 5 · The Collection Experience

Title details still use the shared item route from shelves, search, analytics, and remediation. The modal reserves five rendered lines for the overview and shows Read More only when it overflows. It uses the first local backdrop or a softly cropped cover. Personal details can be saved in place, while ownership, provenance, and artwork retain their existing controls.

Migration 0006 adds nullable consumption fields to the collection entry and maps game In progress to Playing and series Watched to Completed. It preserves other stored status values and leaves historical percentages and dates unset. Personal progress currently belongs to a collection entry. The percentage and its source are separate from status and ownership. Changing status preserves manually entered percentage and dates. Clear the percentage explicitly to reset it. The last update is recorded on actual progress changes. There is no per-watch history. Backups from schemas 0004 and 0005 remain restorable.

Home shows owned entries with active statuses, ordered by the most recent progress update and then date added. Cover indicators and the blade artwork mode are configurable in General and Appearance. Blade collages select local thumbnails or covers deterministically, preferring favourites, personal ratings, community ratings, and recency. Wishlist artwork is sourced from wishlist entries. My Lists uses locally stored list covers. Analytics keeps its existing counting rules and the recommendation picker can show known manual percentages.

Collection browsers load 48 records initially and append fragments as the bottom sentinel approaches. The same server query handles sorting, filters, grouping, platform visibility, and subsequent batches. Loaded IDs are deduplicated client-side. A failed load leaves previous cards in place and exposes Retry. The platform jump can open a specific system without scanning intervening shelves. Closing a modal keeps the current shelf and scroll position. A saved edit refreshes the visible collection around an item anchor with a bounded window for deep restores. Large windows can discard earlier already-rendered rows after an edit or a history restore. Back-forward cache restores the live page when available.

Later playback support can supply a measured source alongside manual progress while keeping media availability separate from ownership. A profile layer can move consumption state to a profile and collection-entry association. Structured TV ownership and episode progress can be introduced separately from the current manually entered series-level progress.

Validation used isolated SQLite profiles and local mock artwork. All 34 pytest tests passed, including migration, backup restoration from both earlier schemas, persisted progress after restart, and bounded shelf batches for 1,000, 5,000, and 10,000 entries. In the final 10,000-entry run, the first response took about 0.10 seconds and the next response took about 0.09 seconds on this machine. Edge smoke tests passed from source and a standalone Windows executable. Browser checks covered failed-load retry, duplicate prevention, modal navigation and scroll restoration, overview expansion, and narrow and desktop viewports. Rendered bright and dark test backdrops were reviewed.

## Stage 5A edition separation

See the [Stage 5A completion report](STAGE_5A.md) and [Server Edition guide](SERVER_EDITION.md) for the loopback browser preview, the existing Desktop distribution and the proposed Shelfspace Transfer format.

## Stage 5B Shelfspace Transfer

[Transfer](TRANSFER.md) exports a sanitised collection archive and stages imports with a compatibility preview, explicit replacement confirmation and crash recovery. Legacy ZIP backups remain supported. See the [Stage 5B report](STAGE_5B.md) for validation and remaining deployment work.

## Stage 5C Server Edition containerisation

[Server Edition](SERVER_EDITION.md) has an authenticated, non-root Linux AMD64 Docker target and local provisioning, recovery and update procedures. See the [Stage 5C report](STAGE_5C.md) for validation and the remaining NAS deployment work.

## Stage 5D release engineering

[One product tag](RELEASING.md) drives the Windows executable, deployment ZIP and GHCR image. [Update management](STAGE_5C_1.md) retains edition-specific safeguards. The [container assessment](SECURITY_ASSESSMENT.md) records scan limitations. The [NAS rehearsal](STAGE_5D_RUNBOOK.md) is Stage 5E and requires separate approval.

Playback is outside this release. Server currently has a single owner and collection-level progress. Any future per-user access must define identities and authorisation separately. Provider availability must remain optional, with no impact on basic collection management or portability.
