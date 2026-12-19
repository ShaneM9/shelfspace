# Stage 5C completion report

> Historical report. See [current release instructions](RELEASING.md) and [Transfer compatibility](TRANSFER.md) for today’s version and schema policy.

## Baseline

Work started on the clean `feature/server-edition` branch at `7fcb9a30076bdc873e06d46e25550e09a970bd53`. This commit is the recoverable pre-5C baseline. All 65 Windows tests passed before changes. GitHub reported success for the [existing edition-validation run at that commit](https://github.com/ShaneM9/shelfspace/actions/runs/49567611121).

| Audited area | Findings |
| --- | --- |
| App and launchers | Desktop and SE shared a Flask factory, Jinja, SQLAlchemy and Waitress. The SE source launcher enforced loopback. The factory trusted localhost Host values and used CSRF tokens and origin checks. There was no production account or role boundary. |
| Collection and Transfer | The profile lock permits one process. SQLite uses WAL, foreign keys and Alembic migrations. Current revision is 0006. Transfer coordinates profile requests, validates ZIP and SQLite in staging, and uses a durable marker and verified recovery backup during replacement. Legacy ZIP remains independent. |
| Local assumptions | Browser Exit applies to Desktop. File uploads, metadata, file delivery, full-collection downloads and maintenance were intended for a trusted local operator. These now sit behind the production owner gate. |
| Secrets | Desktop uses OS Keyring and SE can read provider credentials from process configuration. Credentials do not belong in Transfer archives. Production adds a separate owner store and optional read-only provider secret files. |
| Platform | Windows launcher and packaging remain separate. The profile lock uses POSIX file locking on Linux. Python wheels, package functions and the SQLite schema are shared across the runtime. |

## Authentication and network boundary

Production is an explicit `server.py serve` command. `init` provisions the single owner offline while holding the profile lock. The owner is the only administrator. The gate requires that authenticated principal for every private route, including artwork, collection views, analytics, provider searches and settings, imports, downloads and maintenance. Only whitelisted application assets, sign-in and the minimal health endpoint are public. Desktop and the SE loopback preview keep their local flow. A provisioned production profile cannot be opened in either unauthenticated launcher.

Werkzeug scrypt stores a salted owner password hash in `security.sqlite3`. The same file stores a generated signing key, a persistent rate-limit budget and hashes of opaque session tokens. Login clears the previous session and CSRF state. The absolute default session lifetime is eight hours. Logout revokes that server-side session. Authenticated password change invalidates all old sessions and issues a new session. Offline `reset-password` also rotates the signing key. Password verification is serialised per profile with eight failures allowed in a five-minute window. All state changes require same-origin browser evidence and the session's CSRF token. Authentication and account updates stay outside both collection restore formats.

The public URL fixes the allowed browser authority and origin. HTTPS mode requires one named immediate proxy IP to supply only `X-Forwarded-Proto`. An untrusted connection cannot change its effective scheme or host using forwarded headers. HTTPS enables Secure cookies and HSTS, and all owner cookies are HttpOnly and SameSite=Strict. Production responses retain the shared CSP and add framing, permissions and private-cache restrictions. Server startup keeps debugging and Waitress tracebacks disabled. See the [production configuration and private HTTPS example](SERVER_EDITION.md#lan-access-and-https). [Waitress proxy settings](https://docs.pylonsproject.org/projects/waitress/en/stable/arguments.html)

## Runtime, storage and resource limits

| Path or setting | Role |
| --- | --- |
| `/app` | Replaceable code, static assets and migrations. Read-only in Compose. |
| `/var/lib/shelfspace` | One required persistent profile mount. Collection SQLite database and WAL, artwork, preferences, owner SQLite database, backups, migration snapshots, Transfer marker and staging, catalogue index and bounded application logs. |
| `security.sqlite3` | Independent owner and session state. The service refuses a missing owner or collection database. `init` is the explicit operation that can create a collection. Back up the owner database with restricted access. |
| External Compose settings and provider secrets | Kept outside collection archives and image layers. Optional provider secret files are read by the backend. |
| UID/GID 10001 | The non-root container identity owns the Linux profile directory. The app verifies the profile before opening its listener. |

Waitress runs one process and four threads with a 16-connection cap and bounded header/body buffering. The image puts Waitress disk spooling and Transfer staging on the profile volume. The configurable upload limit defaults to 768 MiB plus allowed multipart overhead. The 768 MiB Transfer archive cap, decompression limits, disk checks, image and SQLite limits, session-bound previews, verified recovery ZIPs and expiry remain in place. The application may finish a request that started before session expiry. Finishing a preview or downloading its result later requires a valid original session. Discarded credentials and sessions do not affect the collection. Authentication happens after any Waitress or upstream buffering, so keep the backend private and set proxy limits for request bodies, time and concurrent uploads. The Compose memory limit is 2 GiB on the intended 8 GiB host.

The runtime acquires the existing profile lock, processes pending Transfer recovery and applies checked Alembic migrations before readiness. The health endpoint exposes only readiness. SIGTERM stops new accepts and lets in-flight work drain for up to approximately 90 seconds. Compose allows 100 seconds. If the process stops before Transfer commit, restart can restore the verified previous collection. Filesystem or NAS power-loss behaviour is still subject to Stage 5D testing.

## Image, Compose and distribution

The Linux AMD64 Dockerfile pins the official Python 3.11 Debian Trixie slim image digest, a dated Debian security patch snapshot and the Python dependency closure. The image build installs no extra application or OS packages, then removes package build tools from the runtime. Pillow 13.0 is locked for the container after image scanning identified fixes in it. Trixie also carries fixes for the SQLite and zlib advisories flagged against Bookworm. [Debian SQLite advisory](https://security-tracker.debian.org/tracker/CVE-2025-7458) [Debian zlib advisory](https://security-tracker.debian.org/tracker/CVE-2023-45853) There are no new application dependencies. The host Desktop and source dependency range still accepts compatible Pillow 12 versions. The Docker allowlist excludes local profiles, archives, virtual environments, desktop credentials and packaging, executables, environment files and test fixtures. The upstream base image supports ARM64, but Shelfspace only validates and targets AMD64 here.

Compose uses one service, a required bind mount, a numeric non-root user inherited from the image, a read-only root, dropped Linux capabilities, `no-new-privileges`, a bounded temporary filesystem, and restart and health policies. Local builds use `compose.build.yaml`. Both deployment and development share the same service definition. The service requires neither external databases nor other containers.

Edition validation keeps the independent Windows executable job and source SE check. The reusable Linux container job tests the real image and retains the full high/critical Trivy report, including findings without fixes. It blocks critical findings and fixable high findings. Desktop and Server publishing now use independent versions in `shelfspace/version.py`. The `desktop-v*` and `server-v*` tag workflows require the exact edition version and a commit on the main lineage. Desktop attaches the tested Windows AMD64 executable and its SHA-256 checksum to a GitHub Release and flags prereleases. Server publishes the tested Linux AMD64 image to `ghcr.io/shanem9/shelfspace:<version>` and records the pushed digest. Only the final publishing jobs receive write access. See the [release guide](RELEASING.md) for credentials, commands and image conventions.

## Updates, rollback and recovery

Follow the [deployment and recovery guide](SERVER_EDITION.md#updates-and-rollback). Stop Shelfspace before making a complete archive of the persistent profile. Back up deployment configuration and secrets separately in protected storage. Use an explicit version or image digest, then verify sign-in, collection data, artwork and analytics after recreation. If the old image cannot read the migrated schema, start it with a separate restored copy of the pre-update profile. That copy cannot include writes made after its backup. The migration snapshot and the application Transfer/ZIP archives have narrower recovery scopes. A complete restore preserves account and collection together. Reset the owner password offline after a potentially compromised or stale security-state restore.

## Files and verification

- `shelfspace/production.py`, `server_policy.py`, `server_security.py` and `server.py` implement production mode, offline provisioning, recovery, network policy, login, logout and password change. Shared app, Transfer and provider settings integrate with the owner boundary. The Windows spec excludes production modules.
- `Dockerfile`, `.dockerignore`, `compose.yaml`, `compose.build.yaml`, `.env.example` and `requirements-container.txt` define the build and deployment inputs.
- The GitHub workflows separate validation from publishing. `tests/test_server_production.py` exercises the security boundary. `tests/container_smoke.py` exercises the production image with disposable Docker volumes and loopback test ports.
- [Server Edition](SERVER_EDITION.md), [Transfer](TRANSFER.md), [database notes](DATABASE_SCHEMA.md) and [development status](DEVELOPMENT_STATUS.md) document use and compatibility.

| Verification | Result |
| --- | --- |
| Windows pytest | All 80 tests passed, including the 65 baseline tests and 15 production security tests. |
| Windows Desktop | The PyInstaller build succeeded. Full Edge smoke passed from Desktop source, the packaged executable and the extracted SE loopback ZIP, including Transfer and legacy ZIP. |
| Production browser | Edge completed owner login, Transfer export, upload and confirmation, and logout on a disposable production profile. |
| Linux tests | The production and Transfer test suites both ran in Docker on Linux AMD64. All 40 selected tests passed. |
| Linux container | Built the Docker image. Compose configuration, bind-mount provisioning, startup and health checks passed on a disposable profile. Disposable-volume smoke passed non-root runtime, missing/inaccessible storage refusal, offline provisioning, HTTP protection, restart/recreation persistence, profile lock, both Desktop/SE Transfer directions, abrupt-activation recovery, migration success and rollback on failure, graceful stop, complete backup restoration into a replacement volume, and Waitress tests for trusted and untrusted proxy peers. |
| Image scanning | Trivy found 0 critical and 0 fixable high-severity findings after updating the base, applying its dated security snapshot, updating Pillow and removing runtime build tools. The unfiltered high/critical scan reported 47 high-severity findings without an available fix in the scanned package set, including one deferred by the vendor. |
| Remote and NAS | The pre-5C GitHub workflow run was verified. Actionlint passed on the original Stage 5C workflow files. The new workflows and GHCR push have not executed on GitHub. No release, tag, push or repository setting was changed. Actual UGOS deployment, ARM64 and NAS power-loss behaviour remain unverified. |

Repeat the key container tests from the project checkout:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
docker build --platform linux/amd64 -t shelfspace-se:stage-5c .
docker compose -f compose.yaml -f compose.build.yaml config --quiet
python -m tests.container_smoke shelfspace-se:stage-5c
python -m PyInstaller --noconfirm Shelfspace.spec
```

Run the executable build on Windows. In addition to automated tests, verify HTTPS from an authorised client through the intended local TLS proxy before turning on LAN-wide access. Container smoke verifies forwarded-scheme handling with distinct Linux TCP peers. It does not operate a production TLS proxy or exercise certificate distribution. Scope the host firewall, check proxy timeouts and upload space, and verify a restored complete backup on separate storage before moving a real collection.

## Recommended Stage 5D sequence

1. Choose private NAS application and backup paths. Give the application directory to UID/GID 10001 and verify its filesystem locking and write permissions.
2. Deploy a validated AMD64 image by digest with a LAN firewall boundary and trusted TLS. Verify browser certificate trust, backend isolation, owner login, readiness and update/restart behaviour with synthetic data.
3. Schedule a stopped-container backup to a separate HDD-backed destination and maintain an independent copy off the NAS. Verify a restore on a separate profile.
4. Export from Desktop and validate the Transfer preview on the NAS. Check the restored collection, artwork, progress and analytics. Keep the original profile and the verified backups until acceptance.

## Release-readiness finalisation

[Stage 5C.1](STAGE_5C_1.md) adds edition-aware update discovery and documents the optional authenticated host updater. Follow its validation and deployment prerequisites before enabling installation from the browser.

- Desktop and Server can release independently. Both are currently `0.2.0-beta.1`. Each workflow rechecks the remote tag before publication. GitHub currently reports a public repository with `main` as default, and the previous validation succeeded. Confirm Actions policy, tag protections and actual GHCR package access before the first publish.
- The [security assessment](SECURITY_ASSESSMENT.md) maps all 47 high findings to 11 advisories, installed binaries, vendor status and application exposure. The image clears inherited setuid and setgid modes. Legacy ZIP restore now checks the expected schema with trusted schema disabled before SQLite traverses archive contents. Current normal and prior-revision backups remain supported.
- The [Stage 5D runbook](STAGE_5D_RUNBOOK.md) covers offline provisioning, permissions, TLS, digest deployment, stopped-profile backups and rehearsal on a disposable NAS profile.
- Final validation results are recorded below. Release workflow execution, package visibility review, acceptance of residual LAN risk and verification on the actual UGREEN host remain outstanding.


| Release-readiness verification | Local result |
| --- | --- |
| Windows regressions | 87 pytest tests passed. Desktop source and packaged Edge smoke passed. The release executable's PE metadata reports `0.2.0-beta.1` and the prerelease flag. Its `SHA256SUMS.txt` passed GNU `sha256sum --check`. |
| Source archive and Linux | Extracted SE ZIP browser smoke passed. On the Linux AMD64 production candidate, 46 security, Transfer and version tests passed, plus the legacy ZIP schema-order regression. Docker Compose configuration and the full container lifecycle smoke passed, including cross-edition transfer, restart and recreation, migration failure, interrupted activation recovery and complete-profile restore. |
| Image assessment | Tested local image ID `sha256:9e30267cdcec4a9a36679294b269aab50703b9fdaab605dc8657c9ae25f9b284`. The unfiltered high/critical scan reproduced 47 high package findings across 11 CVEs and zero critical or fixable high findings. The deployment digest will come from the registry after publication. |
| GitHub workflows | Actionlint passed the four validation and publishing workflow files. GitHub Actions publication and package permissions are awaiting verification by a release maintainer. |

Before creating release tags, confirm repository and GHCR permissions, review the current candidate scan and record the proposed LAN risk acceptance. Before moving the real collection, validate the UGREEN bind paths and UID/GID, HTTPS proxy and certificate trust, and an independent stopped-profile backup and restore.
