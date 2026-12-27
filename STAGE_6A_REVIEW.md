# Shelfspace Stage 6A review

**27 December 2026 · Unreleased · Awaiting owner review**

## 1. Executive summary

Both editions can discover Jellyfin video libraries, match existing copies, present cached availability and let the owner correct decisions. Sign-in and discovery worked against a disposable Jellyfin 10.11.10 server. The regression suite passed. Production acceptance remains outstanding. Playback, watch-state sync, media management and automated collection imports are outside this change.

**Before testing**, use a disposable profile. The review build still identifies as 0.2.0-beta.2 but migrates to 0011. The Windows review executable is isolated under `dist/stage6a/`. The existing shortcut target is unchanged. See [setup and troubleshooting](JELLYFIN.md).

## 2. Baseline and audit

The clean checkout started on local `main`, with `origin/main` and tag `v0.2.0-beta.2` resolving to `42d1e6e364df4d94b0d97f6f05b3b982f05626ab`. This includes the Stage 5F merge, the shared version increase and schema 0010. Beta.1 used 0009. I created `feature/jellyfin-discovery` at that commit. The other worktree and existing branches are untouched.

- The Flask factory configures SQLite WAL, startup preflight, Alembic, host and origin checks, CSRF and the production owner gate. The launchers take a single-process instance lock. Requests participate in a profile access gate and writes use a shared lock.
- Titles hold shared metadata and provider IDs. Ownership, wishlist, progress, seasons and categories belong to copies. TV expected counts can come from title season information. Episode caches may be incomplete or expired. Sports and Music already distinguish their collection type from provider source.
- Shelf, category, list and favourite views share the paged shelf query and case macro. Home and landing strips also render lightweight rows. The item dialog and full page share a poster. The previous play controls emitted placeholder events.
- Analytics already measures personal consumption and physical or digital formats. Availability is a separate filter. Update and storage analysis workers already use local threads. There is no general job broker.
- Desktop uses keyring and PyInstaller. Server production credentials for metadata providers use environment or file settings. The container and preview distribution omit the Desktop credential module. Transfer validates exact schemas and creates a recovery backup. The tag workflow assembles both editions and discovers the current schema from the image.

## 3. API investigation

I compared the official [10.11.10 OpenAPI specification](https://api.jellyfin.org/openapi/stable/jellyfin-openapi-10.11.10.json) and [stable specification](https://api.jellyfin.org/openapi/jellyfin-openapi-stable.json) (12.4.0 during review), checked the [10.11.10 Items controller](https://github.com/jellyfin/jellyfin/blob/v10.11.10/Jellyfin.Api/Controllers/ItemsController.cs) and followed the [official SDK sign-in flow](https://typescript-sdk.jellyfin.org/) and [header implementation](https://github.com/jellyfin/jellyfin-sdk-typescript/blob/master/src/utils/authentication.ts). The [12.0 release notes](https://jellyfin.org/posts/jellyfin-release-12.0/) also explain changes in authentication support.

| Operation used by Shelfspace | Purpose |
| --- | --- |
| GET /System/Info/Public | Verify the server ID and version before sending a saved token or signing in |
| POST /Users/AuthenticateByName | Exchange Username and Pw for a user identity and AccessToken |
| GET /Users/Me | Verify the current user ID and read the display name |
| GET /UserViews | Discover the user's libraries, without external content |
| GET /Items | Read recursive pages under a selected parentId for this user |
| POST /Sessions/Logout | Attempt session revocation on disconnect or replacement |

The user ID comes from the authenticated session. Both discovery methods use that identity. The response items are DTOs. We use Items and TotalRecordCount to check paging. ProviderIds, OriginalTitle and MediaSourceCount are specifically requested. Fields can be absent. ProductionYear, SeriesId, SeasonId, ParentIndexNumber, IndexNumber, IndexNumberEnd, RunTimeTicks and DisplayOrder are interpreted only when available. A single-source fixture omitted the version count.

## 4. Compatibility

The parser accepts 10.11.x and 12.0.x–12.4.x. This is a compatibility target for the reviewed endpoint set. Runtime evidence is limited to 10.11.10. Check future versions against their published schemas and refresh tests before expanding the range. Quick Connect, interactive SSO and proxies that require an additional login are unsupported.

## 5. Authentication and client choice

One Shelfspace installation has one Jellyfin connection. All authenticated owner sessions share it. Use a dedicated non-admin Jellyfin account with minimal folder access. A general API key would lose this explicit user boundary. Quick Connect would require a separate approval flow. Password exchange is supported without keeping the password.

The official SDK and broader Python clients such as [jellyfin-apiclient-python](https://github.com/jellyfin/jellyfin-apiclient-python) cover a much larger client lifecycle. For six calls, a small standard-library client gives explicit control of the resolved socket, response bounds, redirects and exposed fields. No new runtime dependency, container or library monitor was added.

## 6. Security and credentials

- Server requests remain behind existing owner, host, proxy, origin and CSRF controls. Desktop remains loopback-only with its existing host and CSRF checks. Settings accepts login by POST. The browser receives labels and status. It never needs the bearer credential.
- The authenticated session uses the MediaBrowser Authorization header. Passwords are transient. A random per-login device ID selects the Desktop keyring entry or a Server token file created with mode 0600 on Linux. The file relies on host permissions and is readable to the service and privileged operators. Protect full backups accordingly. The token is outside SQLite. No new environment variables or Compose changes are necessary.
- The client validates host, scheme, port and prefix, rejects embedded credentials, query strings, path traversal and redirects, blocks link-local, unspecified, multicast, selected metadata addresses and sensitive ports, and pins the resolved address for an operation. HTTPS keeps the original hostname and checks the certificate. Only application-defined paths are called. There is no generic proxy. LAN and loopback destinations remain intentional. Enforce specific egress allowlists at the network boundary where needed.
- Exceptions returned to the UI use fixed messages. The client does not log raw responses. A changed server ID stops use of the saved token. Changing identity requires disconnecting. A token is still sensitive even for a restricted user. Use HTTPS on both hops.

## 7. Discovery

The service enumerates user views, excludes known non-video collections and requests Movie, Series, Season, Episode, MusicVideo and Video. Audio tracks and albums are excluded. It skips virtual and offline rows. Normalised media contains identifiers, title, original title, bounded numeric fields, library and relevant parent information. Raw payloads, artwork, file paths, media sources and user watch history stay out of the cache. A missing provider ID or year is allowed.

## 8. Refresh and caching

Save and refresh starts a single daemon worker. It joins the existing profile gate. Transfer, restore and installation wait for a safe boundary or report busy. Ordinary pages read the previous snapshot. A nonblocking lock rejects overlapping operations. Refresh status and attempt time are committed first. After validating the account, it spools sanitised pages to temporary storage. A single local transaction replaces media, match summaries and last-success metadata. Inconsistent totals, duplicate returned IDs, invalid pages or a failed commit retain the old snapshot. On restart a pending refresh becomes interrupted. The owner can retry.

A successful query that no longer lists a library or recording can change availability. A failed connection leaves previous data marked cached. Results also age to cached after seven days. There is no automatic scan, polling task or speculative cursor. Rerun discovery after collection or library changes. Test connection alone checks identity and views.

## 9. Associations and 10. matching rules

The singleton connection defines the namespace. Switching server or user clears it. A match row belongs to one copy, cascades when that copy is deleted, and can point to several media IDs. Its decisions survive cache replacement, including links whose media is absent. The indexed state and compact details serve the UI without per-card lookups.

1. Retain manual decisions and exclusions. Never silently replace a missing link.
2. Index eligible movies and series by compatible provider namespace. Use TMDB, IMDb or TVDB only where both sides have usable IDs. Keep TMDB movie and television keys apart. A conflicting shared identifier blocks automatic agreement on that candidate.
3. Use a unique compatible title or original title plus year when stronger evidence is absent. Normalisation reuses Shelfspace's Unicode folding and punctuation handling.
4. Surface multiple winners, weaker same-name candidates and similar titles for review. Approximation uses bounded shared-word buckets, a similarity threshold of 0.76 and up to 20 suggestions. It is deliberately incomplete. Search is still available.

## 11. Manual workflow

Open Digital Library from a modal or title page. Search cached titles or IDs. Compare year, type, runtime, series, numbering, library and provider IDs. Link adds a recording. Replace all excludes the previous set. Remove link and Reject preserve exclusions. Reconsider releases an exclusion. Forms check the refresh snapshot to avoid applying an obsolete choice after a rescan. Separate digital editions can be individually selected.

## 12. Television, specials and editions

A series link groups cached descendants by series ID. Season rows and season IDs help resolve numbering. Episode ranges contribute distinct regular numbers. Multiple records for a pilot remain individually inspectable. Season zero is counted separately. Missing metadata, inconsistent ordering, incompatible season numbers and unknown totals suppress unsupported completeness conclusions. An empty series remains unknown. Coverage uses the expected series map, independent of physical ownership selections.

Extras and OVAs are visible when exposed through the selected recursive item types, including season zero. No extra per-title special-feature or source calls are made. A grouped version count is informational. Individual grouped streams, unindexed extras and automatic reconciliation of DVD, absolute and aired numbering remain open.

## 13. Availability and 14. interface

Digital, Partial, Linked, Review and Missing badges use text, an icon and a tooltip. No association does not establish that a digital copy is absent. Cached data carries a warning. Disabling clears the presentation. Games are excluded. Filters use the existing paged collection query. Settings shows connection state, library selection, timestamps, counts and review shortcuts. The item dialog and full details show match provenance, library and coverage. The old poster and episode play placeholders and event dispatch are removed. Manual watch and play tracking remain.

## 15. Sports and Music

Compatible films, series, music videos and other videos can be linked to Sports or Music without changing provider routing, collection classification, categories, artists, current activity, artwork or lists. No audio provider, playback or progress sync was introduced.

## 16. Database and 17. Transfer

Revision 0011 adds three tables and indexes without rewriting existing rows. See [schema](DATABASE_SCHEMA.md). Both editions upgraded disposable 0009 and 0010 profiles. The legacy artwork, metadata, lists, progress, preferences and Stage 5F category memberships were checked. The owner store remains separate. Startup retains its pre-migration snapshot.

All four Transfer directions passed. Format 1 accepts revisions 0004–0011. Machine-specific tables are emptied on export, pages are compacted, and a Transfer carrying integration rows is rejected. Portable ZIP backup and restore also strip local data. Manual links do not travel because even opaque IDs can bind to unrelated infrastructure. A successful replacement retires the old local token. A private, verified temporary rollback copy protects the previous integration if activation fails. The portable recovery ZIP contains no integration data. Reconnect after successful replacement. Upgrade the receiving installation first. Roll back with a complete verified pre-upgrade backup and the matching older build.

## 18. Edition validation and 19. performance

Desktop source and a separate Windows executable passed the browser and launcher checks. An isolated Server preview ZIP passed the same flow. The Linux AMD64 application image passed its production-mode container smoke test, including owner access, restart persistence, cross-edition Transfer, interrupted recovery and complete-profile restore. No public images were pushed.

Requests use a five-second connection timeout and twelve-second socket read timeout. The operation checks its time budget between calls and body chunks, with fifteen minutes for discovery. DNS uses the system resolver. Pages contain up to 200 rows and 8 MiB each. A scan accepts up to 250,000 returned rows. Temporary storage bounds raw response memory. Root candidates are indexed in RAM, with copy processing in groups of 300 and batch reads for linked series. Large root libraries, very long shows and concurrent artwork work still warrant monitoring. This is a manual full scan of selected libraries.

A disposable local test inserted 10,000 movie copies and 10,000 matching media rows. Rebuilding matches on the populated local database took 0.995 seconds, with 138 SQL statements and all 10,000 linked. A filtered 48-card response and a 480-card fragment each used nine SQL statements, taking 48 ms and 78 ms respectively. These are single local samples excluding discovery HTTP, artwork loading and browser rendering. They do not predict NAS timings.

## 20. Automated verification

| Check | Result |
| --- | --- |
| Windows Python 3.11, `python -m pytest -q --tb=short` | **184 passed in 98.72 s** |
| Focused edition, version, product release, catalogue and host updater rerun after documentation packaging | **40 passed** |
| New tests using mocked HTTP, socket and vault behaviours | URL and TLS checks, authentication errors, identity mismatch, paging, partial result rejection, exclusions, matching, ordering, credential isolation, rollback and stale results passed |
| Data and edition tests | 0009 and 0010 startup upgrades, staged Transfer from 0004–0010, all four edition directions, portable ZIP exclusion, interrupted replacement, owner checks and existing regression coverage passed |
| `node --check shelfspace/static/app.js`, `git diff --check` and quiet Compose validation using `.env.example` | Passed |
| PyInstaller, Server preview archive, Docker build and `python -m tests.container_smoke shelfspace-stage6a:local` | Passed locally |

## 21. Actual server exercise

I started the official Jellyfin 10.11.10 container on a temporary loopback port. All users, folders and short, solid-colour MKV test recordings were created solely for this disposable instance. Setup used the fixture administrator separately from the application. The Shelfspace integration used only the six operations above.

- The real client and Shelfspace Server profile exchanged credentials, listed the permitted library, retrieved a synthetic 2025 movie, matched it by title and year, rendered its modal and management page, tested the saved login and disconnected.
- A separate non-admin viewer could see only the permitted film library even when another TV library existed. The rebuilt Linux Shelfspace image ran with a temporary profile and read-only root. Owner authentication, unauthenticated denial, the restricted user's discovery, mode 0600 token storage, application recreation with the same profile, saved-session test and disconnect passed.
- Real TV DTOs returned a series, two season records, one two-episode file and one season-zero special. The series name included a parenthesised year, so the match required review. Confirming it yielded **S1 · 2/3** and **Specials · 1** against a synthetic three-episode expectation.
- The disposable Jellyfin container was stopped and auto-removed. No production server, NAS, user collection or private credentials were used.

## 22. Functional and visual review

Edge was driven with Playwright. The new UI smoke used a temporary Shelfspace Server preview profile, synthetic artwork and mocked API responses. It exercised sign-in, selection, background refresh, five badges, movie and TV dialogs, ambiguous review, manual linking and an offline warning. I inspected desktop and phone layouts, corrected an overlapping test notification and warning colours, and reran the captures. No physical phone or human acceptance session was involved.

| View | Capture |
| --- | --- |
| Settings | [Before connection](docs/stage-6a/settings.png) · [Connected](docs/stage-6a/connected.png) · [Offline](docs/stage-6a/offline.png) |
| Collection | [Grid and badges](docs/stage-6a/grid.png) |
| Digital Library | [Movie](docs/stage-6a/movie.png) · [Series](docs/stage-6a/television.png) · [Phone layout](docs/stage-6a/television-mobile.png) |
| Correction | [Ambiguity](docs/stage-6a/review.png) · [Manual association](docs/stage-6a/manual.png) |

![Series coverage in the item preview](docs/stage-6a/television.png)

## 23. Known limitations

- No real 12.x server, production TLS chain or reverse proxy was tested. TLS and prefix rules have automated coverage. Validate network routing and permissions on the intended infrastructure.
- Desktop keyring operations were mocked for secret isolation. The packaged browser smoke used a disposable profile with the null keyring. Validate sign-in and keyring persistence on an approved Windows test account. PyInstaller reported the existing optional hidden import warnings for tzdata, pysqlite2 and MySQLdb. SQLite and executable smoke tests passed.
- The cache represents discovery time. It cannot prove browser compatibility, detect all permission changes immediately or infer correct ordering when providers silently disagree. An absent item may be excluded or inaccessible. A disconnected server may still have an outstanding session to revoke.
- No separate privileged host updater exercise, remote CI, vulnerability scan, publication, production rollout, live update or disaster recovery acceptance was performed. The privileged updater smoke fixture was advanced to the 0010 → 0011 boundary with a deliberate 0012 failure.

## 24. File inventory

56 files including this report and the nine captures. No files were removed. Ignored local build outputs are excluded.

| Directory | Added | Changed |
| --- | --- | --- |
| Root | `JELLYFIN.md`, `STAGE_6A_REVIEW.md` | `.gitignore`, `DATABASE_SCHEMA.md`, `DESKTOP.md`, `DEVELOPMENT_STATUS.md`, `README.md`, `SERVER_EDITION.md`, `TRANSFER.md`, `build_server.py`, `release.py` |
| shelfspace/ | `jellyfin.py`, `jellyfin_api.py`, `jellyfin_match.py` | `__init__.py`, `backups.py`, `editions.py`, `models.py`, `routes.py`, `settings.py`, `transfer_activation.py`, `transfer_data.py`, `transfer_routes.py` |
| shelfspace/static/ | — | `app.js`, `library.css` |
| shelfspace/templates/ | `_digital.html`, `_jellyfin.html`, `digital.html` | `_components.html`, `_discovery.html`, `item.html`, `item_preview.html`, `season.html`, `settings.html`, `shelf.html` |
| tests/ | `jellyfin_smoke.py`, `test_jellyfin.py` | `browser_smoke.py`, `test_editions.py`, `test_expansion.py`, `test_library_ui.py`, `test_product_release.py`, `test_server_production.py`, `test_shelfspace.py`, `test_transfer.py`, `updater_container_smoke.py` |
| docs/stage-6a/ | `connected.png`, `grid.png`, `manual.png`, `movie.png`, `offline.png`, `review.png`, `settings.png`, `television-mobile.png`, `television.png` | — |
| migrations/versions/ | `0011_jellyfin.py` | — |

## 25. Proposed version and 26. approval-gated commands

Recommend **v0.3.0-beta.1** for the new integration and schema boundary. This tag was absent locally. Product version, history and remote refs remain unchanged. All commands below are proposals for later approval. Run from the repository root in PowerShell and stop on any failed command, unexpected file or changed baseline.

### After feature approval

```powershell
git status --short --branch
if ((git branch --show-current) -ne 'feature/jellyfin-discovery') { throw 'Wrong branch' }
git diff --check
git add -- JELLYFIN.md STAGE_6A_REVIEW.md .gitignore DATABASE_SCHEMA.md DESKTOP.md DEVELOPMENT_STATUS.md README.md SERVER_EDITION.md TRANSFER.md build_server.py release.py
git add -- shelfspace/jellyfin.py shelfspace/jellyfin_api.py shelfspace/jellyfin_match.py shelfspace/__init__.py shelfspace/backups.py shelfspace/editions.py shelfspace/models.py shelfspace/routes.py shelfspace/settings.py shelfspace/transfer_activation.py shelfspace/transfer_data.py shelfspace/transfer_routes.py
git add -- shelfspace/static/app.js shelfspace/static/library.css
git add -- shelfspace/templates/_digital.html shelfspace/templates/_jellyfin.html shelfspace/templates/digital.html shelfspace/templates/_components.html shelfspace/templates/_discovery.html shelfspace/templates/item.html shelfspace/templates/item_preview.html shelfspace/templates/season.html shelfspace/templates/settings.html shelfspace/templates/shelf.html
git add -- tests/jellyfin_smoke.py tests/test_jellyfin.py tests/browser_smoke.py tests/test_editions.py tests/test_expansion.py tests/test_library_ui.py tests/test_product_release.py tests/test_server_production.py tests/test_shelfspace.py tests/test_transfer.py tests/updater_container_smoke.py
git add -- docs/stage-6a/connected.png docs/stage-6a/grid.png docs/stage-6a/manual.png docs/stage-6a/movie.png docs/stage-6a/offline.png docs/stage-6a/review.png docs/stage-6a/settings.png docs/stage-6a/television-mobile.png docs/stage-6a/television.png
git add -- migrations/versions/0011_jellyfin.py
git diff --cached --check
git diff --cached --stat
git commit -m "Add optional Jellyfin discovery and per-copy digital availability"
```

### After version approval

```powershell
git fetch origin --tags
$tag = 'v0.3.0-beta.1'
if (git tag --list $tag) { throw 'Version already in use' }
$py = '.\.venv\Scripts\python.exe'
& $py -c "from pathlib import Path; p=Path('shelfspace/version.py'); b=p.read_bytes(); assert b.count(b'0.2.0-beta.2')==1; p.write_bytes(b.replace(b'0.2.0-beta.2',b'0.3.0-beta.1'))"
& $py shelfspace/version.py product --tag $tag
git diff -- shelfspace/version.py
$env:PYTHON_KEYRING_BACKEND='keyring.backends.null.Keyring'
& $py -m pytest -q
& $py -m tests.jellyfin_smoke
git add -- shelfspace/version.py
git commit -m "Prepare Shelfspace 0.3.0-beta.1"
git push -u origin feature/jellyfin-discovery
gh pr create --base main --head feature/jellyfin-discovery --title "Stage 6A Jellyfin discovery" --body "See STAGE_6A_REVIEW.md and JELLYFIN.md. Includes profile schema 0011."
```

### After review and green checks

Use the protected PR path. The following example assumes GitHub CLI, a merge commit and permission to merge. Confirm the reviewed commit and the base before proceeding.

```powershell
git fetch origin
if ((git rev-parse origin/main) -ne '42d1e6e364df4d94b0d97f6f05b3b982f05626ab') { throw 'Review updated main first' }
if ((git rev-parse HEAD) -ne (git rev-parse origin/feature/jellyfin-discovery)) { throw 'Review changed branch' }
gh pr checks feature/jellyfin-discovery --watch
gh pr merge feature/jellyfin-discovery --merge --match-head-commit (git rev-parse HEAD)
git switch main
git pull --ff-only origin main
git merge-base --is-ancestor feature/jellyfin-discovery main
.\.venv\Scripts\python.exe -m pytest -q
```

### After separate release approval

Check the integrated commit, GitHub Releases, registry, Linux scan, workflow status, versioned package smokes and [release runbook](RELEASING.md). The tag push triggers publication of both products and the image.

```powershell
git fetch origin --tags
if ((git branch --show-current) -ne 'main' -or (git status --porcelain)) { throw 'Use clean main' }
if ((git rev-parse HEAD) -ne (git rev-parse origin/main)) { throw 'Check remote main' }
$tag = 'v0.3.0-beta.1'
.\.venv\Scripts\python.exe shelfspace/version.py product --tag $tag
if ($LASTEXITCODE -ne 0 -or (git tag --list $tag)) { throw 'Invalid or existing version' }
git tag -a $tag -m "Shelfspace 0.3.0-beta.1"
git push origin "refs/tags/$tag"
```

## 27. Deployment and rollback proposal

Verify artefact checksums, provenance, immutable image digest, source commit and schema. Rehearse first on separate profiles. Take a Transfer export for portability. Stop each application and independently copy the entire profile, previous executable or image digest, environment, mounts, certificates and owner store. Protect the backup and verify it can be read.

On Desktop replace the binary only after approval and retain the same account and data path. On Server preserve the owner database, UID, volume, proxy and existing provider settings. Update the pinned image in the existing deployment and use the [Server upgrade procedure](SERVER_EDITION.md#updates-and-rollback). Never initialise an existing owner again. Verify the collection before enabling Jellyfin. Start with one permitted library. To roll back, stop the service and restore both the old build and complete matching pre-upgrade profile. Retain the failed state separately for investigation.

## 28. Production acceptance checklist

- [ ] Verify backups, version, migration snapshot, owner sign-in and health.
- [ ] Reconcile original IDs, counts, artwork, custom categories, lists, wishlist, favourites, metadata and progress.
- [ ] Test the actual trusted endpoint with a restricted account. Verify hidden libraries remain hidden.
- [ ] Scan a small library. Sample duplicate releases, grouped versions, a Sports event, a concert, and a complete and partial series.
- [ ] Check specials, OVA placement, pilot variants, ranges and alternate numbering against Jellyfin. Confirm, replace, reject and reconsider examples.
- [ ] Verify list, favourite, category and phone views, reconnect after interruption, and recheck after process restart. Inspect logs and portable archives for accidental private data.
- [ ] Observe CPU, memory, disk and wall time on a full refresh alongside normal services. Verify disabled operation and continued independent metadata lookup.
- [ ] Keep production live update and disaster recovery acceptance separate.

## 29. Stage 6B and 30. decisions for review

Treat server, Jellyfin user and item ID as a starting point for a new permission check. Investigate playback information and exact media source IDs at playback time. Compare direct play, remux and transcode for representative MKV, audio, subtitles and chapters. Resolve browser authentication and session reporting without putting saved tokens in URLs. Validate device capabilities and network constraints before choosing a player. No playback endpoint or framework was added.

Decisions made for this review include a single user per installation, user-password exchange, a protected Server session file, installation-local links, selection before manual full scans, a seven-day freshness threshold, bounded approximate matching, per-copy decisions and whole-series coverage. Separate item versions can be linked. Grouped source selection remains deferred. The proposed version and release commands require owner approval.
