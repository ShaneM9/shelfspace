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
