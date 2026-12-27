# Shelfspace: Server Edition

Shelfspace SE runs the shared collection manager in a browser. The same collection, artwork, analytics, lists, wishlists and [Shelfspace Transfer](TRANSFER.md) are available in both editions. Desktop keeps its existing launcher and profile. SE provides a loopback preview and an authenticated production runtime.

## Run the loopback preview

Use Python 3.11 or newer. From the checkout or the extracted Server Edition source archive:

```console
python -m pip install -r requirements-server.txt
python server.py
```

Open [Shelfspace SE on localhost](http://127.0.0.1:8766). Stop it with Ctrl+C. The preview allows only `127.0.0.1` or `::1` via `--host` or `SHELFSPACE_HOST`. Change the port with `--port` or `SHELFSPACE_PORT`. Use the preview directly on your computer. Keep it off reverse proxies, port forwards and shared networks. It rejects profiles that already have an owner store.

The default SE preview profile is `%LOCALAPPDATA%\Shelfspace SE` on Windows and `$XDG_DATA_HOME/Shelfspace SE` or `~/.local/share/Shelfspace SE` on Unix-like systems. Override it with `SHELFSPACE_DATA_DIR`. Use `python build_server.py` to build the source ZIP and `python -m PyInstaller --noconfirm Shelfspace.spec` for Desktop.

## Fresh Docker installation

Start with the [deployment bundle](INSTALL.md) when available. Published bundles pin the image digest in both Compose and the example environment. The source checkout defaults to the stable `latest` tag. During a beta use an explicit version or a local build. NAS operation still requires a separate deployment rehearsal.

Use a Linux AMD64 Docker engine and Docker Compose. Choose a persistent directory on a local filesystem with SQLite locking. On a Linux host:

```bash
cp -n .env.example .env
sudo install -d -m 0700 -o 10001 -g 10001 ./data
```

Point `SHELFSPACE_PROFILE_PATH` at that directory if it differs from `./data`. The example starts with a loopback-only Docker port and `http://localhost:8766` as the browser origin. Choose the production settings before starting. An accidental missing host directory is rejected instead of being created by Compose.

For a local build from source, set `SHELFSPACE_IMAGE=shelfspace-se:local` in the project’s `.env` before running the following commands. Keep this setting for later restarts.

```bash
docker compose -f compose.yaml -f compose.build.yaml build shelfspace
docker compose run --rm shelfspace init
docker compose up -d shelfspace
docker compose ps
```

For a published deployment, set `SHELFSPACE_IMAGE=ghcr.io/shanem9/shelfspace@sha256:<published-digest>` and use `docker compose pull shelfspace` in place of the build. Runtime configuration uses the same Compose file in both cases. The [release guide](https://github.com/ShaneM9/shelfspace/blob/main/RELEASING.md) explains version tags, digest selection and GHCR access.

The offline `init` command provisions one owner and prompts for a 15–128 character password. There is no initial browser setup or default password. For automation, mount a protected temporary password file read-only into the one-time container and pass `init --password-file /run/secrets/owner-password`. Keep that file out of the profile, image, history and runtime service. Production `serve` starts only after the owner store and collection database exist. It can upgrade compatible database revisions. Open the configured browser URL and sign in with the owner password.

To recover a forgotten password, stop the service and run the offline recovery command:

```bash
docker compose stop shelfspace
docker compose run --rm shelfspace reset-password
docker compose up -d shelfspace
```

Recovery changes the password and signing key and revokes all previous sessions. An authenticated owner can change the password in **Settings → Owner account**. Eight failed checks in a five-minute window temporarily block further password checks, including after a restart.

## LAN access and HTTPS

Direct HTTP exposes passwords and cookies to anyone able to observe or alter traffic on that LAN. Use the HTTP example on loopback during setup. To deliberately use direct HTTP on a trusted LAN, set `SHELFSPACE_PUBLISH_IP` to the host's private LAN address and `SHELFSPACE_PUBLIC_URL` to that exact origin, including the published port. Keep `SHELFSPACE_TRUSTED_PROXY` empty. Limit inbound access at the host firewall.

For HTTPS, retain the loopback backend port and put a TLS reverse proxy in front of it. For example, create a private DNS record `shelfspace.home.arpa` pointing to the proxy host and configure Caddy on that host:

```caddyfile
{
    auto_https disable_redirects
}
shelfspace.home.arpa {
    tls internal
    reverse_proxy 127.0.0.1:8766 {
        header_up Host shelfspace.home.arpa
        header_up X-Forwarded-Proto https
    }
}
```

Configure `SHELFSPACE_PUBLIC_URL=https://shelfspace.home.arpa` and set `SHELFSPACE_TRUSTED_PROXY` to the exact IP of the proxy peer **as received by Waitress**. For a host proxy reaching a loopback-published port through Linux Docker, check the Docker network gateway and verify the actual peer before using it. Use an isolated backend connection when possible. Other machines and containers must be unable to reach the backend from the trusted proxy address. Install the proxy's internal CA certificate on authorised client devices. A public domain and router port forwarding are unnecessary. Keep HTTPS on the LAN. [Caddy reverse proxy configuration](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy)

SE accepts the configured authority and origin only. The proxy must pass the original Host and set the scheme itself. Waitress ignores forwarded Host, forwarded client IP and unrelated forwarded headers. It accepts forwarded HTTPS only from the configured immediate proxy IP. The browser receives a Secure, HttpOnly, SameSite=Strict session cookie in HTTPS mode. A request sent directly as HTTP to an HTTPS-configured backend cannot serve the login page or collection.

## Configuration

Compose reads the following values from `.env`. The production launcher reads the matching runtime settings in the container.

| Setting | Use |
| --- | --- |
| `SHELFSPACE_IMAGE` | Compose image reference. Use a versioned tag or digest after release. |
| `SHELFSPACE_PROFILE_PATH` | Host bind source. It must already exist and be writable by UID/GID `10001:10001`. |
| `SHELFSPACE_DATA_DIR` | Explicit profile path for `server.py serve`. The image sets `/var/lib/shelfspace`. |
| `SHELFSPACE_PUBLISH_IP`, `SHELFSPACE_HOST_PORT` | Compose host publication, default `127.0.0.1:8766`. |
| `SHELFSPACE_HOST`, `SHELFSPACE_PORT` | Production backend listen overrides, default `0.0.0.0:8766` in the container. Keep the container port aligned with the Compose mapping. |
| `SHELFSPACE_PUBLIC_URL` | One explicit browser origin without a path, for allowed Host and mutation Origin checks. |
| `SHELFSPACE_TRUSTED_PROXY` | One exact IP address in HTTPS mode. No wildcard or subnet. |
| `SHELFSPACE_UPLOAD_MIB` | Production body policy, 16–768 MiB, default 768. A further 1 MiB allows multipart overhead. Lower limits also affect legacy restore, and a larger export may need to be imported on a less restricted compatible installation. |
| `SHELFSPACE_CHANNEL_TIMEOUT` | Waitress idle channel timeout in seconds, 30–300, default 120. This is not a total upload deadline. |
| `SHELFSPACE_SESSION_HOURS` | Absolute session lifetime, 1–24 hours, default 8. Sign in again if the session expires between preview and confirmation. |
| `SHELFSPACE_LOG_LEVEL` | `INFO`, `WARNING` or `ERROR`. |
| Owner session-signing key | Generated during `init` and persisted in `security.sqlite3`. Back up securely. `reset-password` rotates it. |
| Provider credentials | Optional `SHELFSPACE_IGDB_CLIENT_ID`, `SHELFSPACE_IGDB_CLIENT_SECRET`, and `SHELFSPACE_TMDB_TOKEN`. Prefer the corresponding `_FILE` variables pointing to read-only secret mounts. Compose forwards all six variables from the deployment environment or private .env. A non-empty file path takes precedence over the direct value. Mount each file read-only inside the container using a private override and set the corresponding _FILE to its container path. Keep .env private and out of version control. |

Transfer retains its checksum, expansion, image, SQLite and free-space limits. Upstream servers may buffer body bytes before authentication. Apply bounded request size and timeouts at the proxy, cap concurrent uploads and keep the backend on trusted networks. Waitress spools to the profile volume. Plan free space for large archives, staging and previous collection backups. Prepared archives expire, but recovery ZIPs are retained for deliberate backup management.

## Bring over a Desktop collection

Export from **Settings → Backup and restore → Shelfspace Transfer** on Desktop. Sign in to SE, validate the archive in Transfer, review and confirm replacement, then check the artwork, IDs, lists, progress and analytics. Reconfigure any optional provider credentials and Libretro indexes on SE. Keep the source profile until verified. Import and legacy ZIP restore replace the collection while leaving the owner account, session store and deployment settings in place. [Transfer walkthrough](TRANSFER.md)

## Updates and rollback

Open **Settings → Software Updates** to check the official public Server release catalogue and choose Stable or Beta. An optional [Shelfspace Updater host service](https://github.com/ShaneM9/shelfspace/blob/main/STAGE_5C_1.md#provision-the-optional-host-updater) supports owner-confirmed, signed image installation with complete-profile recovery. The procedure below remains available for ordinary Compose deployments, private release sources and offline recovery.

1. Stop the service and take a complete backup of the profile and separate deployment configuration.
2. Choose and record the new immutable release version or digest in `.env`. Run `docker compose pull shelfspace` and `docker compose up -d --force-recreate shelfspace`.
3. Review `docker compose ps` and `docker compose logs --tail=100 shelfspace`. Sign in and verify a known cover, collection and analytics page. Keep the earlier image and the pre-update backup.
4. To roll back code with a compatible database schema, stop the container, select the prior digest and recreate it using the same profile. If a migration changed the schema incompatibly, restore the complete pre-update profile into a separate directory, point Compose at it and run the matching prior image. Writes after the backup will be absent in that restored profile. Keep the newer profile for inspection or recovery. A migration snapshot is an additional database-only recovery point.

These are administrator-initiated updates. The restart policy restarts a container with its existing image and configuration.

## Complete backup and recovery

Stop Shelfspace before copying the entire profile so both SQLite databases, WAL sidecars, artwork, recovery state and migration snapshots are consistent. Keep deployment settings such as the chosen image digest, Compose files, provider secrets and TLS configuration in a separate protected backup. An in-app ZIP or Transfer export covers the collection and its artwork but excludes owner access and deployment configuration.

For an existing profile path and a backup destination on separate storage:

```bash
docker compose stop shelfspace
sudo install -d -m 0700 "$BACKUP_DIR"
sudo tar --numeric-owner -C "$PROFILE_DIR" -cpf "$BACKUP_DIR/shelfspace-profile-$(date -u +%F).tar" .
docker compose up -d shelfspace
```

Store complete backups on protected or encrypted storage. Copy the backup and the deployment configuration to the replacement Linux host. Extract the profile to a **new empty** directory using `sudo tar --numeric-owner --same-owner -xpf "$BACKUP_ARCHIVE" -C "$RESTORE_DIR"`, then point the original image and Compose configuration at it. Check UID/GID `10001:10001` and restrictive permissions. Start and verify sign-in, artwork and collection integrity. If recovering from a stolen credential or restoring an old security database, keep the service stopped and use `reset-password` before exposing it again.

On the intended NAS, keep the live profile on the NVMe application volume and copy verified, protected backups to independent storage, which may include a separate HDD-backed volume. RAID 1 protects against a disk failure. Keep a further backup outside the NAS to protect against deletion, device loss or failure of the whole unit. Scheduling and UGOS paths are Stage 5E work.

## Jellyfin discovery

The owner can connect a restricted Jellyfin user in Settings. See [Jellyfin setup and container networking](JELLYFIN.md). Protect the profile token files and full backups. No metadata provider credentials or Compose variables change.

## Troubleshooting

- **Missing profile or owner store:** Verify the bind source and both `shelfspace.sqlite3` and `security.sqlite3`. Only run `init` for a fresh installation or an explicitly selected preview profile being converted to authenticated use. Recover a missing production database from backup.
- **Permission error:** Check directory ownership, mount type and write access from UID 10001. Keep application storage on a local filesystem that provides locks and durable SQLite writes. Run one process per profile.
- **Unhealthy:** Check `docker compose logs --tail=100 shelfspace` and `docker compose exec shelfspace python server.py healthcheck`. The probe uses the configured HTTP Host inside the container; it does not test your proxy or TLS certificate.
- **Host, origin or HTTPS error:** Check the URL in the address bar, `SHELFSPACE_PUBLIC_URL`, preserved Host and the exact proxy peer IP. Never resolve a mismatch by trusting all proxy peers.
- **Interrupted Transfer:** Restart the same profile. Recovery runs before serving requests. If startup reports it could not recover, keep the profile, recovery ZIP and marker intact. See [Transfer recovery](TRANSFER.md#interrupted-import).

Contributors should keep collection functionality in the shared Flask app and edition-only lifecycle and security in their adapters. See the [Stage 5C completion report](https://github.com/ShaneM9/shelfspace/blob/main/STAGE_5C.md), [Stage 5E deployment runbook](https://github.com/ShaneM9/shelfspace/blob/main/STAGE_5D_RUNBOOK.md), [container security assessment](https://github.com/ShaneM9/shelfspace/blob/main/SECURITY_ASSESSMENT.md) and [database compatibility](https://github.com/ShaneM9/shelfspace/blob/main/DATABASE_SCHEMA.md).
