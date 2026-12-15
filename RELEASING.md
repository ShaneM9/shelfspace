# Publishing Shelfspace

Desktop and Server have independent versions in `shelfspace/version.py`. Edit only the relevant entry in `VERSIONS`. Both currently use `0.2.0-beta.1`. The app's About page and Transfer manifest report the producing edition's version. Desktop PE version metadata uses the Desktop entry and the Server ZIP filename and Docker OCI version label use the Server entry. Version changes do not alter the database schema or archive format.

| Edition | Release Git tag | Published output |
| --- | --- | --- |
| Desktop | `desktop-vX.Y.Z` or `desktop-vX.Y.Z-<prerelease>` | GitHub Release with `Shelfspace-<version>-windows-amd64.exe`, `SHA256SUMS.txt` and `shelfspace-desktop-provenance.sigstore.json` |
| Server | `server-vX.Y.Z` or `server-vX.Y.Z-<prerelease>` | `ghcr.io/shanem9/shelfspace:<version>` for Linux AMD64, plus a GitHub Release with `shelfspace-server-update.json` and `shelfspace-server-provenance.sigstore.json` |

Use SemVer core and optional dot-separated prerelease identifiers such as `beta.1` or `rc.2`. Release tags omit SemVer build metadata. The version must fit Transfer's 64-character source-version field. Desktop's three numeric core components must fit the Windows version resource. Desktop tags with a prerelease suffix are GitHub prereleases. Server prereleases use their full version as the image tag. The project publishes no moving `stable` or `latest` image aliases.

## Repository and package settings

GitHub reports `ShaneM9/shelfspace` as public, with `main` the default branch. The pre-Stage-5C validation run completed successfully. The new workflows are validated locally. Effective repository Actions policy, tag rules, immutable releases and package access must be confirmed by the repository owner before the first publish.

- Enable GitHub Actions for the repository and permit the checked-in workflows and their official checkout, setup-python and artifact actions. Use hosted Linux and Windows runners. Keep the default workflow token read-only where permitted, and allow the workflow's explicit permissions for its publishing job. Both publishing jobs need `contents: write`, `id-token: write` and `attestations: write` for their own release and provenance. Only the Server publish job needs `packages: write`. Validation and build jobs use read-only repository access. Neither workflow needs a long-lived publishing credential.
- Protect `main` and restrict creation and modification of `desktop-v*` and `server-v*` tags to release maintainers. Review tag rules so authorised maintainers can create intended tags and published tags cannot move. Enable GitHub immutable releases for the repository if available. The CLI attaches all required assets before publishing. [GitHub release behaviour](https://cli.github.com/manual/gh_release_create)
- GHCR packages start private, even with a public source repository. Verify the package is linked to this repo and the workflow has write access. An existing package created elsewhere may require granting this repository access under the package's Actions settings. Use public visibility for anonymous update discovery and host installation. For private manual deployments, give the NAS operator read access and use a protected classic PAT limited to `read:packages` for the pull. Keep NAS credentials separate from the Compose environment, application image and collection archives. [GHCR permissions and visibility](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)

## Release an approved commit

Update the edition version in its own reviewed change, validate it, and merge it into `main` through the normal review process. The following are maintainer commands **for the actual release**, after approval. Choose only the intended edition. Each example tags the verified `origin/main` commit and pushes just that tag.

Desktop, using a POSIX shell:

```bash
git fetch origin main
git switch main
git merge --ff-only origin/main
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
version=$(python shelfspace/version.py desktop)
tag="desktop-v$version"
git tag -a "$tag" -m "Shelfspace Desktop $version"
git push origin "refs/tags/$tag"
```

Server Edition:

```bash
git fetch origin main
git switch main
git merge --ff-only origin/main
test "$(git rev-parse HEAD)" = "$(git rev-parse origin/main)"
version=$(python shelfspace/version.py server)
tag="server-v$version"
git tag -a "$tag" -m "Shelfspace Server Edition $version"
git push origin "refs/tags/$tag"
```

Branch pushes run validation. Each publish workflow listens only to its own tag prefix, validates the exact edition version, and requires the tagged commit to be reachable from `origin/main`. Both publishing jobs recheck that the remote tag still identifies the tested commit. Desktop runs pytest and the packaged Edge smoke before checksumming the built executable. The publishing job verifies the checksum and signs the executable before creating the GitHub Release. Server runs Linux tests, an actual container smoke and the [security scan](SECURITY_ASSESSMENT.md) before publishing the same image artifact. It attests the pushed OCI digest and then publishes its release metadata and provenance bundle. Check the version and digest in the job summary. Treat the published tag as single-use. If a partial publish occurs, inspect the existing release or package before recovering it and keep the original artifact or digest.

Desktop users can compare `Get-FileHash -Algorithm SHA256 .\Shelfspace-<version>-windows-amd64.exe` with `SHA256SUMS.txt`, or run `sha256sum --check SHA256SUMS.txt` alongside both downloaded files. The checksum verifies the downloaded bytes. The executable has GitHub build provenance. It does not have a Windows Authenticode signature. Verify the attached bundle with a trusted Sigstore root and the pinned Desktop publisher workflow. [GitHub provenance verification](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/verify-attestations-offline)

## Deploy the tested image digest

Copy the pushed reference from the Server publish summary into the protected Compose configuration:

```dotenv
SHELFSPACE_IMAGE=ghcr.io/shanem9/shelfspace@sha256:<64-character-release-digest>
```

The digest comes from the registry publication, rather than a local image ID. Use [the Stage 5D runbook](STAGE_5D_RUNBOOK.md) for first deployment and [the Server Edition guide](SERVER_EDITION.md#updates-and-rollback) for update, rollback and complete recovery. [GitHub digest pulls](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry#pull-by-digest)


The [discovery asset schema and fork policy](STAGE_5C_1.md#release-contracts) apply to both edition workflows. After a Server release, verify that the metadata and its provenance asset are publicly accessible and that the exact digest opens anonymously in GHCR. If publishing stops after pushing the image, retain the digest and verify it against the validated artifact before creating any missing provenance or release assets under maintainer control. The normal publishing workflow refuses to overwrite the existing version tag.
