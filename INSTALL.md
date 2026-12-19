# Shelfspace Server Edition deployment

Use Docker Compose on Linux AMD64. The published bundle pins the tested image digest. A ZIP built locally before publication references the version tag and requires that image to be available.

## First installation

Check the release checksums. Extract the ZIP into a dedicated directory and run these commands there on the host. Keep the profile on a persistent local filesystem with SQLite locking.

```bash
cp -n .env.example .env
sudo install -d -m 0700 -o 10001 -g 10001 ./data
docker compose config --quiet
docker compose pull shelfspace
docker compose run --rm shelfspace init
docker compose up -d shelfspace
docker compose ps
```

Choose a unique owner password at the prompt. Open http://localhost:8766 on the host. No default credentials exist. Only loopback is published by default. For trusted LAN access follow [the HTTPS proxy instructions](SERVER_EDITION.md#lan-access-and-https). Set the exact browser origin and the single trusted proxy address. Keep the Docker socket off the application container.

## Update or recover

Keep the existing Compose directory, project name, private environment file and profile path. Never initialise a populated profile. Before updating, stop the service, copy the entire profile including the security database and artwork to a separate protected location, and save the private configuration and previous image digest. Transfer exports omit owner identity. Verify the backup before proceeding.

```bash
docker compose stop shelfspace
# Complete and verify the offline backup here.
# Edit only SHELFSPACE_IMAGE in the existing .env to the verified new digest.
docker compose config --quiet
docker compose pull shelfspace
docker compose up -d --no-build shelfspace
docker compose ps
docker compose logs --tail=60 shelfspace
```

Check sign-in, a known item, artwork and settings. If the service fails health checks, check the profile mount and UID, owner provisioning, origin and proxy. If pulling fails, confirm package visibility and digest. For rollback, stop the service and preserve the failed profile separately. Restore the matching previous configuration and verified pre-upgrade profile together, then start the old digest. Never run an old image against an upgraded database.

See [Server Edition](SERVER_EDITION.md) for production settings and [Transfer](TRANSFER.md) for collection portability.
