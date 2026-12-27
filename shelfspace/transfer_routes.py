"""Shared settings interface for Shelfspace Transfer."""

import errno
import secrets
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from zipfile import BadZipFile

from flask import abort, current_app, flash, g, redirect, render_template, request, send_file, session, url_for

from .backups import database_file, schema_head
from .editions import EDITIONS, Edition
from .routes import bp
from .transfer_activation import activate
from .transfer_archive import Preview, build_archive, stage_import
from .transfer_data import TransferError

LIFETIME = 30 * 60
TRANSFER_ERRORS = (TransferError, OSError, BadZipFile, sqlite3.Error, ValueError, TypeError, RuntimeError, RecursionError)


@dataclass(frozen=True)
class Draft:
    directory: Path
    owner: str
    token: str
    expires: float
    preview: Preview | None = None


def workspace():
    return current_app.config["DATA_DIR"] / "temporary"


def go_to_transfer():
    return redirect(url_for("main.transfer_page"), code=303)


def owner():
    if identity := g.get("owner_identity"):
        return identity
    if "transfer_owner" not in session:
        session["transfer_owner"] = secrets.token_urlsafe(32)
    return session["transfer_owner"]


def draft(kind):
    return current_app.extensions.get(f"transfer_{kind}")


def set_draft(kind, value):
    current_app.extensions[f"transfer_{kind}"] = value


def matches_token(provided, expected):
    return secrets.compare_digest(provided.encode("utf-8"), expected.encode("ascii"))


def owned_draft(kind):
    active = draft(kind)
    if active and active.owner == owner() and active.expires > time.monotonic():
        return active
    return None


def delete_directory(path):
    try:
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError:
        # A download can still hold a file open on Windows. Startup or later pruning can retry.
        current_app.logger.warning("Transfer scratch files could not be cleared.")


def prune():
    store = current_app.extensions.get("owner_store")
    for kind in ("import", "export"):
        active = draft(kind)
        if active and (active.expires <= time.monotonic() or store and not store.active(active.owner)):
            delete_directory(active.directory)
            set_draft(kind, None)
    protected = {active.directory for kind in ("import", "export") if (active := draft(kind))}
    for path in workspace().glob("transfer-*-*"):
        if path not in protected and path.is_dir() and not path.is_symlink() and time.time() - path.stat().st_mtime > LIFETIME:
            delete_directory(path)


def start(kind):
    directory = Path(tempfile.mkdtemp(prefix=f"transfer-{kind}-", dir=workspace()))
    return Draft(directory, owner(), secrets.token_urlsafe(32), time.monotonic() + LIFETIME)


def problem(error, action):
    if isinstance(error, TransferError):
        return str(error)
    if isinstance(error, OSError) and (error.errno == errno.ENOSPC or getattr(error, "winerror", None) == 112):
        return "There is not enough free space to complete Shelfspace Transfer."
    current_app.logger.warning("Shelfspace Transfer %s failed (%s).", action, type(error).__name__)
    return f"Shelfspace could not {action}. Check that the archive and profile are accessible and try again."


@bp.get("/settings/transfer")
def transfer_page():
    active = owned_draft("import")
    preview = active.preview if active else None
    source_name = EDITIONS[Edition(preview.manifest["source_edition"])].name if preview else None
    return render_template("transfer.html", staged=active, preview=preview, source_name=source_name,
                           ready=owned_draft("export"), schema_head=schema_head(),
                           recovered=current_app.extensions.get("transfer_recovered"))


@bp.post("/settings/transfer/export")
def transfer_export():
    prune()
    existing = draft("export")
    if existing and existing.owner != owner():
        flash("Another browser has a Transfer export ready. Wait for it to expire.", "error")
        return go_to_transfer()
    generated = None
    try:
        generated = start("export")
        build_archive(current_app.config["DATA_DIR"], database_file(), generated.directory, Edition(current_app.config["EDITION"]))
    except TRANSFER_ERRORS as error:
        if generated:
            delete_directory(generated.directory)
        flash(problem(error, "prepare the export"), "error")
    else:
        if existing:
            delete_directory(existing.directory)
        set_draft("export", generated)
        flash("Your verified Shelfspace Transfer archive is ready to download.")
    return go_to_transfer()


@bp.get("/settings/transfer/download/<token>")
def transfer_download(token):
    ready = owned_draft("export")
    if ready is None or not matches_token(token, ready.token):
        abort(404)
    path = ready.directory / "collection.shelfspace"
    if not path.is_file():
        flash("The prepared export is unavailable. Prepare it again.", "error")
        return go_to_transfer()
    exported = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    response = send_file(path, as_attachment=True,
                         mimetype="application/zip", conditional=False,
                         download_name=f"shelfspace-transfer-{exported:%Y-%m-%d}.shelfspace")
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.post("/settings/transfer/preview")
def transfer_preview():
    prune()
    if draft("import"):
        flash("A validated import is already waiting. Confirm or cancel it before starting another.", "error")
        return go_to_transfer()
    archive = request.files.get("archive")
    if archive is None or not archive.filename:
        flash("Choose a .shelfspace archive to validate.", "error")
        return go_to_transfer()
    candidate = None
    try:
        candidate = start("import")
        preview = stage_import(archive.stream, candidate.directory)
    except TRANSFER_ERRORS as error:
        if candidate:
            delete_directory(candidate.directory)
        flash(problem(error, "validate the archive"), "error")
    else:
        set_draft("import", Draft(candidate.directory, candidate.owner, candidate.token,
                                  time.monotonic() + LIFETIME, preview))
    return go_to_transfer()


def confirmed_draft():
    prune()
    active = owned_draft("import")
    if active is None or not matches_token(request.form.get("token", ""), active.token):
        flash("This preview is unavailable or has expired. Validate the archive again.", "error")
        return None
    return active


@bp.post("/settings/transfer/cancel")
def transfer_cancel():
    active = confirmed_draft()
    if active:
        delete_directory(active.directory)
        set_draft("import", None)
        flash("Import cancelled. Your collection was not changed.")
    return go_to_transfer()


@bp.post("/settings/transfer/activate")
def transfer_activate():
    active = confirmed_draft()
    if active is None:
        return go_to_transfer()
    if request.form.get("confirm") != "replace":
        flash("Confirm replacement before importing the collection.", "error")
        return go_to_transfer()
    try:
        from .jellyfin import config, retire
        previous = config()
        backup = activate(current_app.config["DATA_DIR"], active.directory, active.preview)
    except TRANSFER_ERRORS as error:
        if current_app.extensions["profile_access"].recovery_needed:
            return problem(error, "import the collection"), 503
        flash(problem(error, "import the collection"), "error")
    else:
        retire(previous)
        flash(f"Collection imported. The previous collection was saved as {backup}.", "success")
    finally:
        set_draft("import", None)
        delete_directory(active.directory)
    return go_to_transfer()
