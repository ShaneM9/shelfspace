# Stage 5E deployment runbook

Pending separate approval. The historical filename is retained for existing links. Use the verified [deployment bundle](INSTALL.md) and its published digest.

Use this checklist for the UGREEN NASync DXP2800 GT running UGOS Pro. Confirm the actual storage paths, private DNS name, proxy peer and Docker permissions on the NAS before substituting any values. Keep the first deployment on a disposable profile.

## 1. Record and prepare the host

- Confirm an AMD64 Linux Docker engine and Compose, available NVMe capacity for the live profile, and a separate HDD-backed or other independent backup destination. Use a NAS-local filesystem with SQLite locks and durable writes. Record the real application and backup paths, host address, free space and owner.
- Copy `compose.yaml` and `.env.example` from the approved revision. Keep the real `.env` private. Set `SHELFSPACE_IMAGE` to `ghcr.io/shanem9/shelfspace@sha256:<published-digest>` from the approved Server workflow, and `SHELFSPACE_PROFILE_PATH` to the confirmed NVMe directory. On Linux, prepare the chosen empty directory with `sudo install -d -m 0700 -o 10001 -g 10001 "$PROFILE_DIR"`. Verify the bind belongs to UID/GID `10001:10001` under the actual Docker configuration.
- Review the [container security assessment](SECURITY_ASSESSMENT.md) against the release's full scan. Record risk acceptance for outstanding high findings before deploying. Confirm GHCR access, switching a private pull to a protected `read:packages` credential only if required.

## 2. Provision and verify a disposable installation

```bash
docker compose config --quiet
docker compose pull shelfspace
docker compose run --rm shelfspace init
docker compose up -d shelfspace
docker compose ps
docker compose exec shelfspace python server.py healthcheck
```

The offline `init` command prompts for the owner password before the runtime listens. Store it in the owner's password manager. Confirm wrong or missing Host and session credentials cannot access the collection. Check local sign-in, artwork, analytics, sign-out and successful recreation of the disposable container.

For LAN use, keep the backend port private, preserve the original Host at the proxy, and set `SHELFSPACE_PUBLIC_URL=https://<verified-private-dns-name>` with `SHELFSPACE_TRUSTED_PROXY` equal to the exact proxy peer IP seen by Waitress. Set the public DNS name only on the intended private network. Install and verify the internal CA on authorised clients, and trust the backend peer only if other clients cannot reach it from that address. Check the actual browser's trusted HTTPS and the backend's rejection of direct or spoofed HTTP. Keep router port forwarding off. [Private HTTPS configuration](SERVER_EDITION.md#lan-access-and-https)

## 3. Rehearse backup, rollback and recovery

Stop the service and save the complete profile, including both SQLite files, any WAL sidecars, artwork and recovery files. Save Compose, the image digest, TLS configuration and optional provider secrets separately under restricted access. Copy backups to the independent HDD-backed destination and keep a separate off-NAS copy. Restore into another empty directory and verify ownership, sign-in, artwork and collection records with the same digest before relying on the backup.

For upgrades, keep the old digest and a verified stopped profile backup. Recreate on the new digest, then verify application data. Roll back using the existing profile only when its schema is compatible with the older image. Otherwise restore the prior profile into a new directory, preserving the newer profile and any later writes for separate recovery. [Update and complete recovery procedures](SERVER_EDITION.md#updates-and-rollback)

## 4. Migrate the real collection after rehearsal

Provision the verified production profile with the same offline process, export the current collection from Desktop using Shelfspace Transfer and validate the archive on SE before confirming replacement. Check collections, lists, progress, artwork and analytics. Reconfigure optional provider credentials and downloadable indexes separately. Keep the Desktop collection and previous backups until acceptance. Record the actual paths and schedule tested backups after cutover. [Shelfspace Transfer](TRANSFER.md)


## Optional Software Updates service

Once manual Compose startup, trusted HTTPS, and restore to a disposable profile are verified, evaluate [host updater provisioning](STAGE_5C_1.md#provision-the-optional-host-updater). On the actual UGREEN host, confirm the supported service supervisor, Docker Compose CLI, canonical root-managed application paths, Unix socket permissions and locking. Keep the production profile on verified private application storage and independent backups on verified backup storage. Rehearse a failed update and rollback using synthetic data. Use manual Compose deployments if the host cannot meet the updater's provisioning requirements.
