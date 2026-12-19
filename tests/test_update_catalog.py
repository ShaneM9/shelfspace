import hashlib
import json

import pytest

from shelfspace.update_catalog import (ASSET, DESKTOP_PROVENANCE, SERVER_PROVENANCE, Catalogue, ReleaseNotFound, Source,
                                       UpdateError, version_key)
from shelfspace.update_routes import UpdateManager


def encoded(value):
    return json.dumps(value).encode()


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def asset(name, data):
    return {"name": name, "digest": digest(data), "size": len(data), "state": "uploaded"}


class Releases:
    def __init__(self, source=Source()):
        self.source = source
        self.records = []
        self.bodies = {}
        self.catalog = Catalogue(source, self.get)

    def get(self, url, limit, *, headers=None):
        if url == self.source.api + "/releases?per_page=50":
            return encoded(self.records)
        if url.startswith(self.source.api + "/releases/tags/"):
            tag = url.rsplit("/", 1)[-1]
            for record in self.records:
                if record["tag_name"] == tag:
                    return encoded(record)
            raise ReleaseNotFound("No matching tag")
        if url.startswith("https://ghcr.io/token?"):
            return encoded({"token": "test-anonymous"})
        if url.startswith("https://ghcr.io/"):
            assert headers["Authorization"] == "Bearer test-anonymous"
        try:
            return self.bodies[url]
        except KeyError:
            raise UpdateError("Source unavailable or access denied.") from None

    def release(self, version, edition="server", architecture="amd64", metadata=None):
        tag = f"{edition}-v{version}"
        record = {"tag_name": tag, "draft": False, "prerelease": "-" in version,
                  "published_at": "2026-12-15T15:00:00Z", "body": "New features", "assets": []}
        self.records.append(record)

        def upload(name, data):
            record["assets"].append(asset(name, data))
            self.bodies[self.source.asset_url(tag, name)] = data

        if edition == "desktop":
            upload(f"Shelfspace-{version}-windows-{architecture}.exe", b"Windows fixture")
            upload(DESKTOP_PROVENANCE, b"{}")
            return record
        revision = "a" * 40
        root = f"https://ghcr.io/v2/{self.source.repo.lower()}"
        config = encoded({"os": "linux", "architecture": architecture, "config": {"Labels": {
            "org.opencontainers.image.version": version, "org.opencontainers.image.revision": revision,
        }}})
        manifest = encoded({"config": {"digest": digest(config)}})
        self.bodies[f"{root}/blobs/{digest(config)}"] = config
        self.bodies[f"{root}/manifests/{digest(manifest)}"] = manifest
        meta = dict(format=1, edition="server", platform="linux/amd64", repository=self.source.image,
                    channel="beta" if "-" in version else "stable", updater_protocol=1, version=version,
                    notes_url=self.source.tag_url(tag), digest=digest(manifest), revision=revision,
                    min_profile_schema="0004", max_profile_schema="0006")
        upload(ASSET, encoded(meta | (metadata or {})))
        upload(SERVER_PROVENANCE, encoded({"dsseEnvelope": {}, "verificationMaterial": {}}))
        return record


def test_semver_precedence():
    ordered = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
               "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0", "1.1.0", "1.10.0"]
    assert sorted(reversed(ordered), key=version_key) == ordered
    for invalid in ("01.0.0", "1.0", "1.0.0-02", "1.0.0-a..b"):
        with pytest.raises(ValueError):
            version_key(invalid)


def test_channels_editions_and_desktop_asset():
    releases = Releases()
    releases.release("1.1.0")
    releases.release("1.2.0-beta.2")
    releases.release("1.2.0-beta.11")
    releases.release("3.0.0", "desktop")
    releases.release("4.0.0", "desktop", "arm64")
    assert releases.catalog.check("1.0.0", "stable", "0006")[0].version == "1.1.0"
    assert releases.catalog.check("1.0.0", "beta", "0006")[0].version == "1.2.0-beta.11"
    assert releases.catalog.check("1.2.0-beta.11", "stable", "0006") == (None, None)
    desktop, issue = releases.catalog.check("1.0.0", "stable", edition="desktop")
    assert issue is None
    assert desktop.download.endswith("/desktop-v3.0.0/Shelfspace-3.0.0-windows-amd64.exe")
    releases.records[-2]["draft"] = True
    assert releases.catalog.check("1.0.0", "stable", edition="desktop")[0] is None


@pytest.mark.parametrize("override", [
    {"edition": "desktop"}, {"platform": "linux/arm64"}, {"digest": "latest"},
    {"repository": "ghcr.io/untrusted/shelfspace"}, {"version": "1.0.0"},
    {"updater_protocol": 2}, {"notes_url": "https://attacker.invalid"}, {"min_profile_schema": "0007"},
])
def test_invalid_server_release(override):
    releases = Releases()
    releases.release("1.1.0", metadata=override)
    release, issue = releases.catalog.check("1.0.0", "stable", "0006")
    assert release is None and issue


def test_fork_provenance_and_registry_availability():
    fork = Source("Maintainer/CustomShelf")
    releases = Releases(fork)
    releases.release("1.1.0", architecture="arm64")
    assert releases.catalog.check("1.0.0", "stable", "0006")[0] is None
    releases.release("1.2.0")
    release, issue = releases.catalog.check("1.0.0", "stable", "0006")
    assert issue is None and release.image.startswith("ghcr.io/maintainer/customshelf@")
    assert json.loads(releases.catalog.exact("1.2.0").provenance)["dsseEnvelope"] == {}
    del releases.bodies[f"https://ghcr.io/v2/{fork.repo.lower()}/manifests/{release.digest}"]
    assert releases.catalog.check("1.1.0", "stable", "0006")[0] is None
    for invalid in ("https://github.com/fork/custom", "fork/../custom", "fork/custom?other"):
        with pytest.raises(ValueError):
            Source(invalid)


def test_successful_check_timestamp_survives_offline_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("SHELFSPACE_UPDATE_REPOSITORY", "Maintainer/CustomShelf")
    state = UpdateManager(tmp_path, "desktop")
    releases = Releases(state.catalogue.source)
    releases.release("9.0.0", "desktop")
    state.catalogue = releases.catalog
    state.run_check("stable")
    assert state.result()["version"] == "9.0.0"
    restarted = UpdateManager(tmp_path, "desktop")

    def offline(*args, **kwargs):
        raise UpdateError("Offline")

    restarted.catalogue.get = offline
    restarted.run_check("stable")
    assert restarted.checked == state.checked and restarted.result()["error"] == "Offline"
    assert restarted.result()["version"] is None
