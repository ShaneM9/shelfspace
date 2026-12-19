"""Public versions and release-tag validation for the two distributions."""

import re

PRODUCT_VERSION = "0.2.0-beta.1"
VERSIONS = dict.fromkeys(("desktop", "server"), PRODUCT_VERSION)

SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?")


def version_for(edition):
    version = VERSIONS[edition]
    match = SEMVER.fullmatch(version)
    if not match or len(version) > 64:
        raise ValueError(f"Invalid {edition} release version: {version}")
    prerelease = (match[4] or "").split(".")
    if any(label.isdecimal() and len(label) > 1 and label.startswith("0") for label in prerelease):
        raise ValueError(f"Invalid {edition} prerelease version: {version}")
    if edition == "desktop" and any(int(part) > 65_535 for part in match.groups()[:3]):
        raise ValueError("Desktop version components must fit Windows version fields.")
    return version


def product_version(tag=None):
    version = version_for("desktop")
    if version_for("server") != version or version != PRODUCT_VERSION:
        raise ValueError("Both editions must match the product version.")
    if tag is not None and tag != f"v{version}":
        raise ValueError(f"Expected the product tag v{version}.")
    return version


def desktop_asset(version):
    return f"Shelfspace-{version}-windows-amd64.exe"


def server_asset(version):
    return f"Shelfspace-SE-v{version}.zip"


def version_for_tag(edition, tag):
    """Validate a historical edition tag. New releases use product_version."""
    version = version_for(edition)
    if tag != f"{edition}-v{version}":
        raise ValueError(f"Expected the tag {edition}-v{version}.")
    return version


def windows_file_version():
    core, _, suffix = version_for("desktop").partition("-")
    ordinal = suffix.rsplit(".", 1)[-1]
    revision = int(ordinal) if ordinal.isdecimal() else 0
    return (*map(int, core.split(".")), revision if revision <= 65_535 else 0)


if __name__ == "__main__":
    from argparse import ArgumentParser

    parser = ArgumentParser(description="Read an edition version or validate its release tag.")
    parser.add_argument("edition", choices=(*VERSIONS, "product"))
    parser.add_argument("--tag")
    args = parser.parse_args()
    try:
        if args.edition == "product":
            print(product_version(args.tag))
        else:
            print(version_for_tag(args.edition, args.tag) if args.tag is not None else version_for(args.edition))
    except ValueError as error:
        parser.error(str(error))
