# Development status

Current release: **0.2.0-beta.1**. The [README roadmap](README.md#-beta-status-and-roadmap) lists proposed follow-up work.

## Metadata provider revision

The local-first collection, launcher, virtual shelves, artwork storage, wishlist and lists remain in place. Searches can use a preferred provider, pick an enabled provider or query all enabled providers. Existing collections migrate to schema revision `0005`. Metadata fields and artwork carry source provenance, with attribution in JSON and CSV exports and portable backups. Archives from schema `0004` are validated against that schema and upgraded in staging before restore.

| Provider | Status |
| --- | --- |
| TVmaze | Implemented and enabled by default for TV. Live search, details, poster listing and image download/decoding verified. |
| Wikidata | Implemented and enabled for all three media types. Live film search and structured details verified. Commons licensing and selection are covered by mocked tests. |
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
