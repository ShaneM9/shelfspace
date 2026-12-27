import hmac
import logging
import os
import re
import secrets
import shutil
import time
from contextlib import nullcontext
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import TemporaryFile
from threading import RLock

from flask import Flask, Request, abort, g, render_template, request, session
from flask_migrate import Migrate, upgrade
from sqlalchemy import event
from werkzeug.exceptions import SecurityError

from .config import CATEGORY_LABELS, COLLECTIONS, DEFAULTS, ROLES, TYPES, data_directory
from .editions import EDITIONS, TRUSTED_HOSTS, Edition
from .instance import instance_lock
from .models import Setting, db
from .profile_access import ProfileAccess
from .schema import prepare_upgrade
from .version import version_for


PUBLIC_SERVER_ASSETS = frozenset((
    "app.css", "library.css", "app.js", "analytics.css", "analytics.js", "chart.umd.min.js",
    "chart-license.txt", "logo.svg", "logo.ico", "tmdb.svg", "flags.svg",
))

TRANSFER_WRITES = {
    "main.transfer_export", "main.transfer_preview", "main.transfer_activate", "main.transfer_cancel",
}


class ShelfspaceRequest(Request):
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        if self.path == "/settings/transfer/preview":
            return TemporaryFile(dir=self.environ["shelfspace.transfer_spool"])
        return super()._get_file_stream(total_content_length, content_type, filename, content_length)


def configure_sqlite(connection, _):
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def preferences():
    return DEFAULTS | {setting.key: setting.value for setting in db.session.scalars(db.select(Setting))}


def create_app(config=None, *, edition: Edition = Edition.DESKTOP):
    edition = Edition(edition)
    profile = EDITIONS[edition]
    app_version = version_for(edition)
    policy = (config or {}).get("SERVER_POLICY")
    if policy:
        if edition != Edition.SERVER:
            raise ValueError("Production authentication is available only in Server Edition.")
        profile = replace(profile, capabilities=replace(
            profile.capabilities, network_access="available", user_authentication="available"))
    app = Flask(__name__)
    app.request_class = ShelfspaceRequest
    data = Path((config or {}).get("DATA_DIR") or data_directory(edition)).resolve()
    store = None
    if policy:
        from .server_policy import MIB, SECURITY_DB, require_existing_profile
        from .server_security import OwnerStore, configure_owner, require_owner
        if data.is_relative_to(Path(app.static_folder).resolve()):
            raise ValueError("The persistent profile must be outside the public static directory.")
        require_existing_profile(data)
        store = OwnerStore(data / SECURITY_DB)
    else:
        if (data / "security.sqlite3").exists():
            raise RuntimeError("An authenticated Server Edition profile must use the production server launcher.")
        data.mkdir(parents=True, exist_ok=True)
    for folder in (*ROLES.values(), "temporary", "backups"):
        (data / folder).mkdir(exist_ok=True)
    for temp in (data / "temporary").iterdir():
        if temp.is_file() and temp.stat().st_mtime < time.time() - 86400:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
    app.config.update(
        DATA_DIR=data, SQLALCHEMY_DATABASE_URI=f"sqlite:///{(data / 'shelfspace.sqlite3').as_posix()}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False, SECRET_KEY=secrets.token_hex(32),
        MAX_CONTENT_LENGTH=1024 ** 3, MAX_FORM_MEMORY_SIZE=512 * 1024,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Strict",
        AUTO_MIGRATE=True,
    )
    app.config.update(config or {})
    app.config.update(DATA_DIR=data, TRUSTED_HOSTS=TRUSTED_HOSTS,
                      EDITION=edition, EDITION_PROFILE=profile)
    if policy:
        app.config.update(TRUSTED_HOSTS=[policy.hostname], MAX_CONTENT_LENGTH=policy.upload_bytes + MIB,
                          DEBUG=False, PROPAGATE_EXCEPTIONS=False)
        configure_owner(app, policy, store)
    db.init_app(app)
    migrations = Path(__file__).resolve().parent.parent / "migrations"
    Migrate(app, db, directory=str(migrations), render_as_batch=True)
    from .transfer_activation import ROLLBACK, recover_pending
    # Supported launchers already own the profile lock. Offline tools still need
    # exclusive access while inspecting recovery state and applying migrations.
    ownership = nullcontext(True) if app.config.get("PROFILE_LOCK_HELD") else instance_lock(data / "instance.lock")
    with ownership as acquired, app.app_context():
        if not acquired:
            raise RuntimeError("Stop the running Shelfspace instance before opening this profile from another process.")
        try:
            recovered = recover_pending(data, Path(db.engine.url.database).resolve())
        except Exception as exc:
            raise RuntimeError("Shelfspace could not recover the previous collection. Keep the recovery files and consult the Transfer recovery guide.") from exc
        if recovered:
            app.extensions["transfer_recovered"] = recovered
        try:
            (data / "temporary" / ROLLBACK).unlink(missing_ok=True)
        except OSError:
            pass
        for kind in ("import", "export"):
            for folder in (data / "temporary").glob(f"transfer-{kind}-*"):
                if folder.is_dir() and not folder.is_symlink():
                    shutil.rmtree(folder, ignore_errors=True)
        event.listen(db.engine, "connect", configure_sqlite)
        if app.config["AUTO_MIGRATE"]:
            prepare_upgrade(Path(db.engine.url.database).resolve(), migrations, data / "backups")
            upgrade(directory=str(migrations))

    handler = RotatingFileHandler(data / "shelfspace.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(handler)
    if policy:
        app.logger.setLevel(policy.log_level)

    from .routes import bp
    from . import jellyfin, transfer_routes
    with app.app_context():
        jellyfin.initialise(app)
    from .providers import ProviderService
    from .demo import demo_command

    app.register_blueprint(bp)
    from .update_routes import UpdateManager, bp as updates_blueprint
    from .update_ipc import MAINTENANCE
    configured_updater = os.environ.get("SHELFSPACE_UPDATER_DIR") if policy else None
    updater_dir = Path(configured_updater) if configured_updater else None
    updates = app.extensions["updates"] = UpdateManager(data, edition, updater_dir)
    app.register_blueprint(updates_blueprint)
    app.cli.add_command(demo_command)
    app.extensions["providers"] = ProviderService(data, app_version)
    app.extensions["storage_lock"] = RLock()
    access = app.extensions["profile_access"] = ProfileAccess()
    from .analytics_storage import StorageAnalysis
    app.extensions["storage_analysis"] = StorageAnalysis(data)

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    @app.before_request
    def protect():
        mutation = request.method in {"POST", "PUT", "PATCH", "DELETE"}
        public = request.endpoint in {"static", "main.health"}
        if policy:
            if request.endpoint == "static" and (request.view_args or {}).get("filename") not in PUBLIC_SERVER_ASSETS:
                return "Not found.", 404
            if not policy.permits_request(request, health=request.endpoint == "main.health"):
                return "Request does not match the configured Shelfspace origin.", 400
            if app.extensions.get("production_stopping") and request.endpoint != "main.health":
                return "Shelfspace is shutting down.", 503
            if not public:
                denial = require_owner(store)
                if denial is not None:
                    return denial
            if mutation and not policy.permits_mutation(request):
                abort(403)
            if request.endpoint and request.endpoint.startswith(("owner.", "updates.")):
                request.max_content_length = 16 * 1024
                request.max_form_parts = 8
        elif not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?", request.host):
            abort(400)
        if request.endpoint not in {"static", "main.health"}:
            exclusive = request.endpoint in TRANSFER_WRITES or request.endpoint in {"main.restore_backup", "updates.install"}
            if exclusive and app.extensions["jellyfin"].gate.locked():
                return "A Jellyfin operation is in progress. Try again when it finishes.", 503
            if not access.acquire(exclusive):
                if access.recovery_needed:
                    return "Restart Shelfspace to recover the previous collection.", 503
                return "Shelfspace Transfer is busy. Try again when it finishes.", 503
            g.profile_access = exclusive
            if updater_dir and (updater_dir / MAINTENANCE).exists():
                if request.endpoint not in {"updates.page", "updates.status"}:
                    return "Shelfspace is preparing a software update.", 503
        if request.endpoint == "main.transfer_preview":
            from .transfer_archive import ARCHIVE_LIMIT, MIB, require_space
            request.max_content_length = min(app.config["MAX_CONTENT_LENGTH"], ARCHIVE_LIMIT + MIB)
            if request.content_length and request.content_length > request.max_content_length:
                abort(413)
            request.max_form_parts = 8
            request.environ["shelfspace.transfer_spool"] = data / "temporary"
            try:
                require_space(data, (request.content_length or ARCHIVE_LIMIT) + 16 * MIB)
            except ValueError:
                return "There is not enough free space to receive this Transfer archive.", 507
        if request.endpoint in {"main.jellyfin_settings", "main.digital"}:
            request.max_content_length = 64 * 1024
            request.max_form_parts = 510
        if mutation:
            origin = request.headers.get("Origin")
            if not policy and origin and origin != request.host_url.rstrip("/"):
                abort(403)
            expected = session.get("csrf", "")
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
            if not expected or not hmac.compare_digest(expected.encode("utf-8"), supplied.encode("utf-8")):
                abort(403)
        if (not policy or g.get("owner_identity")) and not (request.endpoint or "").startswith("updates.") and request.endpoint not in {
            "static", "main.health", "main.transfer_page", "main.transfer_download", *TRANSFER_WRITES
        }:
            from .retention import expire_if_due
            expire_if_due()

    @app.teardown_request
    def release_profile(_error):
        exclusive = g.pop("profile_access", None)
        if exclusive is not None:
            try:
                db.session.remove()
            finally:
                access.release(exclusive)

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if policy:
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            if request.endpoint != "static":
                response.headers["Cache-Control"] = "private, no-store"
            if policy.secure and request.is_secure:
                response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    @app.context_processor
    def context():
        from .provider_info import PROVIDERS
        prefs = preferences() if not policy or g.get("owner_identity") else DEFAULTS
        return {"csrf_token": csrf_token, "prefs": prefs, "types": TYPES, "provider_info": PROVIDERS,
                "collections": COLLECTIONS, "category_labels": CATEGORY_LABELS,
                "owner_authenticated": bool(policy and g.get("owner_identity")),
                "app_version": app_version, "edition_profile": profile,
                "update_notice": updates.release if updates.release and updates.release.version != updates.prefs["dismissed"] and not updates.error else None,
                "capabilities": profile.capabilities}

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(500)
    def error(exc):
        if isinstance(exc, SecurityError):
            return "Invalid request host.", 400
        message = {400: "Check the submitted information and try again.",
                   403: "This action could not be verified. Reopen Shelfspace and try again.",
                   404: "That page or item could not be found.",
                   413: "That file exceeds the upload limit.",
                   500: "Shelfspace could not complete that request."}
        if request.path.startswith("/api/"):
            return {"error": message[exc.code]}, exc.code
        return render_template("error.html", status=exc.code, message=message[exc.code]), exc.code

    return app
