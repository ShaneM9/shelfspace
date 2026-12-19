# Server Edition container security assessment

## Stage 5D rescan · 19 December 2026

Trivy 0.72.0 on Linux AMD64 reported 53 high package findings across 16 CVEs on the starting image. Updating the Debian snapshot to `20261219T120000Z` resolved CVE-2026-150246 in `login.defs` and `passwd`. The candidate has 51 high package findings across 15 CVEs, 50 marked affected and one fix deferred. No critical findings, listed high fixes or new high/critical package findings remained. This comparison covers the scanner database at test time. Rebuild and scan on every release. Review unresolved vendor advisories before deployment.

## Historical assessment

Reviewed 15 December 2026. The Trivy 0.72.0 Linux AMD64 scan reproduced **47 high-severity package findings across 11 distinct CVEs**, with zero critical findings and zero high-severity fixes available for the installed packages. This includes 46 findings marked affected and one marked fix deferred. Each affected binary package is counted separately when Debian maps a single source-package CVE to several packages. Debian Trixie status was checked against the linked vendor advisories. The assessment applies to the pinned image and its documented single-owner private LAN deployment.

## Installed package inventory

| Binary packages | Installed version | Findings per package | Advisories |
| --- | --- | --- | --- |
| `bsdutils` | `1:2.41.5-0+deb13u1` | 4 affected | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 |
| `libblkid1`, `liblastlog2-2`, `libmount1`, `libsmartcols1`, `libuuid1`, `mount`, `util-linux` | `2.41.5-0+deb13u1` | 4 affected each | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 |
| `login` | `1:4.16.0-2+really2.41.5-0+deb13u1` | 4 affected | CVE-2026-76642, CVE-2026-78408, CVE-2026-78409, CVE-2026-78410 |
| `libncursesw6`, `libtinfo6`, `ncurses-base`, `ncurses-bin` | `6.5+20250216-2` | 1 affected each | CVE-2025-69720 |
| `libsqlite3-0` | `3.46.1-7+deb13u2` | 3 affected | CVE-2026-119373, CVE-2026-119374, CVE-2026-119379 |
| `libsystemd0`, `libudev1` | `257.13-1~deb13u1` | 1 affected each | CVE-2026-16742 |
| `libacl1` | `2.3.2-2+b1` | 1 affected | CVE-2026-54369 |
| `perl-base` | `5.40.1-6+deb13u1` | 1 fix deferred | CVE-2026-9538 |

## Reachability and remediation

Vendor `no-dsa` means Debian currently lists no dedicated stable security advisory. A fix in unstable or upstream does not establish a supported fix for the pinned Trixie package. The recommendations below concern temporary operation on a trusted LAN. Approval belongs to the release operator.

| Advisory | Vendor remediation | Shelfspace usage, exposure and temporary mitigation |
| --- | --- | --- |
| [CVE-2025-69720](https://security-tracker.debian.org/tracker/CVE-2025-69720) | Trixie affected, no DSA. Fixed upstream in the ncurses 2025-12-13 patch set. | The `infocmp` utility is present. The web server and offline password prompt do not run it or process supplied terminfo with it. Exposure requires running the utility on crafted terminal data. Leave it out of operator workflows and take the supported ncurses update when available. |
| [CVE-2026-119373](https://security-tracker.debian.org/tracker/CVE-2026-119373) | Trixie affected, no DSA. Upstream SQLite 3.54.0 contains the fix. | SQLite is in active use and FTS5 is compiled in. Search uses ordinary tables and parameterised queries. The affected prefix `MATCH` and FTS5 row-ID merge are outside those calls. Archive intake is owner-only and checks the expected schema before traversing tables. Keep archives to known sources and prioritise a supported SQLite update. |
| [CVE-2026-119374](https://security-tracker.debian.org/tracker/CVE-2026-119374) | Trixie affected, no DSA. Upstream SQLite 3.54.0 contains the fix. | The affected FTS5 index deletion requires an FTS5 table. The app uses SQLite secure deletion during Transfer sanitisation after exact schema validation; its approved schema contains no virtual tables. Legacy ZIP restore now also compares a read-only, untrusted schema before integrity and reference checks. Imported SQLite is still native input. Limit imports to trusted sources and prioritise the SQLite update. |
| [CVE-2026-119379](https://security-tracker.debian.org/tracker/CVE-2026-119379) | Trixie affected, no DSA. Upstream SQLite 3.54.0 contains the fix. | The SQLite session extension is compiled in. Shelfspace uses the online backup API and accepts whole collection snapshots; it has no changeset ingestion or session-extension API calls. Deploy the supported SQLite update when available. |
| [CVE-2026-16742](https://security-tracker.debian.org/tracker/CVE-2026-16742) | Trixie affected, no DSA. | This concerns the optional systemd-homed service. It is absent in the image. Waitress is the application process and Docker's init handles signals. Keep systemd-homed outside the container and update the libraries with the base. |
| [CVE-2026-54369](https://security-tracker.debian.org/tracker/CVE-2026-54369) | Trixie affected, with a point-release update anticipated by Debian. ACL 2.4.0 contains upstream fixes. | The image has the ACL library. Shelfspace uses ordinary file operations and no pathname ACL calls as a privileged user. The documented backup uses trusted, stopped-profile tar archives without ACL options. Avoid privileged ACL updates on attacker-controlled paths and take the point release. |
| [CVE-2026-76642](https://security-tracker.debian.org/tracker/CVE-2026-76642) | Trixie affected, no DSA. Debian unstable contains a fix from util-linux 2.42.3-1. | The reported paths involve mount helpers and privileged post-hooks. Shelfspace never mounts a filesystem. Docker performs the predefined host bind mount. The image clears setuid and setgid bits from inherited tools, and Compose drops all capabilities and applies no-new-privileges. Keep those restrictions and update util-linux when supported. |
| [CVE-2026-78408](https://security-tracker.debian.org/tracker/CVE-2026-78408) | Trixie affected, no DSA. Debian unstable contains a fix from util-linux 2.42.4-1. | `nsenter` is present. Shelfspace does not join host namespaces or migrate processes between cgroups. Avoid using privileged `nsenter --join-cgroup` against the service. The Compose service has no Docker socket, host PID namespace or added capabilities. Take the supported update. |
| [CVE-2026-78409](https://security-tracker.debian.org/tracker/CVE-2026-78409) | Trixie affected, no DSA. Debian unstable contains a fix from util-linux 2.42.3-1. | A restricted mount using `X-mount.subdir` is the affected path. Production uses a fixed Docker bind mount with one configured source. The web app cannot create mounts, and the container has no mount capabilities. Keep that configuration and update the runtime and host packages through their respective supported channels. |
| [CVE-2026-78410](https://security-tracker.debian.org/tracker/CVE-2026-78410) | Trixie affected, no DSA. Debian unstable contains a fix from util-linux 2.42.4-1. | Exposure requires an authorised restricted bind mount with privileged ownership or mode changes. Shelfspace never invokes mount and accepts no client-controlled mount source. Use an administrator-owned profile parent, no capabilities and no setuid helpers. Update util-linux when supported. |
| [CVE-2026-9538](https://security-tracker.debian.org/tracker/CVE-2026-9538) | Trivy fix deferred. Debian postponed a stable Perl update while upstream regressions are evaluated. | The image contains base Perl. A runtime check confirmed `Archive::Tar` is absent. Shelfspace Transfer and legacy restore use Python's ZIP reader. The stopped-profile backup uses GNU tar. Keep the affected Perl module outside the image and update the base package through Debian. |

The container check observed SQLite 3.46.1 with FTS5 and SESSION enabled, no `systemd-homed`, and no Perl `Archive::Tar`. The Compose-equivalent run had no effective capabilities, no-new-privileges enabled and seccomp active. The finalisation adds setuid and setgid clearing at image build time and moves the legacy ZIP schema comparison ahead of SQLite integrity traversal. Both changes are defence in depth. The underlying affected packages remain visible in scans.

**Recommended disposition:** record temporary acceptance for the exact scanned digest, owner-only imports from known sources, a private backend and the supplied non-root Compose restrictions. Require a fresh review before enabling a different access model, adding SQLite extensions or consuming third-party archives. Track vendor fixes and re-evaluate before each Server release. Release automation reports every high and critical match, keeps the full Trivy JSON artifact, and blocks every critical finding and every high finding with a listed fix. There is no per-CVE ignore list. A newly reported high finding without a fix still needs human assessment before tagging.

## Repeatable image maintenance

1. Check the Debian tracker and Python package advisories. Resolve the current official Python 3.11 Trixie slim index digest and confirm it includes the Linux AMD64 manifest.

   ```bash
   docker buildx imagetools inspect python:3.11-slim-trixie
   ```

2. Update the `FROM` digest in `Dockerfile` and choose a dated `DEBIAN_SNAPSHOT` that includes the published stable corrections. Retain Debian signature verification. Update the affected direct and transitive pins in `requirements-container.txt` and keep the shared requirements compatible. The build installs wheels and runs `pip check` before removing build tooling.
3. Build, test with disposable profiles, and scan the exact resulting image. Keep the full JSON with the candidate digest.

   ```bash
   docker build --pull --platform linux/amd64 -t shelfspace-se:review .
   python -m tests.container_smoke shelfspace-se:review
   mkdir -p dist
   docker save shelfspace-se:review --output "$PWD/dist/shelfspace-image.tar"
   docker run --rm \
     --mount "type=bind,source=$PWD/dist/shelfspace-image.tar,target=/scan/image.tar,readonly" \
     aquasec/trivy:0.72.0@sha256:cffe3f5161a47a6823fbd23d985795b3ed72a4c806da4c4df16266c02accdd6f \
     image --no-progress --input /scan/image.tar --scanners vuln --severity HIGH,CRITICAL \
     --format json > dist/shelfspace-trivy.json
   ```

4. Compare the CVE inventory to this review, confirm patched versions from the built image, and repeat the Windows regressions if changing shared dependencies. For unresolved findings, record the exposure, mitigation, owner and re-review trigger. Advance only the Server Edition version for a container-only security release. Use the [release procedure](RELEASING.md) once the candidate is approved.
