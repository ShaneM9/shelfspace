# Releasing Shelfspace

## Development and checks

Develop from `main` on temporary branches. Keep shared features in the Flask app, templates and migrations. Use `shelfspace/editions.py` for capabilities. Keep the Desktop launcher independent of Docker and the optional Linux host updater outside the application container. Use disposable profiles, separate per process and edition. Preserve actual user data and keep build output out of Git.

From the checkout root on Windows x64 with Python 3.11 and Microsoft Edge, run these PowerShell commands.

```powershell
.\setup.ps1 -Dev
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install playwright
& $py -m pytest -q
& $py tests\browser_smoke.py
& $py -m PyInstaller --noconfirm Shelfspace.spec
$env:SHELFSPACE_SMOKE_PACKAGED = '1'
& $py tests\browser_smoke.py
Remove-Item Env:SHELFSPACE_SMOKE_PACKAGED
& $py build_server.py
$v = & $py shelfspace\version.py product
$env:SHELFSPACE_SMOKE_SERVER_ZIP = "dist\shelfspace-server-$v.zip"
& $py tests\browser_smoke.py
Remove-Item Env:SHELFSPACE_SMOKE_SERVER_ZIP
```

`build_server.py` creates the developer preview. For production use `release.py`. From a clean checkout on Linux AMD64 with a Python 3.11 virtual environment and local Docker, run the following in Bash.

```bash
set -euo pipefail
python -m pip install -r requirements-server.txt -c requirements-container.txt pytest
python -m pytest -q tests/test_server_production.py tests/test_transfer.py tests/test_versions.py tests/test_update_catalog.py tests/test_host_updater.py tests/test_product_release.py
v=$(python shelfspace/version.py product)
python release.py --tag "v$v"
docker compose --env-file .env.example config --quiet
docker compose -f compose.yaml -f compose.build.yaml config --quiet
docker build --platform linux/amd64 --build-arg RELEASE_VERSION="$v" \
  --build-arg SOURCE_REVISION="$(git rev-parse HEAD)" -t shelfspace-se:validated .
python -m tests.container_smoke shelfspace-se:validated
```

Only on an isolated Linux Docker test host, run `sudo "$(command -v python)" -m tests.updater_container_smoke shelfspace-se:validated` to exercise privileged replacement and rollback. Inspect the Trivy report from CI. Critical findings and high findings with fixes block publication. Review outstanding advisories before release. Branch and PR checks have read-only repository access.

## One product release

1. Set `PRODUCT_VERSION` in `shelfspace/version.py` to an unused SemVer, optionally with a prerelease suffix. Avoid build metadata. Check release notes, [schema compatibility](TRANSFER.md), dependencies, image snapshot and [updater trust](STAGE_5C_1.md). Integrate through review and require green validation on `main`.
2. Protect `main`, release workflow changes and `v*` tags. Only trusted maintainers should create tags. Confirm Actions can write releases, packages and attestations and issue OIDC tokens for this repository. Confirm that any pre-existing GHCR package is linked and grants this repository Actions write access. The workflow uses its ephemeral GitHub token and the lowercase repository path. Verify the repository and package visibility separately. Anonymous discovery requires public releases and public image pull access. An administrator may need to make the first package public after creation. Private registries require administrator authentication and manual deployment.
3. Only after publication approval, run this in Bash from a clean checkout of the reviewed `main`. Stop on any error. Use one release at a time.

```bash
set -euo pipefail
git fetch origin --tags
test "$(git branch --show-current)" = main
test -z "$(git status --porcelain)"
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
v=$(python shelfspace/version.py product)
tag="v$v"
python shelfspace/version.py product --tag "$tag"
test -z "$(git tag --list "$tag")"
git tag -a "$tag" -m "Shelfspace $v"
git push origin "refs/tags/$tag"
```

The tag push is the only release trigger. `server-publish.yml` retains its trusted signer path. It checks the exact product version and main ancestry. The reusable Desktop and container workflows build the same commit in read-only jobs. The publishing job verifies the executable checksum, attests the executable, checks the tag still identifies that commit, checks GHCR for a collision, pushes the tested image and attests its digest. Only that job requests write access. `release.py --published` assembles the digest-pinned ZIP and metadata. The script only performs structural checks on proof bundles. Verify the actual signatures independently.

| Output | Purpose |
| --- | --- |
| `Shelfspace-<version>-windows-amd64.exe` | Standalone Desktop distribution |
| `Shelfspace-SE-v<version>.zip` | Compose, environment template, deployment and recovery instructions, notices |
| `shelfspace-server-update.json` | Server image digest, revision, platform, protocol and schema bounds |
| `shelfspace-{desktop,server}-provenance.sigstore.json` | Two separate GitHub attestation bundles |
| `release.json` and `SHA256SUMS.txt` | Product inventory and SHA-256 checksums for the other six files |
| `ghcr.io/shanem9/shelfspace:<version>` | Linux AMD64 image, without the Git tag’s leading `v` |

The local ZIP from `python release.py` references a version tag. Only published bundles contain the registry digest. A prerelease is flagged on GitHub and skips both latest promotions. A stable tag must be the highest stable product tag. The workflow promotes `latest` by digest after creating the release and checking GitHub’s latest release.

## Verify before recommending an upgrade

Use the same shell with `v` and `tag` set as above. Wait for the tag run to appear, watch the correct commit, and inspect the files in a new directory.

```bash
repo=ShaneM9/shelfspace
image=ghcr.io/shanem9/shelfspace
gh run list --workflow server-publish.yml --commit "$(git rev-parse HEAD)"
gh release view "$tag" --repo "$repo" --json tagName,isPrerelease,assets,url
dir=$(mktemp -d)
gh release download "$tag" --repo "$repo" --dir "$dir"
cd "$dir"
sha256sum --check SHA256SUMS.txt
ref=$(python -c 'import json; print(json.load(open("release.json"))["image"])')
docker buildx imagetools inspect "$image:$v"
docker buildx imagetools inspect "$ref"
docker pull --platform linux/amd64 "$ref"
gh attestation verify "Shelfspace-$v-windows-amd64.exe" --repo "$repo" --source-ref "refs/tags/$tag"
gh attestation verify "oci://$ref" --repo "$repo" --source-ref "refs/tags/$tag"
if [[ "$v" != *-* ]]; then docker buildx imagetools inspect "$image:latest"; fi
```

Check the tag digest against `release.json`, both provenance subjects, the tested revision, OCI version and platform, the extracted Compose reference and Server update metadata. For stable releases verify `latest` matches. For beta verify the previous stable digest is unchanged, or `latest` remains absent. Confirm anonymous pull and both update catalogues from disposable older clients. Follow [installation and upgrades](INSTALL.md) after acceptance. Publication, live signatures, anonymous access and NAS operation require separate validation.

## Failure recovery

GitHub and GHCR are separate systems. Stop downstream deployment on any failure. Inspect the run, tag commit, release including any draft, existing package digests and attestations first.

- **Before upload** — If the source is unchanged and no assets or image exist, fix transient access issues and rerun the same trusted tag workflow. For code fixes use review and a new version.
- **Image exists but release is missing or incomplete** — Record the digest, keep it out of deployment and leave the previous stable image in place. Do not overwrite a tag or publish unverified files. Investigate any partial release, warn users and issue a new reviewed version. The collision guard deliberately blocks a second push to a populated version.
- **Stable promotion alone failed** — Verify all seven assets, the latest stable GitHub tag, the signed digest and absence of a newer stable release. With separate approval and a registry login, run `docker buildx imagetools create --prefer-index=false --tag "$image:latest" "$ref"` and compare the resulting digest again. Never promote a prerelease.
- **Published regression** — Alert users, suspend upgrades, retain evidence and follow the [Desktop](DESKTOP.md) or [Server](INSTALL.md) recovery steps. Publish a corrected version after approval. A profile rollback needs its matching binary or image and may lose changes since the backup.
