# Stage 5C.1 · Software Updates

Both editions discover public releases from ShaneM9/shelfspace through GitHub's Releases API. The source is shown in **Settings → Software Updates**. Desktop lists Windows AMD64 releases and links to the executable, release notes and publisher provenance. Installation of a Desktop update is manual. Server uses Linux AMD64 images in ghcr.io/shanem9/shelfspace. Standard Compose deployments can check for updates and use the [manual update procedure](SERVER_EDITION.md#updates-and-rollback).

Stable is the default and accepts stable releases. Beta also accepts tagged prereleases, ordered using SemVer. Switching channels never offers an older installed version. Development is reserved. Server checks are manual by default and can run every 6 hours, daily or weekly. Automatic download is optional and every installation requires owner confirmation. Anonymous requests are bounded and rate-limited. The last successful check survives recreation. The current result is refreshed from the source. Settings can dismiss the indicator for a particular version.

## Release contracts

| Edition | Tag | Required assets |
| --- | --- | --- |
| Desktop | `v<product-version>` | Shelfspace-&lt;version&gt;-windows-amd64.exe, SHA256SUMS.txt, shelfspace-desktop-provenance.sigstore.json |
| Server | `v<product-version>` | `Shelfspace-SE-v<version>.zip`, shelfspace-server-update.json and shelfspace-server-provenance.sigstore.json |

A single [product release](RELEASING.md) serves both clients. Discovery still accepts historic `desktop-v` and `server-v` tags for the appropriate edition. Older installations require a manual first upgrade, including a separately managed host updater and its matching source modules. Keep the original trust root and repository identity checks. The publishing workflow remains `server-publish.yml` because its path is verified by the host.

The Server JSON schema uses numeric format and updater_protocol fields, both set to 1. The edition is server, platform is linux/amd64, and channel follows the SemVer suffix. It includes version, repository (untagged GHCR name), digest (sha256 plus 64 lowercase hexadecimal characters), revision (40-character Git commit), notes_url (the matching GitHub release), and four-digit min_profile_schema and max_profile_schema bounds. These bounds describe the installed profile revisions accepted by that release. The publish workflow sets the upper bound from the tested build and uses 0004 as the migration floor. Review the bounds whenever migration support changes.

GitHub must report completed assets and their SHA-256 digests. The Server catalogue checks the manifest bytes, anonymously resolves the OCI digest and checks the Linux AMD64 platform and image labels. Discovery establishes availability and compatibility. Before downloading or activating an image, the host additionally verifies the release's Sigstore bundle with a separately provisioned trust root, the repository's numeric ID, publisher workflow, source tag, source commit and image digest. The signed release must come from a GitHub-hosted runner. See [GitHub's attestation verification guide](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/verify-attestations-offline).

## Provision the optional host updater

Verify these prerequisites on the actual host before selecting any paths. The host needs Linux AMD64, Python 3.11+, the Docker daemon on its conventional Unix socket, Docker Compose v2 and a current GitHub CLI supporting attestation verification. Install the existing pinned Server Python requirements into a dedicated virtual environment for the updater. The app already shares profile and release code with the updater. GitHub CLI provides publisher verification without adding a signature implementation to Shelfspace.

1. Complete the [first production installation](SERVER_EDITION.md#fresh-docker-installation) using an approved pinned GHCR digest. Retain a verified independent stopped-profile backup.
2. Use source files from the verified release commit or its source archive. Put the updater code, virtual environment, Compose and environment files in administrator-managed locations. Use canonical absolute paths. All ancestor directories must be root-owned and unavailable for writing by other users. The profile directory itself belongs to UID/GID 10001 and should be mode 0700. Its immediate parent must be root-owned. The profile must be a directory below a Linux filesystem mount, with no nested mounts, special files, symlinks or hard links. Create a separate persistent root-only state directory with mode 0700 and a separate root-owned socket directory with mode 0755. Keep the Unix socket path short.
3. As the host administrator, obtain the numeric ID from the public repository API and verify it against the intended GitHub project. Obtain the trust root independently with the installed GitHub CLI. Refresh this root from the same trusted CLI before it expires or rotates. Example commands using administrator-selected paths:

   ~~~sh
   curl --fail --silent --show-error https://api.github.com/repos/ShaneM9/shelfspace
   gh attestation trusted-root --hostname github.com > "$UPDATER_CONFIG_DIR/trusted_root.jsonl"
   chmod 0600 "$UPDATER_CONFIG_DIR/trusted_root.jsonl"
   "$UPDATER_PYTHON" -m pip install -r requirements-server.txt -c requirements-container.txt
   ~~~

4. Use the supplied compose.updater.example.yaml together with compose.yaml and any approved override files. Set SHELFSPACE_UPDATER_SOCKET_PATH in the protected .env file. Use an explicit project name consistently. Compose must keep the fixed shelfspace service, non-root UID/GID, read-only root, dropped capabilities and the existing writable profile bind. The socket directory is mounted read-only in the app. Provider settings, URLs, proxy configuration and resource limits remain in the operator's Compose configuration.
5. Create a root-owned mode 0600 JSON file with these fields. Replace the example paths and the zero repository ID with verified host values. For the official source, repository can be omitted.

   ~~~json
   {
     "project": "shelfspace",
     "project_dir": "/verified/admin/shelfspace",
     "profile_dir": "/verified/volume/shelfspace-profile",
     "state_dir": "/verified/backup/update-state",
     "socket_dir": "/verified/runtime/shelfspace",
     "trusted_root": "/verified/admin/trusted_root.jsonl",
     "repository": "ShaneM9/shelfspace",
     "repository_id": 0,
     "env_file": "/verified/admin/shelfspace/.env",
     "compose_files": [
       "/verified/admin/shelfspace/compose.yaml",
       "/verified/admin/shelfspace/compose.updater.example.yaml"
     ]
   }
   ~~~

6. Run the protected command with the host's supported, supervised restart mechanism. Ensure the daemon receives a trusted executable search path and its own home directory. A root shell can first validate it in the foreground. Recreate the app once with the socket override and confirm **Host updater Connected** while signed in.

   ~~~sh
   "$UPDATER_PYTHON" /verified/admin/source/host_updater.py --config "$UPDATER_CONFIG_DIR/updater.json"
   ~~~

   With the approved image already pulled, use a separate host shell in the Compose project directory to connect the app to the socket. Use the same explicit project name and preserve all approved override files.

   ~~~sh
   docker compose -p shelfspace -f compose.yaml -f compose.updater.example.yaml \
     up -d --no-deps --no-build --pull never shelfspace
   ~~~

The host updater is a privileged trust boundary. It can access the Docker daemon, so compromise of its code, service account or dependencies can compromise the host. The Unix socket is local, mounted read-only and accessible to the application's provisioned group. It accepts status, download and install requests with edition-scoped versions and channels. Enabling the socket trusts the application process to enforce browser authentication, CSRF and password confirmation. A compromised app process could request approved signed updates or deny service. Container isolation does not replace protection of the root-owned updater, service configuration, credentials and release workflow.

### Forks

Set SHELFSPACE_UPDATE_REPOSITORY to the intended GitHub owner/name in the Desktop launch environment or Server Compose environment. For host installation, provision the same repository and its numeric ID in the updater JSON. Forks publish using the same release contract and provenance policy. Their images must use the matching ghcr.io/owner/repository. The Settings source is informational. Local and unofficial installations are never silently replaced. The host updater requires an administrator-approved existing digest from the selected repository and a compatible, newer release. Public discovery and installation use anonymous release and registry access. Private images or private release catalogues use the documented manual Compose path with protected host credentials.

## Install and recover

The web app requires the authenticated owner, same-origin and CSRF checks, the current owner password and explicit confirmation. Transfer and legacy restore share the profile's exclusive request guard with installation. The updater records maintenance in its socket directory, then independently checks the release and pulls it before gracefully stopping the old container. It checks usable space, locks the stopped profile, verifies a complete profile copy and retains the prior image and effective Compose configuration. It recreates only the designated service, runs production startup and migrations, and verifies health and the actual installed version. The browser reports operation stages and retries reconnection for a bounded interval. The updater continues independently if the browser closes.

On failed startup, migration or health verification, the updater attempts recovery with the previous image and the verified stopped profile. It preserves the failed version's profile when it must replace the directory. Reopening the updater after interruption resumes recovery from its persistent journal or reports failure before activation. The journal, active-image.json override and backups live outside the application profile. During host review, preserve these files and run Compose with the same project and configured override files. The saved Compose configuration can contain provider-related values. Keep state and backups private.

The browser shows the last 20 completed operations. Complete pre-update backups and failed profile copies are retained without automatic deletion. Set a host retention policy appropriate for storage capacity and keep at least one tested prior copy and a separate off-device backup. After a successful update, rolling back to an older image requires restoring its compatible profile. Export or separately back up any changes made since the update and agree to potential loss of those changes before proceeding.

If Settings reports **Automatic recovery needs host administrator attention**, inspect the host journal and Compose configuration, keep both profiles, and stop the service before moving any directories. Correct configuration drift and restart the updater to retry recovery. If recovery remains blocked, use the [complete-profile recovery procedure](SERVER_EDITION.md#complete-backup-and-recovery) with a verified backup restored to a new profile. Check the previous digest, health, collection and owner sign-in before resuming normal use.

To disable the updater, disable automatic downloads in Settings and wait for the active operation to finish or complete offline recovery. Copy the currently healthy digest from the managed service into the protected .env. Stop the host supervisor, remove the socket override from the service's Compose invocation and recreate the same service by digest. Preserve the journal and verified backups until a manual restore has been rehearsed.

## Validation and Stage 5E

Changes are in the shared update catalogue, update routes, socket client, Settings templates and frontend, OwnerStore confirmation and production scheduling, the optional host daemon and Compose example, the product publisher and reusable validators and automated tests. Existing production container validation and Trivy scanning remain in the release workflow. Review the inherited operating-system findings in the [Stage 5C security assessment](SECURITY_ASSESSMENT.md).

The integration test uses disposable local images, an older profile schema and a deliberately unhealthy image. It exercises the real Linux Docker replacement and automatic rollback path with fixture discovery and a local image adapter. The attestation policy is tested separately. Live signed GitHub/GHCR releases, production publishing permissions, actual UGOS facilities, NAS filesystem semantics and NAS power-loss recovery require verification before enabling the updater on the target hardware. There is no dependency on any particular UGOS directory, address or service supervisor. Keep manual Compose deployment available during Stage 5E.



| Local validation | Result |
| --- | --- |
| Windows regressions | 106 pytest tests passed. |
| Linux regressions | 65 tests passed across discovery, updater state and provenance policy, Server production security, Transfer and versions. |
| Builds and browser | Windows PyInstaller executable and Server source ZIP built. Edge smoke passed on both builds, including simulated Server update reconnection. |
| Production Docker | Image built and the full Stage 5C container smoke passed. |
| Host lifecycle | Disposable Linux Compose images passed the schema migration, health and version verification, automatic recovery after migration and health failures, and artwork and owner session preservation. |
| Workflow and Compose | Actionlint, JavaScript syntax, and both manual and updater-enabled Compose configuration checks passed. |
