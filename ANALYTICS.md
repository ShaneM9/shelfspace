# Collection analytics

## Open the dashboards

The home page links to **Stats for Nerds** and **Just for Fun**. Stats has direct links for Overview, Catalogue, Media, Ratings, Storage and Health. Each request loads the selected tab. Charts provide an accessible data table. Hidden platforms and formats still contribute to analytics. Just for Fun includes a collection slideshow, a browser for the five most represented release years, a recommendation picker and a community gallery.

## How Shelfspace counts

- A collection entry is one edition or copy. A unique title is one shared title record, identified by its database ID. The dashboards default to owned unique titles. Custom list memberships do not multiply totals.
- Release charts prefer a known release date's year and fall back to the stored release year. Growth uses collection addition timestamps of currently retained entries. A bulk import counts as additions in the import period. Purchase dates do not affect growth.
- Credit counts use Shelfspace's existing person and company IDs. A person contributes once per title and role in unique-title mode. Some providers supply only names and the current database can already have merged same-name people. Analytics preserves the identities it receives.
- Combined genre share uses the total number of genre assignments. An owned title can contribute to more than one genre. Existing generic and recognised physical formats are counted as physical, Digital as digital, and other/custom formats as unclassified. A title may have both physical and digital editions.
- Averages omit missing ratings. Ratings analytics use a ten-point scale. Personal ratings average rated copies per title before averaging across titles. Community comparisons use titles with both scores. Community Favourites requires five recorded votes and reports coverage.
- Shelfspace retains purchase and wishlist prices and their currencies. Spending analytics are hidden from the dashboards.
- Collection health covers only applicable entries. Optional fields can be missing. **View missing** opens paginated matching entries and links to the standard record modal.

## Actual and estimated storage

Actual storage is application-wide. The worker measures recognised SQLite files, artwork folders, caches, metadata catalogues, temporary files, logs and backups. A single-file packaged installation can report its executable separately. Source installations have no measured install footprint. Measurements use binary units (KiB, MiB, GiB, TiB) and count a file identity once, skip symlinks and junctions, and record the time of the scan. Measurements are cached for five minutes and can be refreshed explicitly.

The projection estimates playable video only, for owned unique titles. It calculates seconds × total bitrate in bits per second ÷ 8. The built-in profiles use 4, 8, 15 and 35 Mbps. Custom bitrate, runtime and episode assumptions, container extras, and reserved free space are configurable. Suggested usable capacity is estimated video bytes multiplied by the extras allowance, divided by the fraction of capacity available for use. The dashboard separates records with known metadata from those using assumptions and groups estimates by format where possible.

Movie runtime is counted once per title in unique mode. A complete-series record can use known series totals. Partial ownership uses explicit numbered seasons and known per-season episode counts. Unique-title mode unions overlapping season selections; copy mode counts copies separately. Unspecified ownership, specials and free-text selections are left unknown. With assumptions enabled, the configured episode count can estimate an unknown owned segment. It is never treated as proof that the whole series is owned. Game storage and gameplay duration are unavailable because the catalogue has no reliable sizes or completion times.

## Insights and achievements

The dashboards use local metadata and artwork. Just for Fun uses deterministic rules. Refresh rotates eligible fact cards and leaves the underlying statistics intact. Favourite years and decades report joint leaders. Hidden gems require at least four out of five and five to 100 community votes.

Collector personalities use recognised genre groups and require at least five owned titles with genre data. A dominant group must cover at least 35% of the sample and lead the runner-up by at least two titles and 10% of the sample. Mixed collections are classified as Eclectic.

Pick a Year samples up to eight distinct owned titles and includes each available media type in the All view. Try Again keeps up to eight recent recommendations out of subsequent picks when alternatives exist. Unplayed or Unwatched uses explicitly recorded progress.

Achievements include entry totals, media, genres, platform families, formats, release eras and collection management. Existing achievement IDs and recognition dates are preserved. Platform families use known local IGDB mappings. On first qualifying evaluation Shelfspace records its recognition date in existing application settings. Badges stay unlocked, while their current progress still reflects the collection. This date does not reconstruct an earlier unlock date.

## Implementation and limitations

`analytics.py` aggregates SQLite data and is shared across dashboards. `analytics_storage.py` contains the narrow projection inputs and independent filesystem cache. `analytics_fun.py` evaluates local rules and persists achievement recognition. `analytics_routes.py` exposes views, a scoped missing-metadata view, storage status/refresh, and the picker. The routes perform no provider requests. The shipped Chart.js bundle is local and all charts provide a text table. The dashboards recompute collection aggregates on request so edits and imports are reflected without restarting.

Supported rankings use local genres, franchises, and credits, plus existing TV network or production labels. There is no reliable cross-provider theme/keyword taxonomy or connected playback history. Combined country, network, and franchise strings are grouped as stored. Exact episode-level custom selections cannot be inferred. For unusually long growth timelines exceeding 50 years, plots show only months recorded in the catalogue.

Future connected-media adapters can return separate measured-storage and playback summaries alongside the current storage and projection services. No NAS or player is required for these dashboards.
