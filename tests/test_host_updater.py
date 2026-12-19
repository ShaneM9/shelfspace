import json
import os
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import host_updater as host
from shelfspace.update_catalog import Release, Source, UpdateError


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "instance.lock").write_text("0")
    (profile / "artwork").mkdir()
    (profile / "artwork" / "poster").write_bytes(b"existing artwork")
    for filename, sql in (
        ("shelfspace.sqlite3", "CREATE TABLE alembic_version(version_num); INSERT INTO alembic_version VALUES ('0005');"),
        ("security.sqlite3", "CREATE TABLE owner(id); INSERT INTO owner VALUES (1);"),
    ):
        with closing(sqlite3.connect(profile / filename)) as db:
            db.executescript(sql)
    source = Source()
    release = Release("1.1.0", "stable", "sha256:" + "a" * 64, "b" * 40, "0004", "0006", "", "", source)

    class Fleet:
        runtime = tmp_path / "run"
        state = tmp_path / "state"
        current = source.image + "@sha256:" + "c" * 64
        config = {"networks": {"unchanged": {}}, "secret": "provider"}
        catalogue = SimpleNamespace(exact=lambda version: release)
        calls = []
        running = True
        fail_activation = False

        def configuration(self):
            return self.current, self.config

        def container(self, required=True):
            return {"Config": {"Image": self.current}, "State": {"Running": self.running}, "Image": "old"}

        def docker(self, *args):
            assert args == ("image", "inspect", self.current)
            return json.dumps([{"Id": "old", "Config": {"Labels": {"org.opencontainers.image.version": "1.0.0"}}}])

        def profile_schema(self, live):
            return host.check_profile(profile)

        def pull(self, candidate):
            assert candidate == release and self.running
            self.calls.append("pull")

        def stop(self):
            self.calls.append("stop")
            self.running = False

        def compose(self, *args, timeout):
            assert args == ("stop", "shelfspace") and timeout == 120
            self.stop()

        def start(self, image, version):
            self.calls.append(("start", version))
            self.current = image
            if version == release.version:
                with closing(sqlite3.connect(profile / "shelfspace.sqlite3")) as db, db:
                    db.execute("UPDATE alembic_version SET version_num='0006'")
                if self.fail_activation:
                    (profile / "artwork" / "poster").write_bytes(b"damaged artwork")
                    (profile / "security.sqlite3").unlink()
                    raise UpdateError("New container failed its health check.")
            self.running = True

    if os.name == "nt":
        from contextlib import nullcontext
        monkeypatch.setattr(host, "sync_directory", lambda path: None)
        monkeypatch.setattr(host, "lock_stopped_profile", lambda path: nullcontext())
        monkeypatch.setattr(host, "copy_profile", lambda source, target: shutil.copytree(source, target))
    fleet = Fleet()
    fleet.profile = profile
    fleet.runtime.mkdir()
    fleet.state.mkdir()
    return fleet


def begin(updater, operation="install"):
    return updater.request({"operation": operation, "version": "1.1.0", "channel": "stable"})


def finished(updater):
    deadline = time.monotonic() + 8
    while updater.status()["busy"] and time.monotonic() < deadline:
        time.sleep(.02)
    return updater.status()


@pytest.mark.parametrize("failure", [False, True])
def test_install_migration_and_full_recovery(deployment, failure):
    deployment.fail_activation = failure
    updater = host.Updater(deployment)
    assert begin(updater)["accepted"]
    result = finished(updater)
    assert result["phase"] == ("recovered" if failure else "installed"), result
    assert deployment.calls[:3] == ["pull", "stop", ("start", "1.1.0")]
    assert host.check_profile(deployment.profile) == ("0005" if failure else "0006")
    assert host.check_profile(updater.snapshot_path()) == "0005"
    assert (deployment.profile / "artwork" / "poster").read_bytes() == b"existing artwork"
    assert not updater.marker.exists()
    assert host.Updater(deployment).status() == result


def test_download_and_storage_failure(deployment, monkeypatch):
    updater = host.Updater(deployment)
    begin(updater, "download")
    assert finished(updater)["phase"] == "downloaded"
    assert deployment.calls == ["pull"]
    monkeypatch.setattr(host.shutil, "disk_usage", lambda path: SimpleNamespace(free=0))
    begin(updater)
    result = finished(updater)
    assert result["phase"] == "failed" and "not enough space" in result["message"]
    assert deployment.calls == ["pull", "pull"] and not updater.marker.exists()


def test_restart_and_malicious_or_duplicate_requests(deployment, monkeypatch):
    updater = host.Updater(deployment)
    for payload in (
        {"operation": ["install"], "version": "1.1.0", "channel": "stable"},
        {"operation": "shell", "command": "anything"},
        {"operation": "install", "version": "1.1.0", "channel": "stable", "image": "another-image"},
        {"operation": "install", "version": "1.1.0", "channel": "stable", "container": "another-container"},
        {"operation": "install", "version": "1.1.0", "channel": "stable", "mount": "/"},
        {"operation": "install", "version": "../another", "channel": "stable"},
    ):
        with pytest.raises(UpdateError):
            updater.request(payload)

    monkeypatch.setattr(host, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))
    assert begin(updater)["accepted"]
    assert updater.marker.exists()
    with pytest.raises(UpdateError, match="already active"):
        begin(updater)
    restarted = host.Updater(deployment)
    restarted.start_after_restart()
    assert restarted.status()["phase"] == "failed"
    assert not restarted.marker.exists() and not deployment.calls


@pytest.mark.parametrize("product_tag,expected_tag", [(False, "server-v1.1.0"), (True, "v1.1.0")])
def test_attestation_policy_fails_before_pull(tmp_path, product_tag, expected_tag):
    deployment = host.Deployment.__new__(host.Deployment)
    deployment.state = tmp_path
    deployment.source = Source("Maintainer/Custom")
    deployment.repository_id = 17
    deployment.trusted_root = Path("/trusted/root.jsonl")
    release = Release("1.1.0", "stable", "sha256:" + "a" * 64, "b" * 40,
                      "0004", "0006", "", "", deployment.source, b"{}", product_tag=product_tag)

    def verify(args, **kwargs):
        assert args[0:3] == ["gh", "attestation", "verify"]
        assert "Maintainer/Custom/.github/workflows/server-publish.yml" in args
        assert f"refs/tags/{expected_tag}" in args and release.revision in args
        return "18\n"

    deployment.command = verify
    deployment.docker = lambda *_args, **_kwargs: pytest.fail("Untrusted images must never be pulled.")
    with pytest.raises(UpdateError, match="Publisher verification failed"):
        deployment.pull(release)



def test_interruption_after_activation_restores_the_stopped_profile(deployment):
    updater = host.Updater(deployment)
    previous = deployment.current
    updater.state.update(id="a" * 32, version="1.1.0")
    backup = updater.snapshot_path()
    host.copy_profile(deployment.profile, backup)
    updater.write("validating", "Interrupted after activation.", previous=previous, previous_version="1.0.0",
                  config=deployment.config, backup_hash=host.tree_hash(backup))
    deployment.stop()
    (deployment.profile / "artwork" / "poster").write_bytes(b"partially changed")
    restarted = host.Updater(deployment)
    restarted.start_after_restart()
    assert finished(restarted)["phase"] == "recovered"
    assert (deployment.profile / "artwork" / "poster").read_bytes() == b"existing artwork"
    assert deployment.current == previous and deployment.running and not restarted.marker.exists()
