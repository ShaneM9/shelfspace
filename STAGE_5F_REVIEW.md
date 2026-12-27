# Shelfspace — Stage 5F — Collection Expansion and UI Refinement

**Review gate · 20 December 2026 · Unreleased**

## 1. Executive summary

Sports and Music are independent collections in the shared Desktop and Server application. A TV search result can be stored in Music, categorised under several artists, wishlisted, moved to owned, refreshed and transferred without changing its collection. A Sports release can appear under multiple events without duplicating the item.

The working tree was clean at the start. Local `main`, the local `origin/main` tracking reference and `v0.2.0-beta.1` all resolved to `b5b1ce7a588d92817454005551586f5d40a7cd35`. Git rejected the requested initial slash, so the local branch is `feature/music-and-sports`. No remote operation, commit, merge, tag, publication or live profile change was made. The product version remains `0.2.0-beta.1`. Keep the review builds away from real profiles because they already apply the new migration.

## 2. Existing implementation findings

- The Gaming landing page already combined a recommendation, genre discovery, an active strip and horizontal console tiles. The shared artwork macro handled one, two and several images. Its previous data path ran a cover query per console.
- Sports and Music had navigation, icons, colours and placeholder pages. Add, discovery, favourites, search, dashboard labels, export validation and Transfer assumed three media types.
- A title owns shared metadata and provider links. Each copy owns format, artwork overrides, progress, wishlist state and list membership. Gaming's consoles are predefined platforms. Custom lists already support mixed media.
- Provider search, details and refresh originally passed one type to both Shelfspace and the adapter. The provider link uniqueness constraint includes that type. TMDB can reuse a number across its movie and TV catalogues.
- The shared poster macro rendered the playback placeholder on every owned title. Cards, the active strip and list entries open previews. They have no separate game launcher.
- Both editions use the same Flask application, SQLite models and Alembic scripts. Transfer validates a staged database against an exact schema. Legacy ZIP restore previously included the current head implicitly, which would have dropped support for 0009 on advancing to 0010.

## 3. Implemented behaviour

| Action | Sports | Music |
| --- | --- | --- |
| Organise | Sports & Events | Artists |
| Active strip | Currently Watching | Currently Listening To |
| Status options | Unwatched, Watching, Watched | Not listened, Listening, Listened |
| Browse everything | Sports collection | Music collection |
| Curate lists | Sports lists | Music lists |

Use the management link beside the category heading to create, rename, move or delete a category. The deletion confirmation states that every item is kept. Select any number of existing categories in Add or Edit and optionally type a new one. Adding from a tile preselects the category. Removing the last assignment moves the visible owned copy to **Uncategorised**. Wishlisted copies retain their assignments but contribute no owned covers or counts.

Select a tile to search, sort, browse by letter, group by format or apply the usual filters within that category. Its ID stays in the URL through filtering and incremental loading. Use the breadcrumb to return. The detailed page links back to each assigned owned category. Custom lists retain covers, order, duplication, membership management and mixed contents.

### Decisions made during implementation

- Assignments belong to copies, so two editions can be organised differently. The user controls all category names and ordering. The application seeds none. The manager uses accessible up/down controls. Names are limited to 100 characters. The calculated **Uncategorised** bucket uses route ID zero and its name is reserved.
- The existing genre picker is labelled **Genres** on these two pages. Artists and events occupy the console tile position. The original short paths `/sports` and `/music` remain usable alongside `/browse/sports` and `/browse/music`.
- A section lists custom lists created there plus global lists containing that type. Opening a mixed list shows all its members. Removing an item from a list has no effect on categories.
- Status uses the existing personal progress fields. The usual three-state meter is a status indicator. An explicit stored percentage takes precedence on the two new active strips. Home includes Sports under Continue Watching and both collections under In Progress. Music stays out of Continue Watching.
- General charts, ratings, growth, health, applicable credit rankings, picker, year browser, milestones and community favourites include the new types. Movie runtime, TV season analysis and the existing movie/TV storage projection retain their original scopes. Actual application storage includes all local art.

## 4. Screens and visual review

Home, main navigation, both landing pages, the category manager, shelf and batch templates, Add/Edit, preview and full item pages, list pages, favourites, Wishlist, global search, settings, Transfer preview and both dashboards use the shared implementation. The poster macro emits playback markup only for owned Movies and TV. Games, Sports and Music have no hidden play control, tooltip or focus target.

The following are Edge captures from a disposable library. All covers and titles are synthetic test fixtures. Select a screenshot to open it at full size.

| View | Desktop, 1440 px | Phone layout, 390 px |
| --- | --- | --- |
| Sports | [![Sports](docs/stage-5f/sports.png)](docs/stage-5f/sports.png) | [Sports on mobile](docs/stage-5f/sports-mobile.png) |
| Sports category | [![Endurance Racing](docs/stage-5f/sports-category.png)](docs/stage-5f/sports-category.png) | [Endurance Racing on mobile](docs/stage-5f/sports-category-mobile.png) |
| Music | [![Music](docs/stage-5f/music.png)](docs/stage-5f/music.png) | [Music on mobile](docs/stage-5f/music-mobile.png) |
| Artist | [![Alpine Echo](docs/stage-5f/music-category.png)](docs/stage-5f/music-category.png) | [Alpine Echo on mobile](docs/stage-5f/music-category-mobile.png) |

## 5. Database and migration

The shared revision [0010](migrations/versions/0010_categories.py) creates `collection_categories`, `item_categories` and a reverse index, then adds nullable `custom_lists.origin_kind`. Foreign keys cascade to membership links. IDs use SQLite AUTOINCREMENT to avoid stale URLs selecting a newly created category. Uniqueness covers collection and a normalised, case-folded name key. Existing tables are not recreated. The owner store stays separate. Existing snapshot and transaction handling remains in force. A deliberate index conflict verified rollback of the preceding table creations.

`media_titles.media_type` stores `sports` or `music`. Current video releases reuse the relevant common, movie and series metadata fields. TV metadata does not create TV ownership or season controls for these copies. Physical format stays independently selectable. See [database schema](DATABASE_SCHEMA.md).

## 6. Metadata routing

Preferred mode follows the configured Movies and TV priorities independently. All enabled and explicit provider searches use only compatible enabled sources. A failure on one route can produce a warning alongside successful results from the other. The shared result cache and a short-lived Wikidata lookup reuse avoid repeated entity searches. No new provider, credential requirement or change to credential resolution was added.

The result carries the source catalogue. Signed selections bind it to the selected collection. Artwork and refresh use the originating adapter and catalogue. For new collections the existing unique provider key uses a qualified type such as `music:movie` or `sports:tv`. Provider names and external IDs are unchanged. Original game, movie and TV keys remain intact. Same-copy duplicate confirmation and conflicting provider-link checks remain in place.

Manual entry supports description, release information, genres, uploaded cover and categories. Switching back to manual entry clears the selected result. When adding another copy, shared fields already filled on an existing title are preserved. Use Edit to change them or create a separate title. [Provider guide](API_SETUP.md)

## 7. Shelfspace Transfer

Format 1 accepts schemas 0004–0010. New exports use 0010. Upgrade the receiving app before opening these archives. Older supported archives migrate in staging. Unknown schema revisions and newer archive formats are rejected before activation. Validation checks category keys, collection membership, list origins and scoped links in addition to schema, integrity, checksums and artwork. Credentials, owner sessions and machine-specific settings stay outside the archive. Legacy ZIP restore shares the revision allowlist.

| Source | Destination | Result on disposable profiles |
| --- | --- | --- |
| Desktop | Desktop | Passed |
| Desktop | Server | Passed |
| Server | Desktop | Passed |
| Server | Server | Passed |

Each direction exercised export, preview, activation, reopening the destination, stable IDs and order, multiple memberships, Music and Sports statuses, percentage, provider identity, artwork and a mixed list. The edition matrix uses application test clients. The separate Docker test exercised authenticated Desktop → Server → Desktop movement. In an additional check, a temporary extraction of the actual beta.1 tag created both a Transfer archive and a ZIP backup. Both imported into each edition at 0010. Checks covered the original game ID, provider ID, progress, list, movie artwork file and TV season status.

## 8. Edition parity and deployment configuration

Desktop startup, loopback binding, packaging, Windows credential handling, Server login, persistent profile, updates and release workflows remain shared or edition-specific as before. Compose forwards `SHELFSPACE_TMDB_TOKEN`, `SHELFSPACE_IGDB_CLIENT_ID`, `SHELFSPACE_IGDB_CLIENT_SECRET` and their three `_FILE` alternatives. The example has empty values. A configured file takes precedence and needs a private, read-only mount readable by the container user. Keep real settings out of Git and use quiet Compose validation. [Server guide](SERVER_EDITION.md)

## 9. Performance

Counts are grouped in SQL. A shared window query ranks copies per title and tile, then returns up to 18 candidate IDs per tile, with at most nine distinct local images rendered. Static mode selects one and minimal mode skips the artwork query. CSS handles small sets and the collection motifs cover empty tiles. Lazy images reuse stored thumbnails. Changes are reflected on the next shelf refresh. Genre candidates are bounded to 24 per displayed genre. List summaries count in SQL and bulk export batches relationship loads.

A local Flask test-client measurement used 10,000 synthetic Music copies, 100 artists and 50 synthetic artwork references. A warmed landing request took 63 ms with 13 SQL statements, the first 48-copy shelf batch took 59 ms with eight statements and the next 48 took 23 ms with eight. These are single local HTML request measurements. They exclude image downloads, browser rendering and NAS latency. A separate regression compares query counts at zero and 100 categories.

## 10. Automated regression results

| Check | Observed result |
| --- | --- |
| Full Windows Python 3.11.9 suite, `python -m pytest -q --tb=short` | **154 passed in 87.08 s** |
| `node --check shelfspace/static/app.js` | Passed |
| `git diff --check` | Passed |
| Alembic/model consistency, 0009 upgrade for both editions, rollback on migration conflict | Passed |
| Transfer 0004–0009 staged upgrades, all four current edition combinations, unsupported archive rejection and credential exclusion | Passed |
| Release assembly and discovery for 0009 and 0010, template mappings, update catalogue, host updater unit tests, Server policy and production tests | Passed |
| `docker compose --env-file .env.example -f compose.yaml config --quiet` | Passed |
| PyInstaller Windows build in `dist/stage5f` | Passed. Product and file versions read back as 0.2.0-beta.1 |
| Linux AMD64 Docker build and `python -m tests.container_smoke shelfspace-stage5f:local` | Passed. Verified owner authentication, container restrictions, health, persistence across restart, cross-edition import/export, migration failure handling and the existing synthetic recovery checks |

## 11. Functional and visual smoke results

- The existing Edge browser and launcher smoke passed separately for Desktop source, a standalone copy of the packaged executable and the extracted Server preview ZIP. An additional packaged run created Sports and Music releases with inline categories, set active statuses, opened the filtered shelves and verified no playback buttons in the previews.
- `python -m tests.expansion_smoke` passed in Edge. It exercised empty shelves, category creation and movement, category-scoped Add, multiple assignments, progress, modal navigation, switching to manual entry, choosing TV metadata for Music, Gaming playback suppression and page width checks. Pass an output folder to regenerate screenshots.
- I visually reviewed the desktop and phone captures for heading hierarchy, status wording, category cover layouts, empty tiles, wrapping, shelf columns and readability. At 390 px the shelf uses two columns, the genre picker stacks below the recommendation and the tile strip scrolls horizontally. I darkened mobile spotlight art for legibility. Input was automated using Playwright. No physical phone or interactive human device session was used.

## 12. Limitations and outstanding checks

- Provider tests used controlled responses. Live provider availability, catalogue quality and private credentials were outside this test run. No real Desktop collection or NAS profile was used.
- PyInstaller warned about missing hidden imports `tzdata`, `pysqlite2` and `MySQLdb`. The SQLite build and both standalone smoke runs passed. These warnings remain visible for packaging review.
- The privileged updater container exercise requires root on a dedicated Linux Docker host. It was updated for 0009 → 0010 and its deliberate 0011 failure fixture, but was not run on this Windows workstation. Run it on the isolated host described in [RELEASING.md](RELEASING.md). No remote CI, image vulnerability scan, live update, disaster recovery acceptance, registry publication or NAS rollout was attempted.
- Docker Desktop was started locally for testing. The local image and ignored build outputs are development artefacts. They carry the old product version or development labels and must stay out of release distribution.

## 13. File inventory

Paths below are relative to the repository. The table covers 65 files including this review. Build products are ignored.

| Folder | Added | Modified | Removed |
| --- | --- | --- | --- |
| Root | `STAGE_5F_REVIEW.md` | `.env.example`, `API_SETUP.md`, `DATABASE_SCHEMA.md`, `DEVELOPMENT_STATUS.md`, `README.md`, `SERVER_EDITION.md`, `TRANSFER.md`, `compose.yaml` | — |
| `docs/stage-5f/` | `music-category-mobile.png`, `music-category.png`, `music-mobile.png`, `music.png`, `sports-category-mobile.png`, `sports-category.png`, `sports-mobile.png`, `sports.png` | — | — |
| `migrations/versions/` | `0010_categories.py` | — | — |
| `shelfspace/` | `categories.py` | `__init__.py`, `analytics.py`, `analytics_routes.py`, `backups.py`, `catalogue.py`, `config.py`, `lists.py`, `metadata.py`, `models.py`, `open_providers.py`, `progress.py`, `providers.py`, `retention.py`, `routes.py`, `settings.py`, `transfer_data.py` | — |
| `shelfspace/static/` | — | `app.js`, `library.css` | — |
| `shelfspace/templates/` | `categories.html` | `_components.html`, `_discovery.html`, `_shelf_batch.html`, `analytics_fun.html`, `analytics_stats.html`, `base.html`, `home.html`, `item.html`, `item_form.html`, `item_preview.html`, `landing.html`, `list_form.html`, `lists.html`, `settings.html`, `shelf.html`, `transfer.html` | `coming_soon.html` |
| `tests/` | `expansion_smoke.py`, `test_expansion.py` | `container_smoke.py`, `test_collection_experience.py`, `test_editions.py`, `test_library_ui.py`, `test_product_release.py`, `test_shelfspace.py`, `test_transfer.py`, `updater_container_smoke.py` | — |

## 14. Recommended version

Use **`v0.2.0-beta.2`** as the next unified prerelease, subject to confirming the tag is unused. The new schema and provider identity handling warrant a beta validation cycle before stable promotion. No version bump has been made.

## 15. Proposed Git, integration and release commands

**For later approval only.** The commands below were not run. Use PowerShell from the Shelfspace root. Stop on any failed command, unexpected diff or failed check. The staging commands explicitly list the reviewed paths.

### After approval of the feature changes

```powershell
git status --short --branch
if ((git branch --show-current) -ne 'feature/music-and-sports') { throw 'Wrong branch' }
git diff --check
git add -- .env.example API_SETUP.md DATABASE_SCHEMA.md DEVELOPMENT_STATUS.md README.md SERVER_EDITION.md STAGE_5F_REVIEW.md TRANSFER.md compose.yaml
git add -- docs/stage-5f/music-category-mobile.png docs/stage-5f/music-category.png docs/stage-5f/music-mobile.png docs/stage-5f/music.png docs/stage-5f/sports-category-mobile.png docs/stage-5f/sports-category.png docs/stage-5f/sports-mobile.png docs/stage-5f/sports.png
git add -- migrations/versions/0010_categories.py
git add -- shelfspace/__init__.py shelfspace/analytics.py shelfspace/analytics_routes.py shelfspace/backups.py shelfspace/catalogue.py shelfspace/categories.py shelfspace/config.py shelfspace/lists.py shelfspace/metadata.py shelfspace/models.py shelfspace/open_providers.py shelfspace/progress.py shelfspace/providers.py shelfspace/retention.py shelfspace/routes.py shelfspace/settings.py shelfspace/transfer_data.py
git add -- shelfspace/static/app.js shelfspace/static/library.css
git add -- shelfspace/templates/_components.html shelfspace/templates/_discovery.html shelfspace/templates/_shelf_batch.html shelfspace/templates/analytics_fun.html shelfspace/templates/analytics_stats.html shelfspace/templates/base.html shelfspace/templates/categories.html shelfspace/templates/coming_soon.html shelfspace/templates/home.html shelfspace/templates/item.html shelfspace/templates/item_form.html shelfspace/templates/item_preview.html shelfspace/templates/landing.html shelfspace/templates/list_form.html shelfspace/templates/lists.html shelfspace/templates/settings.html shelfspace/templates/shelf.html shelfspace/templates/transfer.html
git add -- tests/container_smoke.py tests/expansion_smoke.py tests/test_collection_experience.py tests/test_editions.py tests/test_expansion.py tests/test_library_ui.py tests/test_product_release.py tests/test_shelfspace.py tests/test_transfer.py tests/updater_container_smoke.py
git diff --cached --check
git diff --cached --stat
git commit -m "Stage 5F: expand Sports and Music collections and refine progress controls"
git push -u origin feature/music-and-sports
```

### After approval of the release version

Keep the version change separate and review it on the same branch before integration. Run the [release checks](RELEASING.md) again for the versioned commit.

```powershell
git fetch origin --tags
if (git tag --list v0.2.0-beta.2) { throw 'Choose an unused release version' }
$py = '.\.venv\Scripts\python.exe'
& $py -c "from pathlib import Path; p=Path('shelfspace/version.py'); s=p.read_bytes(); assert s.count(b'0.2.0-beta.1')==1; p.write_bytes(s.replace(b'0.2.0-beta.1',b'0.2.0-beta.2'))"
& $py shelfspace/version.py product --tag v0.2.0-beta.2
$env:PYTHON_KEYRING_BACKEND = 'keyring.backends.null.Keyring'
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Regression tests failed' }
git diff -- shelfspace/version.py
git add -- shelfspace/version.py
git commit -m "Prepare Shelfspace 0.2.0-beta.2"
git push origin feature/music-and-sports
```

### Integrate the approved branch after review

Use the repository's protected PR path if direct integration is restricted. For a maintainer authorised to merge locally, run the following after green branch checks. Re-review if main has advanced.

```powershell
git fetch origin
if (git status --porcelain) { throw 'Working tree must be clean' }
if ((git rev-parse feature/music-and-sports) -ne (git rev-parse origin/feature/music-and-sports)) { throw 'Feature head differs' }
git switch main
git pull --ff-only origin main
git merge-base --is-ancestor main feature/music-and-sports
if ($LASTEXITCODE -ne 0) { throw 'Review and retest against updated main first' }
git merge --no-ff feature/music-and-sports -m "Merge Stage 5F collection expansion and UI refinement"
if ($LASTEXITCODE -ne 0) { throw 'Integration failed' }
.\.venv\Scripts\python.exe -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Regression tests failed' }
git push origin main
```

### Publish only with separate production approval

Wait for green validation on the integrated commit, including the Linux image scan. Review the commit and check GitHub Releases and GHCR for collisions. The annotated tag push triggers the existing product release workflow, including GHCR. A beta does not advance `latest`.

```powershell
git fetch origin --tags
if ((git branch --show-current) -ne 'main' -or (git status --porcelain)) { throw 'Use a clean main checkout' }
if ((git rev-parse HEAD) -ne (git rev-parse origin/main)) { throw 'Main differs from origin' }
$tag = 'v0.2.0-beta.2'
.\.venv\Scripts\python.exe shelfspace/version.py product --tag $tag
if ($LASTEXITCODE -ne 0 -or (git tag --list $tag)) { throw 'Invalid or existing tag' }
git tag -a $tag -m "Shelfspace 0.2.0-beta.2"
if ($LASTEXITCODE -ne 0) { throw 'Tag creation failed' }
git push origin "refs/tags/$tag"
```

## 16. Proposed deployment and rollback

1. Verify the release inventory, checksums, attestations, image digest and source commit as described in [RELEASING.md](RELEASING.md). Rehearse both upgrades on disposable profiles. Avoid sending revision 0010 archives to older installations.
2. Export Transfer for portability. Exit Desktop and stop Server before making independent, verified copies of both complete profiles. Retain artwork, owner security database, deployment configuration, private secrets, prior executable and pinned image digest. A Transfer archive alone cannot restore the owner account.
3. On Desktop, replace the executable under the same Windows account. Use the original profile path. Confirm startup migration, collection counts, a known list, artwork, statuses and provider configuration. See [DESKTOP.md](DESKTOP.md).
4. On Server, preserve the Compose project, mounts, UID/GID, origin, proxy and private environment. Reconcile the new Compose credential mappings with any private overrides. Pin the verified release digest. Do not initialise the owner again. After the stopped backup and configuration review, use the existing deployment directory.

```bash
docker compose config --quiet
docker compose pull shelfspace
docker compose up -d --no-build shelfspace
docker compose ps
```

5. Verify health, owner sign-in, original IDs and counts, artwork, lists, progress and access after restart. Check the new sections using a test profile. Keep live update and disaster recovery acceptance separate. See [INSTALL.md](INSTALL.md).
6. If migration, health or data checks fail, stop the new build. Preserve the failed profile separately. Restore the complete verified pre-upgrade profile and matching configuration together with the previous binary or image. Never run the old build against the migrated database.

## 17. Stage 6 implications

Use a verified playable media link and runtime capability to decide when to render a real action in the shared poster macro. Keep that decision independent of manual progress, category assignment, physical format and provider classification. A Music title sourced from a TV catalogue is still Music. Existing watch-position columns remain available for later playback integration. No Jellyfin code, playback, game launching, audio library or extra provider was introduced.
