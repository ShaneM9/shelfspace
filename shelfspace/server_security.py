"""Single-owner security state kept outside the portable collection."""

import hashlib
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import timedelta
from threading import Lock

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

COOKIE_TOKEN = "owner_token"
LOGIN_WINDOW = 300
LOGIN_FAILURES = 8
PASSWORD_MIN = 15
PASSWORD_MAX = 128


def valid_password(password):
    return PASSWORD_MIN <= len(password) <= PASSWORD_MAX


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class OwnerStore:
    def __init__(self, path):
        self.path = path
        self.password_lock = Lock()

    @contextmanager
    def connect(self):
        # mode=rw makes disappearance of the security DB an error, even after startup.
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5)) as connection:
            with connection:
                yield connection

    @classmethod
    def initialise(cls, path, password):
        if not valid_password(password):
            raise ValueError(f"Choose a password between {PASSWORD_MIN} and {PASSWORD_MAX} characters.")
        encoded = generate_password_hash(password, method="scrypt:32768:8:1")
        # Exclusive creation under the profile lock. The file never has default credentials.
        import os

        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(handle)
        store = cls(path)
        try:
            with store.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("""CREATE TABLE owner (
                    id INTEGER PRIMARY KEY CHECK (id = 1), password_hash TEXT NOT NULL,
                    signing_key TEXT NOT NULL, failures INTEGER NOT NULL, window_start INTEGER NOT NULL
                )""")
                connection.execute("CREATE TABLE owner_sessions (digest TEXT PRIMARY KEY, expires INTEGER NOT NULL)")
                connection.execute("INSERT INTO owner VALUES (1, ?, ?, 0, 0)", (encoded, secrets.token_hex(32)))
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return store

    def signing_key(self):
        with self.connect() as connection:
            row = connection.execute("SELECT signing_key, password_hash FROM owner WHERE id = 1").fetchone()
            connection.execute("SELECT digest, expires FROM owner_sessions LIMIT 0")
        if row is None or len(row[0]) != 64 or not row[1].startswith("scrypt:"):
            raise RuntimeError("The owner store is invalid. Restore it from a complete Server Edition backup.")
        return row[0]

    def active(self, digest):
        with self.connect() as connection:
            return connection.execute(
                "SELECT 1 FROM owner_sessions CROSS JOIN owner WHERE digest = ? AND expires > ?",
                (digest, int(time.time())),
            ).fetchone() is not None

    def authenticate(self, password, *, expires=None, new_password=None, current_identity=None, verify_only=False):
        """Serialize memory-hard checks and reserve a shared failure budget across sessions."""
        if not self.password_lock.acquire(blocking=False):
            return None, 1
        try:
            with self.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                now = int(time.time())
                encoded, failures, window_start = connection.execute(
                    "SELECT password_hash, failures, window_start FROM owner WHERE id = 1"
                ).fetchone()
                remaining = LOGIN_WINDOW - (now - window_start)
                if not 0 < remaining <= LOGIN_WINDOW:
                    window_start, failures, remaining = now, 0, LOGIN_WINDOW
                if failures >= LOGIN_FAILURES:
                    return None, remaining
                if current_identity and not connection.execute(
                    "SELECT 1 FROM owner_sessions WHERE digest = ? AND expires > ?", (current_identity, now),
                ).fetchone():
                    return None, 0
                if not valid_password(password) or not check_password_hash(encoded, password):
                    connection.execute("UPDATE owner SET failures = ?, window_start = ? WHERE id = 1",
                                       (failures + 1, window_start))
                    return None, 0
                if new_password is not None:
                    self._replace_password(connection, new_password)
                connection.execute("UPDATE owner SET failures = 0, window_start = 0 WHERE id = 1")
                if verify_only:
                    return True, 0
                connection.execute("DELETE FROM owner_sessions WHERE expires <= ?", (now,))
                token = secrets.token_urlsafe(32)
                connection.execute("INSERT INTO owner_sessions VALUES (?, ?)", (token_digest(token), now + expires))
                return token, 0
        finally:
            self.password_lock.release()

    def logout(self, digest):
        with self.connect() as connection:
            connection.execute("DELETE FROM owner_sessions WHERE digest = ?", (digest,))

    def reset_password(self, password):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._replace_password(connection, password)
            connection.execute("UPDATE owner SET signing_key = ? WHERE id = 1", (secrets.token_hex(32),))

    @staticmethod
    def _replace_password(connection, password):
        if not valid_password(password):
            raise ValueError(f"Choose a password between {PASSWORD_MIN} and {PASSWORD_MAX} characters.")
        encoded = generate_password_hash(password, method="scrypt:32768:8:1")
        connection.execute("UPDATE owner SET password_hash = ?, failures = 0, window_start = 0 WHERE id = 1", (encoded,))
        connection.execute("DELETE FROM owner_sessions")


account = Blueprint("owner", __name__)


def current_identity(store):
    token = session.get(COOKIE_TOKEN)
    if isinstance(token, str) and len(token) == 43 and token.isascii():
        digest = token_digest(token)
        if store.active(digest):
            return digest
    if COOKIE_TOKEN in session:
        session.clear()
    return None


def configure_owner(app, policy, store):
    app.config.update(
        SECRET_KEY=store.signing_key(),
        SESSION_COOKIE_NAME="__Host-shelfspace" if policy.secure else "shelfspace_owner",
        SESSION_COOKIE_SECURE=policy.secure, SESSION_COOKIE_PATH="/",
        SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_DOMAIN=None, SESSION_REFRESH_EACH_REQUEST=False,
        PERMANENT_SESSION_LIFETIME=timedelta(seconds=policy.session_seconds),
    )
    app.extensions["owner_store"] = store
    app.register_blueprint(account)


def require_owner(store):
    """The owner is the sole administrator; all private routes require this principal."""
    g.owner_identity = current_identity(store)
    if g.owner_identity or request.endpoint == "owner.login":
        return None
    private_file = request.path.startswith(("/api/", "/art/", "/export/", "/settings/transfer/download/")) or (
        request.endpoint == "main.download_item"
    )
    document = (request.endpoint == "main.home" or request.headers.get("Sec-Fetch-Dest") == "document"
                or "text/html" in request.headers.get("Accept", ""))
    if request.method in {"GET", "HEAD"} and document and not private_file:
        return redirect(url_for("owner.login"), code=303)
    return "Shelfspace owner authentication required.", 401


def establish_session(token):
    # Rotate the session and its CSRF token. Never carry pre-login Transfer state forward.
    session.clear()
    session[COOKIE_TOKEN] = token
    session.permanent = True


def password_result(wait, template):
    if wait:
        return render_template(template, auth_error="Too many attempts. Try again shortly."), 429, {"Retry-After": str(wait)}
    return render_template(template, auth_error="That password could not be verified."), 401


@account.route("/auth/login", methods=["GET", "POST"])
def login():
    if g.owner_identity:
        return redirect(url_for("main.home"), code=303)
    if request.method == "GET":
        return render_template("owner_login.html")
    policy = current_app.config["SERVER_POLICY"]
    token, wait = current_app.extensions["owner_store"].authenticate(
        request.form.get("password", ""), expires=policy.session_seconds,
    )
    if not token:
        return password_result(wait, "owner_login.html")
    establish_session(token)
    return redirect(url_for("main.home"), code=303)


@account.post("/auth/logout")
def logout():
    current_app.extensions["owner_store"].logout(g.owner_identity)
    session.clear()
    return redirect(url_for("owner.login"), code=303)


@account.route("/auth/password", methods=["GET", "POST"])
def change_password():
    if request.method == "GET":
        return render_template("owner_password.html")
    password = request.form.get("new_password", "")
    if not valid_password(password) or not secrets.compare_digest(
        password.encode("utf-8"), request.form.get("confirm_password", "").encode("utf-8")
    ):
        return render_template("owner_password.html", auth_error=(
            f"Use matching passwords between {PASSWORD_MIN} and {PASSWORD_MAX} characters."
        )), 422
    token, wait = current_app.extensions["owner_store"].authenticate(
        request.form.get("current_password", ""), expires=current_app.config["SERVER_POLICY"].session_seconds,
        new_password=password, current_identity=g.owner_identity,
    )
    if not token:
        return password_result(wait, "owner_password.html")
    establish_session(token)
    flash("Password changed. Other sessions have been signed out.")
    return redirect(url_for("owner.change_password"), code=303)
