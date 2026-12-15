"""Optional Linux host updater. Run from a protected host checkout, outside Docker."""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import socketserver
import sqlite3
import stat
import subprocess
import sys
import time
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from shelfspace.instance import instance_lock
from shelfspace.transfer_activation import durable_replace, sync_file
from shelfspace.update_catalog import (CHANNELS, DIGEST, Catalogue, Source, UpdateError, json_body, version_key)
from shelfspace.update_ipc import MAINTENANCE, MAX_MESSAGE, SOCKET_NAME

SERVICE = "shelfspace"
PROFILE_TARGET = "/var/lib/shelfspace"
SOCKET_TARGET = "/run/shelfspace-updater"
ACTIVE = {"preparing", "downloading", "verifying", "space", "stopping", "backup", "activating",
          "validating", "recovering", "starting_previous", "recovery_required"}
RESTORE = {"activating", "validating", "recovering", "recovery_required"}
STOPPED = RESTORE | {"stopping", "backup", "starting_previous"}
LOG = logging.getLogger(__name__)
RESERVE = 256 * 1024 ** 2


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def atomic_json(path, data):
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    sync_file(temp)
    durable_replace(temp, path)


def protected(path, *, directory=False):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path:
        raise UpdateError("Updater configuration requires canonical absolute paths.")
    for parent in path.parents:
        info = parent.stat()
        if info.st_uid != 0 or info.st_mode & 0o022:
            raise UpdateError("Updater path ancestors must be protected from other writers.")
    info = path.stat()
    if (info.st_uid != 0 or info.st_mode & 0o022
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise UpdateError("Updater paths must be root-owned and protected from other writers.")
    return path


def ensure_tree(root):
    device = root.stat().st_dev
    for path in root.rglob("*"):
        info = path.lstat()
        if (info.st_dev != device or stat.S_IMODE(info.st_mode) & 0o7000
                or not (stat.S_ISDIR(info.st_mode) and not os.path.ismount(path)
                        or stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
            raise UpdateError("The profile must contain only ordinary files and directories on one volume.")
        yield path, info


def tree_hash(root):
    digest = hashlib.sha256()
    entries = [(root, root.stat()), *sorted(ensure_tree(root), key=lambda row: row[0])]
    for path, info in entries:
        digest.update(json.dumps([path.relative_to(root).as_posix(), info.st_uid, info.st_gid,
                                  stat.S_IMODE(info.st_mode), stat.S_ISDIR(info.st_mode)]).encode())
        if stat.S_ISREG(info.st_mode):
            with path.open("rb") as stream:
                digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def sync_directory(path):
    descriptor = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def copy_profile(source, target):
    paths = [(source, source.stat()), *sorted(ensure_tree(source), key=lambda row: len(row[0].parts))]
    target.mkdir(mode=0o700)
    for path, info in paths:
        out = target / path.relative_to(source)
        if path != source:
            if stat.S_ISDIR(info.st_mode):
                out.mkdir(mode=0o700)
            else:
                shutil.copy2(path, out)
        os.chown(out, info.st_uid, info.st_gid)
        os.chmod(out, stat.S_IMODE(info.st_mode))
        if stat.S_ISREG(info.st_mode):
            sync_file(out)
    for path, info in reversed(paths):
        if stat.S_ISDIR(info.st_mode):
            sync_directory(target / path.relative_to(source))
    sync_directory(target.parent)
    if tree_hash(source) != tree_hash(target):
        raise UpdateError("The complete-profile backup failed verification.")


def check_profile(root):
    for name in ("shelfspace.sqlite3", "security.sqlite3"):
        path = root / name
        if not path.is_file() or path.is_symlink():
            raise UpdateError("The profile is missing a required database.")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            if db.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise UpdateError("A profile database failed validation.")
            if name == "shelfspace.sqlite3":
                row = db.execute("SELECT version_num FROM alembic_version").fetchone()
                if not row or not re.fullmatch(r"[0-9]{4}", row[0]):
                    raise UpdateError("The profile schema is unknown.")
                schema = row[0]
            elif not db.execute("SELECT 1 FROM owner WHERE id=1").fetchone():
                raise UpdateError("The profile is missing the owner account.")
    return schema


@contextmanager
def lock_stopped_profile(root):
    import fcntl

    descriptor = os.open(root / "instance.lock", os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        file = os.fstat(descriptor)
        if not stat.S_ISREG(file.st_mode) or file.st_nlink != 1:
            raise UpdateError("The profile lock is not a regular file.")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise UpdateError("Another process still owns the profile.") from None
        yield
    finally:
        os.close(descriptor)


def verify_backup(root, scratch):
    with TemporaryDirectory(dir=scratch) as directory:
        check = Path(directory)
        for name in ("shelfspace.sqlite3", "security.sqlite3"):
            for suffix in ("", "-wal", "-shm"):
                path = root / (name + suffix)
                if path.exists():
                    shutil.copyfile(path, check / path.name)
        check_profile(check)


class Deployment:
    def __init__(self, config):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", config["project"]):
            raise UpdateError("Set one explicit Docker Compose project name.")
        self.source = Source(config.get("repository", Source().repo))
        self.repository_id = config["repository_id"]
        if type(self.repository_id) is not int or self.repository_id <= 0:
            raise UpdateError("Pin the GitHub repository's numeric ID in the updater configuration.")
        self.trusted_root = protected(config["trusted_root"])
        self.project = config["project"]
        self.project_dir = protected(config["project_dir"], directory=True)
        self.profile = Path(config["profile_dir"])
        if (not self.profile.is_absolute() or self.profile.resolve() != self.profile
                or self.profile == self.profile.parent or os.path.ismount(self.profile)):
            raise UpdateError("Use a dedicated profile directory below a Linux filesystem mount.")
        # The parent stays under administrator control so rollback can replace only this directory.
        protected(self.profile.parent, directory=True)
        self.state = protected(config["state_dir"], directory=True)
        self.runtime = protected(config["socket_dir"], directory=True)
        if (len({self.profile, self.state, self.runtime}) != 3 or any(
            parent in child.parents for parent in (self.profile, self.state, self.runtime)
            for child in (self.profile, self.state, self.runtime) if parent != child
        )):
            raise UpdateError("Profile, persistent updater state and socket directories must be separate.")
        if self.state.stat().st_mode & 0o077:
            raise UpdateError("The updater state directory must have mode 0700.")
        self.socket_group = config.get("socket_group", 10001)
        if type(self.socket_group) is not int or not 1 <= self.socket_group <= 65535:
            raise UpdateError("Invalid socket group.")
        files = config["compose_files"]
        if not isinstance(files, list) or not 1 <= len(files) <= 4:
            raise UpdateError("Specify the administrator-managed Compose files.")
        self.files = [protected(file) for file in files]
        self.env = protected(config["env_file"])
        self.overlay = self.state / "active-image.json"
        self.catalogue = Catalogue(self.source)

    def command(self, args, *, timeout=60):
        env = os.environ.copy()
        for key in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME", "DOCKER_HOST", "DOCKER_CONTEXT", "GH_HOST"):
            env.pop(key, None)
        env["GH_PROMPT_DISABLED"] = "1"
        try:
            return subprocess.run(args, cwd=self.project_dir, env=env, text=True, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, check=True, timeout=timeout).stdout
        except (OSError, subprocess.SubprocessError):
            raise UpdateError(f"The host operation {args[0]} could not complete.") from None

    def compose(self, *args, timeout=60):
        command = ["docker", "--host", "unix:///var/run/docker.sock", "compose", "--project-name", self.project,
                   "--project-directory", str(self.project_dir), "--env-file", str(self.env)]
        for path in self.files + ([self.overlay] if self.overlay.exists() else []):
            command.extend(("-f", str(path)))
        return self.command(command + list(args), timeout=timeout)

    def docker(self, *args, timeout=60):
        return self.command(["docker", "--host", "unix:///var/run/docker.sock", *args], timeout=timeout)

    def permitted(self, image):
        return isinstance(image, str) and image.startswith(self.source.image + "@") and DIGEST.fullmatch(image.split("@", 1)[1])

    def configuration(self):
        raw = json.loads(self.compose("config", "--format", "json"))
        service = raw["services"][SERVICE]
        image = service.pop("image", None)
        if (not self.permitted(image) or service.get("build") or service.get("privileged")
                or service.get("network_mode") == "host" or service.get("pid") == "host"
                or service.get("cap_add") or not service.get("read_only")
                or "ALL" not in service.get("cap_drop", ())
                or not any(option in {"no-new-privileges:true", "no-new-privileges"} for option in service.get("security_opt", ()))):
            raise UpdateError("The deployment is outside the supported pinned, non-privileged Compose configuration.")
        mounts = service.get("volumes", [])
        by_target = {item["target"]: item for item in mounts}
        required = ((PROFILE_TARGET, self.profile, False), (SOCKET_TARGET, self.runtime, True))
        for target, source, read_only in required:
            item = by_target.get(target, {})
            if (item.get("type") != "bind" or item.get("source") != str(source)
                    or item.get("read_only", False) != read_only):
                raise UpdateError("The profile and updater socket mounts do not match the provisioned paths.")
        if any(not item.get("read_only", False) and item["target"] != PROFILE_TARGET
               or "docker.sock" in str(item.get("source", "")) for item in mounts):
            raise UpdateError("The deployment contains an unsupported writable or Docker socket mount.")
        environment = service.get("environment", {})
        if (environment.get("SHELFSPACE_UPDATER_DIR") != SOCKET_TARGET
                or environment.get("SHELFSPACE_UPDATE_REPOSITORY", Source().repo).lower() != self.source.repo.lower()):
            raise UpdateError("The application's updater configuration does not match the host policy.")
        return image, raw

    def container(self, required=True):
        ids = self.compose("ps", "--all", "-q", SERVICE).split()
        if not ids and not required:
            return None
        if len(ids) != 1 or not re.fullmatch(r"[a-f0-9]{12,64}", ids[0]):
            raise UpdateError("The target must be exactly one Shelfspace container.")
        found, = json.loads(self.docker("inspect", ids[0]))
        labels = found["Config"]["Labels"]
        if labels.get("com.docker.compose.project") != self.project or labels.get("com.docker.compose.service") != SERVICE:
            raise UpdateError("The container does not belong to the managed Compose service.")
        mounts = {mount["Destination"]: mount for mount in found["Mounts"]}
        if (mounts.get(PROFILE_TARGET, {}).get("Source") != str(self.profile)
                or mounts.get(SOCKET_TARGET, {}).get("Source") != str(self.runtime)
                or mounts[SOCKET_TARGET].get("RW") or not mounts[PROFILE_TARGET].get("RW")
                or found["Config"].get("User") != "10001:10001"
                or found["HostConfig"]["Privileged"] or not found["HostConfig"]["ReadonlyRootfs"]
                or "ALL" not in (found["HostConfig"].get("CapDrop") or [])
                or any(mount.get("RW") and target != PROFILE_TARGET or "docker.sock" in str(mount.get("Source", ""))
                       for target, mount in mounts.items())):
            raise UpdateError("The running container does not match the provisioned security boundaries.")
        return found

    def profile_schema(self, live):
        # Read inside the existing service as its normal unprivileged user.
        script = (
            "import sqlite3; "
            "db=sqlite3.connect('file:/var/lib/shelfspace/shelfspace.sqlite3?mode=ro', uri=True); "
            "db.execute('PRAGMA trusted_schema=OFF'); "
            "print(db.execute('SELECT version_num FROM alembic_version').fetchone()[0])"
        )
        schema = self.docker("exec", live["Id"], "python", "-c", script).strip()
        if not re.fullmatch(r"[0-9]{4}", schema):
            raise UpdateError("The running profile schema could not be identified.")
        return schema

    def select_image(self, image):
        if not self.permitted(image):
            raise UpdateError("The image is outside the provisioned registry.")
        atomic_json(self.overlay, {"services": {SERVICE: {"image": image}}})

    def pull(self, release):
        if not self.permitted(release.image):
            raise UpdateError("The image is outside the provisioned registry.")
        with TemporaryDirectory(dir=self.state) as directory:
            bundle = Path(directory) / "provenance.jsonl"
            data = json_body(release.provenance)
            if not isinstance(data, dict):
                raise UpdateError("The release provenance bundle is invalid.")
            bundle.write_text(json.dumps(data) + "\n", encoding="utf-8")
            try:
                identities = self.command([
                    "gh", "attestation", "verify", f"oci://{release.image}",
                    "--bundle", str(bundle), "--custom-trusted-root", str(self.trusted_root),
                    "--repo", self.source.repo, "--source-ref", f"refs/tags/{release.tag}",
                    "--source-digest", release.revision, "--deny-self-hosted-runners",
                    "--signer-workflow", f"{self.source.repo}/.github/workflows/server-publish.yml",
                    "--format", "json", "--jq", ".[].verificationResult.signature.certificate.sourceRepositoryIdentifier",
                ], timeout=90).splitlines()
                if identities != [str(self.repository_id)]:
                    raise UpdateError("The signing repository ID did not match.")
            except UpdateError:
                raise UpdateError("Publisher verification failed. Check the release provenance and host trust configuration.") from None
        self.docker("pull", "--platform", "linux/amd64", release.image, timeout=1200)
        found, = json.loads(self.docker("image", "inspect", release.image))
        labels = found["Config"]["Labels"]
        if (release.image not in found["RepoDigests"] or found["Os"] != "linux" or found["Architecture"] != "amd64"
                or labels.get("org.opencontainers.image.version") != release.version
                or labels.get("org.opencontainers.image.revision") != release.revision):
            raise UpdateError("The downloaded image does not match the signed Server release.")

    def stop(self):
        if self.container(required=False):
            self.compose("stop", SERVICE, timeout=120)
            stopped = self.container(required=False)
            if stopped and (stopped["State"]["Running"] or stopped["State"]["ExitCode"] != 0):
                raise UpdateError("Shelfspace did not shut down cleanly.")

    def start(self, image, version):
        self.select_image(image)
        self.compose("up", "-d", "--no-deps", "--no-build", "--pull", "never", "--force-recreate", SERVICE, timeout=120)
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            found = self.container()
            if found["Config"]["Image"] != image:
                raise UpdateError("The recreated container is using a different image.")
            state = found["State"]
            if state.get("Health", {}).get("Status") == "healthy" and state["Running"]:
                installed = self.docker("exec", found["Id"], "python", "shelfspace/version.py", "server").strip()
                if installed == version:
                    return
                raise UpdateError("The restarted Server reported an unexpected version.")
            if not state["Running"] or state.get("Health", {}).get("Status") == "unhealthy":
                break
            time.sleep(2)
        raise UpdateError("The container failed the startup health check.")


class Updater:
    def __init__(self, deployment):
        self.deploy = deployment
        self.path = deployment.state / "operation.json"
        self.marker = deployment.runtime / MAINTENANCE
        self.lock = Lock()
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {"phase": "idle", "history": []}

    def write(self, phase, message, **fields):
        with self.lock:
            updated = self.state | fields | {"phase": phase, "message": message}
            atomic_json(self.path, updated)
            self.state = updated

    def finish(self, phase, message):
        with self.lock:
            history = [dict(at=now(), version=self.state.get("version", ""), message=message), *self.state["history"]][:20]
            updated = self.state | {"phase": phase, "message": message, "history": history}
            atomic_json(self.path, updated)
            self.state = updated
            self.marker.unlink(missing_ok=True)
            sync_directory(self.marker.parent)

    def status(self):
        with self.lock:
            return {key: self.state[key] for key in ("phase", "message", "version", "history") if key in self.state} | {
                "busy": self.state["phase"] in ACTIVE,
            }

    def request(self, payload):
        if not isinstance(payload, dict):
            raise UpdateError("Invalid updater request.")
        action = payload.get("operation")
        if payload == {"operation": "status"}:
            return self.status()
        if (set(payload) != {"operation", "version", "channel"} or action not in ("download", "install")
                or payload["channel"] not in CHANNELS):
            raise UpdateError("Unsupported updater request.")
        try:
            version_key(payload["version"])
        except ValueError:
            raise UpdateError("Invalid update version.") from None
        with self.lock:
            if self.state["phase"] in ACTIVE:
                raise UpdateError("An update is already active or requires offline recovery.")
            if action == "download" and self.state["phase"] == "downloaded" and self.state["version"] == payload["version"]:
                return {"accepted": True}
            updated = {"phase": "preparing", "message": "Validating the selected release.",
                       "version": payload["version"], "action": action, "id": uuid.uuid4().hex,
                       "history": self.state["history"]}
            atomic_json(self.path, updated)
            self.state = updated
            if action == "install":
                try:
                    self.marker.touch()
                    sync_file(self.marker)
                    sync_directory(self.marker.parent)
                except OSError:
                    self.marker.unlink(missing_ok=True)
                    self.state.update(phase="failed", message="Could not enter maintenance mode.")
                    atomic_json(self.path, self.state)
                    raise UpdateError("Could not enter maintenance mode.") from None
        Thread(target=self.run, args=(payload["channel"],), daemon=True).start()
        return {"accepted": True}

    def config_matches(self):
        _, configuration = self.deploy.configuration()
        if configuration != self.state["config"]:
            raise UpdateError("Compose configuration changed during the update. Restore it before recovery.")

    def snapshot_path(self):
        return self.deploy.state / f"backup-{self.state['id']}"

    def run(self, channel):
        try:
            image, configuration = self.deploy.configuration()
            live = self.deploy.container()
            if live["Config"]["Image"] != image or not live["State"]["Running"]:
                raise UpdateError("The running deployment is not the provisioned pinned image.")
            old, = json.loads(self.deploy.docker("image", "inspect", image))
            version = old["Config"]["Labels"].get("org.opencontainers.image.version")
            release = self.deploy.catalogue.exact(self.state["version"])
            if live.get("Image") != old.get("Id") or not isinstance(version, str):
                raise UpdateError("The installed build could not be identified. Use the manual deployment guide.")
            if version_key(release.version) <= version_key(version) or channel == "stable" and release.channel != "stable":
                raise UpdateError("This update would downgrade the application or is outside the selected channel.")
            if not release.compatible(self.deploy.profile_schema(live)):
                raise UpdateError("The installed profile schema is outside the release's supported range.")
            self.write("downloading", "Verifying publisher provenance and downloading the image.",
                       previous=image, previous_version=version, config=configuration)
            self.deploy.pull(release)
            if self.state["action"] == "download":
                self.finish("downloaded", "Image downloaded and publisher verified.")
                return
            self.write("space", "Checking free space for the verified profile backup and rollback.")
            size = sum(info.st_size for _, info in ensure_tree(self.deploy.profile) if stat.S_ISREG(info.st_mode))
            for folder in (self.deploy.state, self.deploy.profile.parent):
                if shutil.disk_usage(folder).free < 2 * size + RESERVE:
                    raise UpdateError("There is not enough space for a complete backup and rollback.")
            self.config_matches()
            self.write("stopping", "Stopping Shelfspace gracefully.")
            self.deploy.stop()
            with lock_stopped_profile(self.deploy.profile):
                list(ensure_tree(self.deploy.profile))
                self.write("backup", "Saving and verifying the stopped collection and owner profile.")
                if not release.compatible(check_profile(self.deploy.profile)):
                    raise UpdateError("The stopped profile schema changed.")
                backup = self.snapshot_path()
                copy_profile(self.deploy.profile, backup)
                verify_backup(backup, self.deploy.state)
                self.write("activating", "Recreating Shelfspace from the verified image.", backup_hash=tree_hash(backup))
            self.config_matches()
            self.write("validating", "Starting Shelfspace and checking its installed version and health.")
            self.deploy.start(release.image, release.version)
            self.finish("installed", f"Shelfspace {release.version} installed and healthy.")
        except Exception as error:
            if isinstance(error, UpdateError):
                message = str(error)
            else:
                LOG.exception("Host update failed.")
                message = "A host operation failed during the update."
            if self.state["phase"] in STOPPED:
                self.recover(message)
            else:
                self.finish("failed", message)

    def recover(self, message):
        phase = self.state["phase"]
        try:
            self.config_matches()
            if phase in RESTORE and self.state.get("backup_hash") and not self.state.get("restored"):
                self.write("recovering", "Restoring the previous verified profile and image.")
                # A crash can occur after the directory was moved aside. Preserve it on retries.
                profile = self.deploy.profile
                failed = profile.with_name(f".{profile.name}-failed-{self.state['id']}")
                restored = profile.with_name(f".{profile.name}-restore-{uuid.uuid4().hex}")
                backup = self.snapshot_path()
                if tree_hash(backup) != self.state["backup_hash"]:
                    raise UpdateError("The recovery copy failed verification.")
                found = self.deploy.container(required=False)
                if found:
                    # A failed new process may return nonzero; Docker must still have stopped it.
                    self.deploy.compose("stop", SERVICE, timeout=120)
                    found = self.deploy.container(required=False)
                    if found and (found["State"]["Running"] or found["State"].get("Restarting")):
                        raise UpdateError("The replacement container is still running.")
                if failed.exists() and profile.exists():
                    if tree_hash(profile) != self.state["backup_hash"]:
                        raise UpdateError("Recovery paths need administrator review.")
                else:
                    copy_profile(backup, restored)
                    verify_backup(restored, self.deploy.state)
                    if profile.exists():
                        durable_replace(profile, failed)
                    durable_replace(restored, profile)
                self.write("starting_previous", "Starting the previous image against the restored profile.", restored=True)
            self.deploy.start(self.state["previous"], self.state["previous_version"])
            self.finish("recovered", f"{message} The previous deployment is healthy again.")
        except Exception:
            LOG.exception("Automatic update recovery stopped.")
            self.write("recovery_required", "Automatic recovery needs host administrator attention. The recovery files were retained.",
                       restored=self.state.get("restored", False) or not self.state.get("backup_hash"))

    def start_after_restart(self):
        phase = self.state["phase"]
        if phase in STOPPED:
            self.marker.touch()
            sync_file(self.marker)
            sync_directory(self.marker.parent)
            Thread(target=self.recover, args=("The updater restarted during installation.",), daemon=True).start()
        elif phase in ACTIVE:
            self.finish("failed", "The updater restarted before activation. The collection was not replaced.")
        elif self.marker.exists():
            self.marker.unlink()


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(2)
        try:
            line = self.rfile.readline(MAX_MESSAGE + 1)
            if not line.endswith(b"\n") or len(line) > MAX_MESSAGE:
                return
            answer = self.server.updater.request(json.loads(line))
        except (ValueError, RecursionError, UpdateError) as error:
            answer = {"error": str(error) if isinstance(error, UpdateError) else "Invalid updater request."}
        except OSError:
            return
        self.wfile.write(json.dumps(answer).encode() + b"\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    if sys.platform != "linux" or os.geteuid() != 0:
        raise SystemExit("Shelfspace Updater requires a dedicated, protected Linux host service with Docker access.")
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO)
    try:
        deployment = Deployment(json.loads(protected(args.config).read_text()))
        with instance_lock(deployment.state / "daemon.lock") as acquired:
            if not acquired:
                raise UpdateError("An updater already owns this configuration.")
            endpoint = deployment.runtime / SOCKET_NAME
            if endpoint.is_socket():
                endpoint.unlink()
            updater = Updater(deployment)
            with socketserver.UnixStreamServer(str(endpoint), Handler) as server:
                server.updater = updater
                os.chown(endpoint, 0, deployment.socket_group)
                os.chmod(endpoint, 0o660)
                updater.start_after_restart()
                server.serve_forever()
    except (OSError, ValueError, TypeError, KeyError, UpdateError) as error:
        LOG.error("Updater startup failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
