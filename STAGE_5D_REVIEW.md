# Stage 5D review · Shelfspace Desktop and Server

19 December 2026 · Local candidate based on `04dcbea` · Approval required

## A. Executive summary

**Ready for code review and a decision on integration. Production release and NAS deployment remain unverified.** Both editions built from the same local application tree and passed their local acceptance checks. There is no new product version, migration or archive format. The candidate remains unstaged in a detached sibling worktree. No changes were committed, merged, pushed, tagged, published or deployed. No live profiles or NAS resources were used.

The outstanding risks are the first real joint publication, signed host replacement on Linux, old clients needing one manual upgrade, and 51 unresolved high-severity package findings across 15 CVEs. No critical or fixable high findings remained in the reviewed image. Sections F–H distinguish tested behaviour from production assumptions.

## B. Repository audit

| Reference | Before and after local work |
| --- | --- |
| `main`, `origin/main`, default branch and merge base | `de5e546ab230af69b3bcb6f4701751a7453fc74b` |
| `feature/server-edition` and its matching upstream | `04dcbea60c806c2503fb8d6964e0a0908500b001` |
| Original worktree `shelfspace` | On the feature branch, clean, no staged, unstaged or untracked changes |
| Added worktree `shelfspace-stage5d` | Detached at the feature tip, all proposed edits here |

The remote heads and tags were checked before editing. These were the only two branches. There were no release tags. The original checkout was the sole worktree. Both branches track their corresponding origin references. The main-only and feature-only counts were **0 and 6**. Across 113 changed files the feature branch added 10,223 lines and removed 464 lines, with no deleted paths.

The Desktop collection experience and migration 0006 are already ancestors of both editions. The feature line added 5A runtime separation (`4995f54`), 5B Transfer (`7fcb9a3`), 5C container and updates (`8be7da6`), a README change (`f7a3fe8`), the shared UI and migrations 0007–0009 (`15ac7c1`) and a merge (`04dcbea`). No separate main-only Desktop changes needed replaying. Taking the descendant preserved the Desktop launcher and the shared improvements. No conflicting files or ambiguous user edits required resolution.

Older reports reflect past schema heads, independent release tags and a NAS stage formerly labelled 5D. The live code uses 0009 and Transfer format 1. The deployment rehearsal is now 5E. The historical reports and runbook path remain available. Neither original branch nor the original worktree needs removal or a history rewrite.

## C. Architecture

- The shared Flask factory, SQLAlchemy models, Alembic migrations, templates, static assets, metadata, collection services, analytics, backup and Transfer code continue to serve both editions. `shelfspace/editions.py` defines edition profiles and capabilities explicitly.
- Desktop uses `launcher.py`, Waitress on loopback, the existing instance lock, OS credential store, user profile and browser lifecycle. The executable has no Docker, Server account or online startup requirement.
- `server.py` selects Server. Preview is local-only with a separate profile. Production uses `init` and `serve`, a persistent owner store, one active process per profile, session and proxy policy, and a Linux AMD64 image running as 10001:10001. Compose publishes loopback by default. See [LAN and HTTPS](SERVER_EDITION.md#lan-access-and-https) before changing the external origin or proxy.
- Schema 0009 and the current migration chain are unchanged. Transfer format 1 accepts revisions 0004–0009. A transfer replaces collection data after validation and recovery backup. Owner identity, credentials and machine-specific settings stay local. Full disaster recovery also needs the stopped profile and its deployment configuration.
- Progress currently belongs to collection entries. Server has one owner. Future per-user media access will require a separate authorisation decision. Playback and external media availability must remain optional. No playback features, integration adapters or speculative schema changes were added.

## D. Implementation summary

| Area | Added or modified files and decisions |
| --- | --- |
| Runtime and updates | `shelfspace/version.py`, `shelfspace/update_catalog.py`, `shelfspace/templates/about.html` and `updates.html`. One version, explicit edition display, product and legacy discovery, compatible image information. |
| Distribution | New `release.py` and `INSTALL.md`. Updated `build_server.py`, `Dockerfile`, `compose.yaml`, `compose.build.yaml`, `.env.example`, `.dockerignore`, `.gitignore`, `requirements-common.txt` and `requirements-dev.txt`. Retained the existing executable and development preview ZIP. |
| Workflows | All four files under `.github/workflows`. The previous Desktop publisher is a reusable validator. The Server publisher coordinates both outputs and keeps its verified signer path. |
| Tests | New `tests/__init__.py` and `tests/test_product_release.py`. Updated `test_host_updater.py`, `test_update_catalog.py` and `updater_container_smoke.py`. Qualified shared fixture imports in the analytics, collection experience, library UI, offline seasons and provider revision suites to avoid an unrelated installed `tests` package. |
| Documentation | New `DESKTOP.md` and this report. Updated README, RELEASING, DEVELOPMENT_STATUS, SECURITY_ASSESSMENT, SERVER_EDITION, TRANSFER, STAGE_5A, STAGE_5B, STAGE_5C, STAGE_5C_1 and STAGE_5D_RUNBOOK Markdown files. |

No source files were removed. The detached worktree avoids changing either existing branch. The current beta number and the established executable filename preserve version continuity. A production ZIP with an immutable image reference avoids source builds on the host. The source Compose default is the published stable channel, with a local override for development. The release ZIP overrides both defaults with the published digest. This keeps the existing manual Compose and optional external host updater models intact.

## E. Release infrastructure

`PRODUCT_VERSION` is `0.2.0-beta.1`. A push of `v0.2.0-beta.1` would create a prerelease after approval. The source validator rejects a mismatched tag, edition disagreement or invalid Windows version fields. A product tag must identify a commit reachable from `main`. Read-only Windows and Linux jobs validate that commit before a single publication job receives contents, packages, attestation and OIDC write permissions.

The first release would contain these seven files.

- `Shelfspace-0.2.0-beta.1-windows-amd64.exe`
- `Shelfspace-SE-v0.2.0-beta.1.zip`
- `shelfspace-server-update.json`
- `shelfspace-desktop-provenance.sigstore.json` and `shelfspace-server-provenance.sigstore.json`
- `release.json` and `SHA256SUMS.txt`

The matching image is `ghcr.io/shanem9/shelfspace:0.2.0-beta.1`. A prerelease must leave `latest` untouched. Stable promotion follows successful release creation and uses the verified digest. The tag workflow checks existing image tags and refuses to overwrite them. Branch pushes and PRs run validation only. GHCR and GitHub Releases cannot be published atomically.

Desktop still installs manually. Server checks the image platform, labels, digest, protocol and profile compatibility. Product discovery also requires the Server bundle. The optional external updater verifies the signed tag, revision and workflow. Exact lookup falls back to a historical Server tag only when the product tag is absent. Legacy clients and any older separately installed host updater need a manual first upgrade. Equal versions do not produce update offers.

## F. Acceptance results

All tests below were automated or command-line inspections using disposable data. No manual visual sign-off, hosted CI or live deployment is implied.

| Check | Result | Evidence |
| --- | --- | --- |
| Before edits, isolated Git archives | Passed | `main` 34 tests and feature tip 127 tests |
| Consolidated Windows Python 3.11 suite | Passed | **133 passed**, no failures or skips |
| Core, providers, analytics, collection, UI, seasons | Passed | 12 + 10 + 7 + 6 + 17 + 4 = 56 tests, including mocked providers, progress, artwork, lists, settings, migration and backups |
| Edition separation and production policy | Passed | 6 + 16 = 22 tests including origin, proxy, login, expiry, revocation, persistence and owner protection |
| Transfer | Passed | 25 tests covering Desktop to Desktop, Desktop to Server, Server to Desktop and Server to Server, IDs, metadata, preferences, art, lists, progress, secret exclusions, unsupported revisions, failed migration, interruption and rollback |
| Updates and release contract | Passed | 12 catalogue, 7 host updater, 6 version and 5 product tests. Stable, beta, equal versions, missing or wrong assets, incompatible schemas, invalid responses, network errors, signer identity and recovery. Simulated publications used fixtures. |
| Desktop source and packaged application | Passed | Edge and Playwright on isolated profiles, launch, duplicate instance, busy port, UI, backup, Transfer and exit. Repeated on the versioned standalone copy outside the checkout. |
| Desktop upgrade | Passed | Disposable profile generated with original `main`. Packaged executable migrated 0006 to 0009 and reopened it. Compared 8 items including 2 wishes, 7 titles, 1 list, 4 memberships, progress, preference and cover bytes. Pre-migration snapshot, SQLite integrity and foreign keys checked. |
| Server developer preview | Passed | Extracted `shelfspace-server-0.2.0-beta.1.zip` passed Edge and launcher smoke. This is a developer artifact. |
| Production image | Passed | Docker Desktop Linux AMD64. Real owner setup, sign-in, non-root user, health, lock, persistent session, replacement, migrations, both directions of cross-edition Transfer, interrupted recovery, profile restore, proxy checks and exit code 0 on stop. Repeated after tightening build context. |
| Deployment and packaging | Passed | Source, build override and extracted Compose resolve to stable, local and beta images respectively. ZIP integrity, SHA-256, executable version, container runtime version and OCI labels checked. |
| Release logic and syntax | Passed | Four workflows passed actionlint 1.7.7, 16 Linux shell steps passed Bash syntax checks, stable and prerelease packaging and discovery round trips passed. ShellCheck and Pyflakes integrations were disabled in actionlint. |
| Privileged host replacement | Blocked locally | The dedicated Linux root and host filesystem test cannot be reproduced safely from this Windows checkout. `tests.updater_container_smoke` remains required in the Linux workflow. Mocked host recovery and real unprivileged container replacement passed locally. |
| Separate clean Windows machine, human UI review | Not run | The clean Python environment, standalone copies and fresh profiles used the current Windows host. |
| GitHub Actions, publication, trust, visibility, NAS | Pending production validation | No production workflow, release, tag, registry push, live upgrade or NAS action occurred. |

The editor restart interrupted result collection. The original refs and clean checkout were rechecked. Git connectivity, diff whitespace, source parsing, Markdown fences and archive integrity were checked again. One initial upgrade harness run kept an HTTP connection open and timed out waiting for exit. The fresh run explicitly closed the test connection and completed two normal exits. Browser-driven exit passed independently. No launcher change was needed.

### Local outputs

| Location | Evidence |
| --- | --- |
| `dist/Shelfspace-0.2.0-beta.1-windows-amd64.exe` | 27,848,059 bytes, SHA-256 `81d1c173c2e64dfbd88f698dac9c81cd0f2b0bf8abde7b60507e7d7d4582ca99` |
| `dist/Shelfspace-SE-v0.2.0-beta.1.zip` | 12,792 bytes, SHA-256 `506500acc5cdbea0ec0c4e73c901abd7d3c2cedafb94ed8e54babb2d9e0f9db0` |
| `dist/SHA256SUMS.txt` | Checksums for these two local builds |
| `shelfspace-se:stage5d-reviewed` | Local Linux AMD64 image ID starts `67e986e81dad`, revision label `local-stage5d` |

The ignored build directory contains test XML, the upgrade harness and scan evidence. No local image ID represents a published registry digest. The local ZIP points to the future version tag. For a disposable local test set `SHELFSPACE_IMAGE=shelfspace-se:stage5d-reviewed` and skip the pull step. Release-only metadata and signed proofs await a real tagged build.

## G. Security review

- Reviewed Git candidates and reachable file content, deployment templates, both ZIPs, the executable archive (164 entries and 1,458 Python modules), Docker configuration and all 12 saved layers for application content. All 102 files under `/app` matched repository source bytes. No personal collection, private artwork, actual environment file, credential, user-specific build path or application database was identified in the reviewed outputs. Test IPs and invalid URL fixtures are synthetic. Third-party modules include upstream attribution, documentation examples, a public CA bundle, assembly public key tokens and embedded font data. Pattern scans are not a proof that arbitrary secrets are absent.
- A non-noreply author address exists in prior Git metadata. It is omitted here. Existing history was left intact. Review author privacy and the commit identity before publication. The public repository slug remains necessary for update discovery. No discovered confidential values are reproduced.
- Initial Docker packaging admitted generated Python bytecode with local paths through broad directory exceptions. Removed those exceptions, rebuilt and verified the result, and added a container validation check. Superseded scratch tags and their exported test archives were removed. No remote publication occurred. Do not distribute local build caches, working directories or validation logs. Use only reviewed release artifacts.
- The original Windows development environment produced 63 advisory rows across Pillow, pip and setuptools. That environment was left intact. The clean Windows build used Pillow 13.0.0, pip 26.3.1 and setuptools 84.2.1. `pip check` passed. `pip-audit` found no known vulnerabilities for the resolved clean Windows set or the pinned container Python set at scan time.
- Trivy 0.72.0 reported **53 high package rows, 16 CVEs, zero critical** on the feature baseline. The Debian snapshot update fixed CVE-2026-150246 in `login.defs` and `passwd`. The reviewed image has **51 high rows, 15 CVEs, zero critical, zero listed fixes**. No new high or critical package/CVE pair appeared. Fifty are marked affected and one fix deferred. The earlier historical assessment counted 47 rows against older data. See [assessment](SECURITY_ASSESSMENT.md) and local `build/scan/reviewed.json`. Recheck at release time and explicitly assess residual risk before deployment.
- The application container does not receive Docker socket access. The optional privileged updater remains a separate administrative decision. Builds accept public revision and version data. Registry credentials are limited to the publisher and passed through standard input. No real GitHub token, production credentials or NAS access were used for local release simulation.

## H. Outstanding work

1. Review this candidate, the prior author metadata and residual advisories. Check branch rules, restrict release-tag creation and verify Actions permissions, GHCR package linkage, write access and intended visibility. No directly comparable Neon Server release workflow was available for an independent comparison. The design addresses the requested trigger, namespace, permission, version and partial-failure safeguards.
2. Require green hosted validation including the Linux host-updater test. Verify both builds from one actual commit, signing identity, first GHCR push, anonymous pull, release assets and discovery on older compatible clients. A client which only understands historical edition tags cannot discover this first product release automatically.
3. The current beta number is unchanged. If it has already been distributed outside the audited tag history, decide whether to assign a fresh beta before release. Rebuild and retest after any version change.
4. Separately approve Stage 5E. Confirm the real host's Linux AMD64 runtime, Compose support, UID mapping, SQLite locks, free space, proxy, TLS, origin, private backup storage and recovery. Rehearse with disposable data first. [Future NAS runbook](STAGE_5D_RUNBOOK.md) and [update commands](INSTALL.md#update-or-recover) cover manual deployment. No live site, credentials or paths are assumed.

## I. Approval and integration instructions

**Proposed commands only.** Start PowerShell in the original `shelfspace` repository root. Run each block separately only after approval for that action. Stop on errors or unexpected output. The commands use sibling paths so they do not embed personal directories. The original worktree can remain on `feature/server-edition` throughout. The `build\windows` interpreter exists in the review worktree.

### 1. Review the uncommitted candidate

```powershell
Set-Location -LiteralPath ..\shelfspace-stage5d
$ErrorActionPreference = 'Stop'
function Invoke-ReviewedGit {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw 'Git operation failed. Stop and inspect.' }
}
$base = '04dcbea60c806c2503fb8d6964e0a0908500b001'
$oldMain = 'de5e546ab230af69b3bcb6f4701751a7453fc74b'
Invoke-ReviewedGit fetch origin --tags
Invoke-ReviewedGit worktree list
Invoke-ReviewedGit branch -vv
if ((Invoke-ReviewedGit rev-parse HEAD) -ne $base -or
    (Invoke-ReviewedGit rev-parse origin/feature/server-edition) -ne $base -or
    (Invoke-ReviewedGit rev-parse main) -ne $oldMain -or
    (Invoke-ReviewedGit rev-parse origin/main) -ne $oldMain) { throw 'Re-audit changed refs' }
Invoke-ReviewedGit status --short --untracked-files=all
Invoke-ReviewedGit diff --check
Invoke-ReviewedGit diff --stat main
Invoke-ReviewedGit diff HEAD
$newFiles = @('DESKTOP.md','INSTALL.md','STAGE_5D_REVIEW.md','release.py','tests/__init__.py','tests/test_product_release.py')
Get-Content -LiteralPath $newFiles -Encoding UTF8
$py = '.\build\windows\Scripts\python.exe'
& $py -m pytest -q
if ($LASTEXITCODE) { throw 'Tests failed' }
```

Review the author identity locally and choose an appropriate verified address or GitHub noreply identity before committing. The local scan and package outputs must stay ignored.

### 2. Prepare and commit the approved change

Remain in `shelfspace-stage5d` in the same shell. Review the staged diff before executing the last command. The quoted subject is the suggested commit message.

```powershell
Invoke-ReviewedGit switch -c integration/stage-5d
Invoke-ReviewedGit add -u -- .
Invoke-ReviewedGit add -- @newFiles
Invoke-ReviewedGit diff --cached --check
Invoke-ReviewedGit diff --cached --stat
Invoke-ReviewedGit diff --cached
Invoke-ReviewedGit commit -m "Consolidate Shelfspace Desktop and Server builds under one product release"
```

### 3. Validate the integration branch and fast-forward main

With push approval, publish the integration branch for CI first. Wait for required checks and review. If branch protection requires a PR, use that review process targeting `main` and skip the direct local integration and push below. Preserve the feature branch.

```powershell
$candidate = Invoke-ReviewedGit rev-parse HEAD
Invoke-ReviewedGit push -u origin integration/stage-5d
gh run list --workflow edition-validation.yml --commit $candidate
```

With explicit main integration and push approval, still in the same sibling worktree, use the following only if direct updates are allowed. This is a fast-forward because the original main tip is an ancestor. If anything moved, stop and reassess.

```powershell
Invoke-ReviewedGit fetch origin --tags
if ((Invoke-ReviewedGit rev-parse origin/main) -ne $oldMain -or
    (Invoke-ReviewedGit rev-parse main) -ne $oldMain -or
    (Invoke-ReviewedGit rev-parse origin/integration/stage-5d) -ne $candidate -or
    (Invoke-ReviewedGit status --porcelain)) { throw 'Baseline or checkout changed' }
Invoke-ReviewedGit switch main
Invoke-ReviewedGit merge --ff-only $candidate
Invoke-ReviewedGit push origin main
gh run list --workflow edition-validation.yml --commit $candidate
```

### 4. Tag only after main is green and publication is approved

For the PR route first fetch and switch this worktree to `main`, fast-forward it to `origin/main` and set `$candidate` to the reviewed PR result SHA. In either route ensure the tag is unused, the package namespace is available, and record any existing stable image digest. The following tag push starts publication automatically.

```powershell
Invoke-ReviewedGit fetch origin --tags
if ((Invoke-ReviewedGit branch --show-current) -ne 'main' -or
    (Invoke-ReviewedGit rev-parse HEAD) -ne $candidate -or
    (Invoke-ReviewedGit rev-parse origin/main) -ne $candidate -or
    (Invoke-ReviewedGit status --porcelain)) { throw 'Unexpected release tree' }
$v = & $py shelfspace/version.py product
if ($LASTEXITCODE -or $v -ne '0.2.0-beta.1') { throw 'Review the release version again' }
$tag = "v$v"
& $py shelfspace/version.py product --tag $tag
if ($LASTEXITCODE -or (Invoke-ReviewedGit tag --list $tag)) { throw 'Invalid or existing tag' }
Invoke-ReviewedGit tag -a $tag -m "Shelfspace $v" $candidate
Invoke-ReviewedGit push origin "refs/tags/$tag"
gh run list --workflow server-publish.yml --commit $candidate
```

### 5. Verify GitHub and GHCR

Wait until the matching tag run is listed. Remain in `shelfspace-stage5d`. Verify that the run displays the approved revision and the release is a prerelease. The previously recorded stable digest must remain unchanged. If no stable image existed, an absent `latest` is expected.

```powershell
$repo = 'ShaneM9/shelfspace'
$image = 'ghcr.io/shanem9/shelfspace'
$runs = gh run list --workflow server-publish.yml --commit $candidate --json databaseId,headBranch | ConvertFrom-Json
$runId = @($runs | Where-Object { $_.headBranch -eq $tag } | Select-Object -ExpandProperty databaseId)
if ($LASTEXITCODE -or $runId.Count -ne 1) { throw 'Identify the trusted tag run' }
gh run watch $runId[0] --exit-status
if ($LASTEXITCODE) { throw 'Release workflow failed' }
gh release view $tag --repo $repo --json tagName,isPrerelease,assets,url
$verify = (New-Item -ItemType Directory -Path "build\verify-$tag").FullName
gh release download $tag --repo $repo --dir $verify
if ($LASTEXITCODE) { throw 'Release download failed' }
$files = Get-ChildItem -LiteralPath $verify -File
if ($files.Count -ne 7) { throw 'Unexpected release contents' }
$lines = Get-Content -LiteralPath "$verify\SHA256SUMS.txt"
if ($lines.Count -ne 6) { throw 'Incomplete checksums' }
foreach ($line in $lines) {
    if (-not ($line -cmatch '^([a-f0-9]{64})  ([A-Za-z0-9._-]+)$')) { throw 'Invalid checksum record' }
    $hash = $Matches[1]
    $file = $Matches[2]
    if ((Get-FileHash -LiteralPath "$verify\$file" -Algorithm SHA256).Hash -ne $hash) { throw $file }
}
$manifest = Get-Content "$verify\release.json" -Raw | ConvertFrom-Json
$update = Get-Content "$verify\shelfspace-server-update.json" -Raw | ConvertFrom-Json
if ($manifest.tag -ne $tag -or $manifest.revision -ne $candidate -or
    $manifest.version -ne $v -or $update.version -ne $v -or $update.revision -ne $candidate -or
    $manifest.image -ne "$image@$($update.digest)") { throw 'Release metadata mismatch' }
$ref = $manifest.image
gh attestation verify "$verify\Shelfspace-$v-windows-amd64.exe" --repo $repo --source-ref "refs/tags/$tag"
if ($LASTEXITCODE) { throw 'Desktop proof failed' }
docker buildx imagetools inspect "$($image):$v"
if ($LASTEXITCODE) { throw 'Versioned image missing' }
docker buildx imagetools inspect $ref
if ($LASTEXITCODE) { throw 'Published digest missing' }
docker pull --platform linux/amd64 $ref
if ($LASTEXITCODE) { throw 'Image pull failed' }
gh attestation verify "oci://$ref" --repo $repo --source-ref "refs/tags/$tag"
if ($LASTEXITCODE) { throw 'Server proof failed' }
docker buildx imagetools inspect "$($image):latest"
```

Compare the displayed version-tag digest, Linux AMD64 manifest, OCI revision, updater metadata and extracted Compose image. Confirm public pull from an unauthenticated client before announcing availability. See [release verification](RELEASING.md#verify-before-recommending-an-upgrade) for the stable procedure. This completes release verification only. Stage 5E needs separate authorisation.

## J. Rollback strategy

- **Consolidation** — Before integration, leave the review worktree in place and continue using the unchanged original. If only the temporary branch has been pushed, leave main untouched. After a published fast-forward, use a reviewed corrective PR restoring the last approved product tree. Reverting just the final packaging commit would retain six feature commits. Preserve intervening work, branches and history. Never force-push.
- **Desktop** — Exit, preserve the failed profile, restore the complete pre-upgrade copy separately and use its matching executable and account. Check artwork, lists, preferences and progress. A database-only snapshot does not recover the whole profile.
- **Server** — Stop writes and preserve the failed profile. Restore the matching previous image digest, private environment, Compose configuration and complete verified profile into a separate directory with correct UID and permissions. Confirm health, sessions, owner access, art and data before reopening service. The optional updater has separate interrupted-install recovery.
- **Failed build** — Stop publication, inspect logs, checksums and protected tag. Retry only for a verified transient failure with unchanged inputs and no partial output. Fix code by review and assign a new version. Never move an existing release tag.
- **Partial publication** — Keep the previous stable image. Record actual package and release state, suspend recommendations and avoid retagging an occupied version. If only stable promotion failed, verify the signed digest and latest stable version before separately authorising promotion. Otherwise publish a fresh corrected version. See [failure recovery](RELEASING.md#failure-recovery).
- **Future NAS failure** — Keep the original system available throughout rehearsal. Isolate the failed deployment, preserve logs securely, restore the prior route and matching backup on verified storage, check integrity and obtain approval before resuming writes. Changes made after a restored backup may require separate recovery.
