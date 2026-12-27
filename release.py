"""Build release files locally. This module has no network or publishing operations."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from runpy import run_path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
versions = run_path(str(ROOT / "shelfspace/version.py"))
FILES = ("compose.yaml", ".env.example", "SERVER_EDITION.md", "INSTALL.md", "TRANSFER.md", "JELLYFIN.md",
         "LICENSE", "THIRD_PARTY.md")
SERVER_META = "shelfspace-server-update.json"
PROOFS = ("shelfspace-desktop-provenance.sigstore.json", "shelfspace-server-provenance.sigstore.json")


def image_name(repository):
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*/[a-z0-9]+(?:[._-][a-z0-9]+)*", repository.lower()):
        raise ValueError("Invalid release repository")
    return "ghcr.io/" + repository.lower()


def bundle(out, repository, reference, tag):
    version = versions["product_version"](tag)
    registry = image_name(repository)
    target = out / versions["server_asset"](version)
    out.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            content = (ROOT / name).read_text(encoding="utf-8")
            if name in (".env.example", "compose.yaml"):
                default = "ghcr.io/shanem9/shelfspace:latest"
                if content.count(default) != 1:
                    raise ValueError("Unexpected deployment image default")
                content = content.replace(default, registry + reference).replace("ShaneM9/shelfspace", repository)
            archive.writestr(name, content)
    return target


def assemble(out, repository, revision, digest, schema, tag):
    version = versions["product_version"](tag)
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
        raise ValueError("Invalid revision or image digest")
    if not re.fullmatch("[0-9]{4}", schema) or schema < "0004":
        raise ValueError("Invalid schema")
    desktop = out / versions["desktop_asset"](version)
    with desktop.open("rb") as binary:
        if binary.read(2) != b"MZ":
            raise ValueError("Missing Windows executable")
    for name in PROOFS:
        proof = json.loads((out / name).read_bytes())
        if not all(isinstance(proof.get(key), dict) for key in ("dsseEnvelope", "verificationMaterial")):
            raise ValueError("Invalid provenance bundle")
    package = bundle(out, repository, "@" + digest, tag)
    meta = dict(format=1, edition="server", platform="linux/amd64", updater_protocol=1, version=version,
                channel="beta" if "-" in version else "stable", repository=image_name(repository),
                digest=digest, revision=revision, notes_url=f"https://github.com/{repository}/releases/tag/{tag}",
                min_profile_schema="0004", max_profile_schema=schema)
    (out / SERVER_META).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    files = [desktop.name, package.name, SERVER_META, *PROOFS]
    manifest = dict(format=1, version=version, tag=tag, revision=revision, desktop=desktop.name,
                    server=package.name, image=meta["repository"] + "@" + digest)
    (out / "release.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    files.append("release.json")
    with (out / "SHA256SUMS.txt").open("w", encoding="ascii", newline="\n") as sums:
        for name in files:
            sums.write(hashlib.sha256((out / name).read_bytes()).hexdigest() + "  " + name + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("dist"))
    parser.add_argument("--repository", default="ShaneM9/shelfspace")
    parser.add_argument("--tag", default="v" + versions["product_version"]())
    parser.add_argument("--published", nargs=3, metavar=("REVISION", "DIGEST", "SCHEMA"))
    args = parser.parse_args()
    if args.published:
        assemble(args.out, args.repository, *args.published, args.tag)
    else:
        print(bundle(args.out, args.repository, ":" + versions["product_version"](args.tag), args.tag))
