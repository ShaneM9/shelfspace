import hmac
import logging
import re
import secrets
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import RLock

from flask import Flask, abort, render_template, request, session
from flask_migrate import Migrate, upgrade
from sqlalchemy import event
from werkzeug.exceptions import SecurityError

from .config import DEFAULTS, ROLES, TYPES, data_directory
from .editions import EDITIONS, TRUSTED_HOSTS, Edition
from .models import Setting, db
from .schema import prepare_upgrade
from .version import APP_VERSION


def configure_sqlite(connection, _):
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


def preferences():
    return DEFAULTS | {setting.key: setting.value for setting in db.session.scalars(db.select(Setting))}


def create_app(config=None, *, edition: Edition = Edition.DESKTOP):
    profile = EDITIONS[Edition(edition)]
    app = Flask(__name__)
    data = Path((config or {}).get("DATA_DIR") or data_directory(edition)).resolve()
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
                      EDITION_PROFILE=profile)
    db.init_app(app)
    migrations = Path(__file__).resolve().parent.parent / "migrations"
    Migrate(app, db, directory=str(migrations), render_as_batch=True)
    with app.app_context():
        event.listen(db.engine, "connect", configure_sqlite)
        if app.config["AUTO_MIGRATE"]:
            prepare_upgrade(Path(db.engine.url.database).resolve(), migrations, data / "backups")
            upgrade(directory=str(migrations))

    handler = RotatingFileHandler(data / "shelfspace.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    app.logger.addHandler(handler)

    from .routes import bp
    from .providers import ProviderService
    from .demo import demo_command

    app.register_blueprint(bp)
    app.cli.add_command(demo_command)
    app.extensions["providers"] = ProviderService(data)
    app.extensions["storage_lock"] = RLock()
    from .analytics_storage import StorageAnalysis
    app.extensions["storage_analysis"] = StorageAnalysis(data)

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    @app.before_request
    def protect():
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?", request.host):
            abort(400)
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("Origin")
            if origin and origin != request.host_url.rstrip("/"):
                abort(403)
            expected = session.get("csrf", "")
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
            if not expected or not hmac.compare_digest(expected, supplied):
                abort(403)
        if request.endpoint not in {"static", "main.health"}:
            from .retention import expire_if_due
            expire_if_due()

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        return response

    @app.context_processor
    def context():
        from .provider_info import PROVIDERS
        return {"csrf_token": csrf_token, "prefs": preferences(), "types": TYPES, "provider_info": PROVIDERS,
                "app_version": APP_VERSION, "edition_profile": profile,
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
