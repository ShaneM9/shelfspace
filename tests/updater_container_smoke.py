"""Exercise the host updater with real disposable Linux Docker deployments.

The test uses preloaded local images and fixture releases. Production discovery and
attestation policy are exercised separately because no test release is published.
Run as root on a dedicated Docker test host.
"""

import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from host_updater import Deployment, Updater, check_profile
from shelfspace.update_catalog import Release

ROOT = Path(__file__).resolve().parents[1]


def docker(*args, data=None):
    result = subprocess.run(["docker", *args], input=data, text=True, capture_output=True, timeout=180)
    if result.returncode:
        raise RuntimeError(result.stderr or result.stdout)
    return result.stdout


class LocalDeployment(Deployment):
    def __init__(self, config, expected):
        super().__init__(config)
        self.expected = expected
        self.catalogue = SimpleNamespace(exact=lambda version: expected[version][0])

    def permitted(self, image):
        return image in [reference for _, reference in self.expected.values()]

    def pull(self, release):
        # Test images are already loaded. All Compose, startup and recovery operations use real Docker.
        info, = json.loads(self.docker("image", "inspect", release.image))
        assert info["Config"]["Labels"]["org.opencontainers.image.version"] == release.version


@dataclass(frozen=True)
class LocalRelease(Release):
    local_image: str = ""

    @property
    def image(self):
        return self.local_image


def fixture_image(root, base, image, version, *, old=False, migration_failure=False):
    version_file = (ROOT / "shelfspace/version.py").read_text(encoding="utf-8").splitlines()
    index = next(i for i, line in enumerate(version_file) if line.startswith('PRODUCT_VERSION ='))
    version_file[index] = f'PRODUCT_VERSION = "{version}"'
    (root / "version.py").write_text("\n".join(version_file) + "\n")
    commands = [f"FROM {base}", f'LABEL org.opencontainers.image.version="{version}"',
                "COPY version.py /app/shelfspace/version.py"]
    if old:
        # The simulated 0010 release predates Jellyfin refresh recovery. Keep
        # the in-memory gate, but only 0011+ images may read jellyfin_config.
        factory = (ROOT / "shelfspace/__init__.py").read_text(encoding="utf-8")
        startup = "jellyfin.initialise(app)"
        assert factory.count(startup) == 1, "Review the 0010 fixture after factory changes"
        (root / "factory_0010.py").write_text(
            factory.replace(startup, 'app.extensions["jellyfin"] = jellyfin.Refresh()'), encoding="utf-8")
        commands.extend(["COPY factory_0010.py /app/shelfspace/__init__.py",
                         "USER 0", "RUN rm /app/migrations/versions/0011_jellyfin.py", "USER 10001:10001"])
    if migration_failure:
        (root / "0012_smoke_failure.py").write_text("""revision = '0012'
down_revision = '0011'
branch_labels = depends_on = None

def upgrade():
    raise RuntimeError("Deliberate test migration failure")
""")
        commands.append("COPY 0012_smoke_failure.py /app/migrations/versions/0012_smoke_failure.py")
    docker("build", "-t", image, "-f", "-", str(root), data="\n".join(commands) + "\n")


def exercise(root, base):
    name = "shelfspace-update-test-" + secrets.token_hex(6)
    expected = {}
    versions = [("1.0.0", {"old": True}), ("1.1.0", {}), ("1.2.0", {}), ("1.3.0", {"migration_failure": True})]
    for version, flags in versions:
        reference = f"{name}:{version}"
        fixture_image(root, base, reference, version, **flags)
        expected[version] = LocalRelease(version, "stable", "", "", "0004", "0011", "", "", local_image=reference), reference
    profile, runtime, state = (root / name for name in ("profile", "runtime", "state"))
    profile.mkdir(mode=0o700)
    os.chown(profile, 10001, 10001)
    runtime.mkdir(mode=0o755)
    state.mkdir(mode=0o700)
    trusted = root / "root.jsonl"
    trusted.touch()
    env = root / ".env"
    env.write_text(f"SHELFSPACE_IMAGE={expected['1.0.0'][1]}\nSHELFSPACE_PROFILE_PATH={profile}\n"
                   f"SHELFSPACE_UPDATER_SOCKET_PATH={runtime}\n")
    compose = root / "compose.yaml"
    compose.write_text((ROOT / "compose.yaml").read_text())
    override = root / "updater.yaml"
    override.write_text((ROOT / "compose.updater.example.yaml").read_text() + '''
    healthcheck:
      test: ["CMD-SHELL", "python server.py healthcheck && test $(python shelfspace/version.py server) != 1.2.0"]
      interval: 1s
      retries: 2
      start_period: 3s
    ports: !reset []
''')
    deployment = LocalDeployment({
        "project": name, "project_dir": str(root), "profile_dir": str(profile),
        "socket_dir": str(runtime), "state_dir": str(state), "repository_id": 1,
        "trusted_root": str(trusted), "env_file": str(env), "compose_files": [str(compose), str(override)],
    }, expected)
    password = secrets.token_urlsafe(40)
    # Use the production offline path with a password file on the service's tmpfs.
    init = '''
import os, sys
from pathlib import Path
from shelfspace.production import main
os.umask(0o077)
password = Path("/tmp/test-password")
password.write_text(sys.stdin.read())
raise SystemExit(main(["init", "--password-file", str(password)]))
'''
    try:
        result = subprocess.run(
            ["docker", "compose", "--project-name", name, "--env-file", str(env), "-f", str(compose),
             "-f", str(override), "run", "--rm", "-T", "--no-deps", "--entrypoint", "python", "shelfspace", "-c", init],
            input=password, text=True, capture_output=True, timeout=90,
        )
        assert result.returncode == 0, result.stderr
        assert check_profile(profile) == "0010"
        collection = profile / "shelfspace.sqlite3"
        with closing(sqlite3.connect(collection)) as db, db:
            assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name GLOB 'jellyfin_*'").fetchone()
            db.execute("INSERT INTO media_titles(id,media_type,title) VALUES (1,'movie','Original film')")
            db.execute("INSERT INTO collection_items(id,title_id,ownership_status,progress) VALUES (2,1,'owned','Watched')")
        artwork = profile / "artworks" / "test.png"
        artwork.parent.mkdir(exist_ok=True)
        artwork.write_bytes(b"original artwork")
        os.chown(artwork.parent, 10001, 10001)
        os.chown(artwork, 10001, 10001)
        with closing(sqlite3.connect(profile / "security.sqlite3")) as db, db:
            db.execute("INSERT INTO owner_sessions VALUES (?, ?)", ("test-session", int(time.time()) + 1800))
        deployment.start(expected["1.0.0"][1], "1.0.0")
        updater = Updater(deployment)

        for version, phase in [("1.1.0", "installed"), ("1.2.0", "recovered"), ("1.3.0", "recovered")]:
            assert updater.request({"operation": "install", "version": version, "channel": "stable"})["accepted"]
            deadline = time.monotonic() + 120
            while updater.status()["busy"] and time.monotonic() < deadline:
                time.sleep(.2)
            assert updater.status()["phase"] == phase, updater.status()
            assert check_profile(profile) == "0011"
            if phase == "recovered":
                assert updater.state["restored"]
            with closing(sqlite3.connect(collection.as_uri() + "?mode=ro", uri=True)) as db:
                assert db.execute("PRAGMA foreign_key_check").fetchone() is None
                assert db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name GLOB 'jellyfin_*' "
                                  "ORDER BY name").fetchall() == [
                    ("jellyfin_config",), ("jellyfin_matches",), ("jellyfin_media",)]
                assert db.execute("SELECT t.title, i.ownership_status, i.progress FROM collection_items i "
                                  "JOIN media_titles t ON i.title_id=t.id WHERE i.id=2 AND t.id=1").fetchone() == (
                    "Original film", "owned", "Watched")
            assert artwork.read_bytes() == b"original artwork"
            with closing(sqlite3.connect(profile / "security.sqlite3")) as db:
                assert db.execute("SELECT 1 FROM owner_sessions WHERE digest='test-session'").fetchone()
            assert deployment.container()["Config"]["Image"] == expected["1.1.0"][1]
            assert updater.snapshot_path().is_dir()
        print("Disposable Linux Compose upgrades, schema migration, migration and health failure recovery, and profile preservation passed.")
    finally:
        deployment.compose("down", timeout=120)
        for _, image in expected.values():
            docker("image", "rm", image)


def main(base):
    if sys.platform != "linux" or os.geteuid() != 0:
        raise SystemExit("Run this integration test on an isolated Linux Docker host with root access.")
    test_root = Path(os.environ.get("SHELFSPACE_TEST_ROOT", "/var/lib"))
    with tempfile.TemporaryDirectory(dir=test_root, prefix="slf-") as directory:
        exercise(Path(directory), base)


if __name__ == "__main__":
    main(sys.argv[1])
