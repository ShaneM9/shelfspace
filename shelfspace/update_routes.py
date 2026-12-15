"""Edition-aware update preferences, cached discovery and Settings routes."""

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock, Thread

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from .backups import schema_head
from .transfer_activation import durable_replace, sync_file
from .update_catalog import CHANNELS, Catalogue, Source, UpdateError
from .update_ipc import call
from .version import version_for

bp = Blueprint("updates", __name__)
PERIODS = (0, 6, 24, 168)
MIN_REFRESH = 60
DEFAULT = {"channel": "stable", "interval": 0, "auto_download": False, "dismissed": None}


class UpdateManager:
    def __init__(self, root, edition, updater_dir=None):
        self.edition = edition
        self.version = version_for(edition)
        self.schema = schema_head() if edition == "server" else None
        self.catalogue = Catalogue(Source(os.environ.get("SHELFSPACE_UPDATE_REPOSITORY", Source().repo)))
        self.path = root / "update-preferences.json"
        self.cached_check = root / "update-last-check.json"
        self.updater_dir = updater_dir
        self.lock = Lock()
        self.prefs = DEFAULT.copy()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("channel") in CHANNELS and data.get("interval") in PERIODS:
                self.prefs.update({key: data.get(key, value) for key, value in DEFAULT.items()})
        except (OSError, ValueError):
            pass
        self.release = None
        self.error = None
        self.checked = None
        try:
            check = json.loads(self.cached_check.read_text(encoding="utf-8"))
            if check.get("repo") == self.catalogue.source.repo and check.get("channel") == self.prefs["channel"]:
                timestamp = datetime.fromisoformat(check["at"])
                if timestamp.tzinfo and timestamp <= datetime.now(timezone.utc):
                    self.checked = timestamp
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
        self.checked_current = False
        self.checking = False
        self.last_attempt = 0
        self.stopped = Event()

    def change(self, **changes):
        with self.lock:
            updated = self.prefs | changes
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(updated), encoding="utf-8")
            sync_file(temporary)
            durable_replace(temporary, self.path)
            if updated["channel"] != self.prefs["channel"]:
                self.release = None
                self.checked = None
                self.checked_current = False
                self.error = None
            self.prefs = updated

    def start_check(self):
        with self.lock:
            if self.checking or (self.last_attempt and time.monotonic() - self.last_attempt < MIN_REFRESH):
                return False
            self.checking = True
            self.last_attempt = time.monotonic()
            channel = self.prefs["channel"]
        Thread(target=self.run_check, args=(channel,), daemon=True).start()
        return True

    def run_check(self, channel):
        try:
            release, issue = self.catalogue.check(self.version, channel, self.schema, edition=self.edition)
        except UpdateError as error:
            with self.lock:
                if channel == self.prefs["channel"]:
                    self.error = str(error)
        else:
            with self.lock:
                if channel != self.prefs["channel"]:
                    return
                self.release, self.error = release, issue
                self.checked_current = True
                if not issue:
                    self.checked = datetime.now(timezone.utc)
                    try:
                        temporary = self.cached_check.with_suffix(".tmp")
                        temporary.write_text(json.dumps({"at": self.checked.isoformat(), "channel": channel,
                                                         "repo": self.catalogue.source.repo}), encoding="utf-8")
                        sync_file(temporary)
                        durable_replace(temporary, self.cached_check)
                    except OSError:
                        pass
                auto = self.prefs["auto_download"] and self.updater_dir and release
            if auto:
                try:
                    call(self.updater_dir, "download", version=release.version, channel=channel)
                except UpdateError:
                    pass
        finally:
            with self.lock:
                self.checking = False

    def schedule(self):
        def loop():
            while not self.stopped.wait(30):
                interval = self.prefs["interval"]
                if self.last_attempt:
                    elapsed = time.monotonic() - self.last_attempt
                elif self.checked:
                    elapsed = (datetime.now(timezone.utc) - self.checked).total_seconds()
                else:
                    elapsed = float("inf")
                if interval and elapsed >= interval * 3600:
                    self.start_check()
        Thread(target=loop, daemon=True).start()

    def result(self):
        with self.lock:
            return {"checking": self.checking, "checked": self.checked.isoformat(timespec="seconds") if self.checked else None,
                    "version": self.release.version if self.release else None, "error": self.error}


def manager():
    return current_app.extensions["updates"]


def back():
    return redirect(url_for("updates.page"), code=303)


def host_state(state):
    try:
        return call(state.updater_dir, "status") | {"connected": True}
    except UpdateError:
        return {"connected": False}


@bp.get("/settings/updates")
def page():
    state = manager()
    return render_template("updates.html", state=state, host=host_state(state), periods=PERIODS)


@bp.get("/api/updates/status")
def status():
    state = manager()
    return state.result() | {"updater": host_state(state)}


@bp.post("/settings/updates/check")
def check():
    if not manager().start_check():
        flash("An update check is already running or ran within the last minute.", "warning")
    return back()


@bp.post("/settings/updates/preferences")
def preferences():
    state = manager()
    channel = request.form.get("channel")
    interval = request.form.get("interval", 0, type=int)
    if channel not in CHANNELS or interval not in PERIODS:
        abort(400)
    state.change(channel=channel, interval=interval if state.edition == "server" else 0,
                 auto_download=bool(state.updater_dir and request.form.get("auto_download")))
    flash("Update preferences saved.", "success")
    return back()


@bp.post("/settings/updates/dismiss")
def dismiss():
    state = manager()
    if state.release:
        state.change(dismissed=state.release.version)
    return redirect(url_for("main.settings"), code=303)


def requested_update(operation):
    state = manager()
    if state.edition != "server" or state.updater_dir is None or not g.get("owner_identity"):
        abort(404)
    release = state.release
    if release is None or state.error or release.version != request.form.get("version"):
        flash("Check for updates again before continuing.", "error")
        return back()
    if operation == "install":
        if request.form.get("confirm") != "install":
            flash("Confirm the installation before continuing.", "error")
            return back()
        checked, wait = current_app.extensions["owner_store"].authenticate(
            request.form.get("password", ""), current_identity=g.owner_identity, verify_only=True,
        )
        if not checked:
            flash("Password verification is temporarily limited." if wait else "The owner password could not be verified.", "error")
            return back()
    try:
        call(state.updater_dir, operation, version=release.version, channel=state.prefs["channel"])
    except UpdateError as error:
        flash(str(error), "error")
    return back()


@bp.post("/settings/updates/download")
def download():
    return requested_update("download")


@bp.post("/settings/updates/install")
def install():
    return requested_update("install")
