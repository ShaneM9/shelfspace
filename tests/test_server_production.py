import io
import re
import sqlite3
from contextlib import closing

import pytest
from PIL import Image

from shelfspace import create_app
from shelfspace.editions import Edition
from shelfspace.models import db
from shelfspace.server_policy import ServerPolicy
from shelfspace.server_security import LOGIN_FAILURES, OwnerStore

PASSWORD = "first owner passphrase for tests"
NEW_PASSWORD = "second owner passphrase for tests"
ORIGIN = "http://shelfspace.test:8766"


@pytest.fixture
def profile(tmp_path):
    applications = []
    policy = ServerPolicy.from_env({"SHELFSPACE_PUBLIC_URL": ORIGIN})
    root = tmp_path / "profile"
    bootstrap = create_app({"DATA_DIR": root}, edition=Edition.SERVER)
    applications.append(bootstrap)
    with bootstrap.app_context():
        db.engine.dispose()
    OwnerStore.initialise(root / "security.sqlite3", PASSWORD)

    def launch(runtime=policy):
        app = create_app({"DATA_DIR": root, "SERVER_POLICY": runtime, "TESTING": True}, edition=Edition.SERVER)
        applications.append(app)
        return app

    yield root, launch
    for app in applications:
        with app.app_context():
            db.engine.dispose()
        for handler in app.logger.handlers[:]:
            if str(getattr(handler, "baseFilename", "")).startswith(str(tmp_path)):
                handler.close()
                app.logger.removeHandler(handler)


def csrf(client, origin=ORIGIN, path="/auth/login"):
    response = client.get(path, base_url=origin)
    match = re.search(rb'name="csrf(?:-token)?" (?:value|content)="([^"]+)"', response.data)
    assert match, response.status_code
    return match[1].decode()


def login(client, password=PASSWORD, origin=ORIGIN):
    return client.post("/auth/login", base_url=origin, headers={"Origin": origin},
                       data={"csrf": csrf(client, origin), "password": password})


def write(client, path, **data):
    return client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN},
                       data={"csrf": csrf(client, path="/home"), **data})


def test_private_routes_require_owner(profile):
    _, launch = profile
    app = launch()
    client = app.test_client()
    assert client.get("/", base_url=ORIGIN).location == "/auth/login"
    for path in ("/home", "/item/1", "/art/1", "/settings", "/analytics/stats", "/analytics/fun",
                 "/item/1/digital", "/api/metadata/search", "/settings/transfer/download/secret", "/item/1/download", "/export/json"):
        assert client.get(path, base_url=ORIGIN).status_code in {401, 303}, path
    for path in ("/item/new", "/item/1/digital", "/settings/jellyfin", "/settings/provider/tmdb", "/settings/maintain", "/settings/restore",
                 "/settings/backup", "/settings/transfer/export", "/settings/transfer/preview",
                 "/settings/transfer/activate", "/auth/password", "/auth/logout"):
        assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}).status_code == 401, path
    assert client.get("/static/app.css", base_url=ORIGIN).status_code == 200
    assert client.get("/static/library.css", base_url=ORIGIN).status_code == 200
    assert client.get("/health", base_url=ORIGIN).json == {"status": "ok"}
    assert login(client).status_code == 303
    assert write(client, "/item/new", title="Owner's example", kind="movie").status_code == 302
    page = client.get("/home", base_url=ORIGIN)
    assert b"Owner&#39;s example" in page.data
    assert page.headers["Cache-Control"] == "private, no-store"
    assert b"Sign out" in page.data
    assert b"Exit Shelfspace" not in page.data
    assert app.config["EDITION_PROFILE"].capabilities.user_authentication == "available"
    app.extensions["profile_access"].recovery_needed = True
    assert client.get("/health", base_url=ORIGIN).status_code == 503


def test_host_origin_proxy_and_secure_cookie(profile):
    _, launch = profile
    plain = launch().test_client()
    assert plain.get("/auth/login", base_url="http://untrusted.test").status_code == 400
    assert plain.get("/auth/login", base_url="http://shelfspace.test:9000").status_code == 400
    assert plain.get("/auth/login", base_url=ORIGIN, headers={
        "X-Forwarded-Host": "host.invalid", "X-Forwarded-Proto": "https",
    }).status_code == 200
    token = csrf(plain)
    data = {"csrf": token, "password": PASSWORD}
    for headers in ({}, {"Origin": "null"}, {"Origin": "http://other.test"},
                    {"Referer": ORIGIN + ".other.test/"}):
        assert plain.post("/auth/login", base_url=ORIGIN, headers=headers, data=data).status_code == 403
    assert plain.post("/auth/login", base_url=ORIGIN, headers={"Origin": ORIGIN},
                      data=dict(data, csrf="wrong")).status_code == 403
    signed = plain.post("/auth/login", base_url=ORIGIN, headers={"Referer": ORIGIN + "/auth/login"}, data=data)
    assert signed.status_code == 303
    assert "HttpOnly" in signed.headers["Set-Cookie"]
    assert "SameSite=Strict" in signed.headers["Set-Cookie"]
    assert "Secure" not in signed.headers["Set-Cookie"]

    origin = "https://shelfspace.test"
    secure = launch(ServerPolicy.from_env({"SHELFSPACE_PUBLIC_URL": origin,
                                          "SHELFSPACE_TRUSTED_PROXY": "172.22.0.1"})).test_client()
    assert secure.get("/auth/login", base_url="http://shelfspace.test", headers={
        "X-Forwarded-Proto": "https", "Forwarded": "proto=https",
    }).status_code == 400
    signed = login(secure, origin=origin)
    assert signed.status_code == 303
    cookie = signed.headers["Set-Cookie"]
    assert cookie.startswith("__Host-shelfspace=")
    assert "Secure" in cookie and "HttpOnly" in cookie and "Domain=" not in cookie
    assert "max-age=" in signed.headers["Strict-Transport-Security"]


def test_revocation_expiry_and_restart(profile):
    root, launch = profile
    app = launch()
    first = app.test_client()
    second = app.test_client()
    before_login = csrf(first)
    assert login(first).status_code == login(second).status_code == 303
    assert csrf(first, path="/home") != before_login
    name = app.config["SESSION_COOKIE_NAME"]
    original_cookie = first.get_cookie(name, domain="shelfspace.test").value
    restarted = launch()
    assert app.config["SECRET_KEY"] == restarted.config["SECRET_KEY"]
    browser = restarted.test_client()
    browser.set_cookie(name, original_cookie, domain="shelfspace.test")
    assert browser.get("/home", base_url=ORIGIN).status_code == 200
    with closing(sqlite3.connect(root / "security.sqlite3")) as connection:
        hashed = connection.execute("SELECT password_hash FROM owner").fetchone()[0]
        assert hashed.startswith("scrypt:32768:8:1$")
        assert PASSWORD.encode() not in (root / "security.sqlite3").read_bytes()

    assert write(first, "/auth/password", current_password=PASSWORD, new_password=NEW_PASSWORD,
                 confirm_password=NEW_PASSWORD).status_code == 303
    assert first.get("/home", base_url=ORIGIN).status_code == 200
    assert second.get("/home", base_url=ORIGIN).status_code == 303
    assert browser.get("/home", base_url=ORIGIN).status_code == 303
    assert login(browser, password=PASSWORD).status_code == 401
    assert login(browser, password=NEW_PASSWORD).status_code == 303
    replay = browser.get_cookie(name, domain="shelfspace.test").value
    assert write(browser, "/auth/logout").status_code == 303
    browser.set_cookie(name, replay, domain="shelfspace.test")
    assert browser.get("/home", base_url=ORIGIN).status_code == 303
    with closing(sqlite3.connect(root / "security.sqlite3")) as connection:
        connection.execute("UPDATE owner_sessions SET expires=0")
        connection.commit()
    assert first.get("/home", base_url=ORIGIN).status_code == 303
    OwnerStore(root / "security.sqlite3").reset_password(PASSWORD)
    reset = launch()
    assert reset.config["SECRET_KEY"] != app.config["SECRET_KEY"]
    assert login(reset.test_client()).status_code == 303


def test_persistent_login_attempt_budget(profile):
    _, launch = profile
    app = launch()
    client = app.test_client()
    for _ in range(LOGIN_FAILURES):
        assert login(client, "deliberately wrong password").status_code == 401
    other = launch().test_client()
    response = login(other)
    assert response.status_code == 429
    assert 1 <= int(response.headers["Retry-After"]) <= 300


def test_authenticated_transfers_and_legacy_restore_keep_owner(profile):
    root, launch = profile
    app = launch()
    client = app.test_client()
    visitor = app.test_client()
    assert login(client).status_code == login(visitor).status_code == 303
    assert write(client, "/item/new", title="Transfer sample", kind="movie").status_code == 302
    image = io.BytesIO()
    Image.new("RGB", (64, 80), "purple").save(image, "PNG")
    image.seek(0)
    assert write(client, "/item/1/artwork", image=(image, "sample.png")).status_code == 302
    assert write(client, "/settings/transfer/export").status_code == 303
    ready = app.extensions["transfer_export"]
    download = f"/settings/transfer/download/{ready.token}"
    assert visitor.get(download, base_url=ORIGIN).status_code == 404
    archive = client.get(download, base_url=ORIGIN).data
    legacy = write(client, "/settings/backup").data
    assert b"security.sqlite3" not in archive and b"security.sqlite3" not in legacy
    assert write(client, "/settings/transfer/preview", archive=(io.BytesIO(archive), "sample.shelfspace")).status_code == 303
    draft = app.extensions["transfer_import"]
    assert b"Archive validated" not in visitor.get("/settings/transfer", base_url=ORIGIN).data
    assert write(visitor, "/settings/transfer/activate", token=draft.token, confirm="replace").status_code == 303
    assert app.extensions["transfer_import"] is draft
    with closing(sqlite3.connect(root / "security.sqlite3")) as connection:
        owner_before = connection.execute("SELECT * FROM owner").fetchone()
    assert write(client, "/settings/transfer/activate", token=draft.token, confirm="replace").status_code == 303
    assert b"Collection imported" in client.get("/settings/transfer", base_url=ORIGIN).data
    assert write(client, "/settings/restore", backup=(io.BytesIO(legacy), "legacy.zip"), confirm="yes").status_code == 302
    assert b"Backup restored" in client.get("/settings", base_url=ORIGIN).data
    assert client.get("/art/1", base_url=ORIGIN).status_code == 200
    assert app.test_client().get("/art/1", base_url=ORIGIN).status_code == 401
    with closing(sqlite3.connect(root / "security.sqlite3")) as connection:
        assert connection.execute("SELECT * FROM owner").fetchone() == owner_before


@pytest.mark.parametrize("env", [
    {}, {"SHELFSPACE_PUBLIC_URL": "http://name.test/path"}, {"SHELFSPACE_PUBLIC_URL": "http://owner:p@name.test"},
    {"SHELFSPACE_PUBLIC_URL": "https://name.test"}, {"SHELFSPACE_PUBLIC_URL": "https://name.test", "SHELFSPACE_TRUSTED_PROXY": "*"},
    {"SHELFSPACE_PUBLIC_URL": "https://name.test", "SHELFSPACE_TRUSTED_PROXY": "0.0.0.0"},
    {"SHELFSPACE_PUBLIC_URL": "http://name.test", "SHELFSPACE_TRUSTED_PROXY": "172.18.0.3"},
    {"SHELFSPACE_PUBLIC_URL": "http://name.test", "SHELFSPACE_UPLOAD_MIB": "769"},
    {"SHELFSPACE_PUBLIC_URL": "http://name.test", "SHELFSPACE_SESSION_HOURS": "0"},
])
def test_reject_invalid_configuration(env):
    with pytest.raises(ValueError):
        ServerPolicy.from_env(env)


def test_profile_cannot_bypass_owner_or_be_recreated(profile):
    root, launch = profile
    with pytest.raises(RuntimeError, match="authenticated Server Edition profile"):
        create_app({"DATA_DIR": root}, edition=Edition.SERVER)
    (root / "shelfspace.sqlite3").unlink()
    with pytest.raises(ValueError, match="missing shelfspace.sqlite3"):
        launch()
    assert not (root / "shelfspace.sqlite3").exists()


def test_software_update_owner_confirmation_and_maintenance(profile, monkeypatch):
    from shelfspace import update_routes
    from shelfspace.update_catalog import Release
    from shelfspace.update_ipc import MAINTENANCE

    root, launch = profile
    socket_dir = root.parent / "updater"
    socket_dir.mkdir()
    monkeypatch.setenv("SHELFSPACE_UPDATER_DIR", str(socket_dir))
    app = launch()
    app.extensions["updates"].release = Release("9.0.0", "stable", "sha256:" + "a" * 64,
                                                 "b" * 40, "0004", "0006", "2026-12-15", "<script>")
    calls = []

    def host_call(directory, operation, **fields):
        assert directory == socket_dir
        if operation == "status":
            return {"phase": "installing" if calls else "idle", "busy": bool(calls)}
        calls.append((operation, fields))
        (directory / MAINTENANCE).touch()
        return {"accepted": True}

    monkeypatch.setattr(update_routes, "call", host_call)
    client = app.test_client()
    path = "/settings/updates/install"
    assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}).status_code == 401
    assert login(client).status_code == 303
    page = client.get("/settings/updates", base_url=ORIGIN)
    assert b"ShaneM9/shelfspace" in page.data
    assert b"&lt;script&gt;" in page.data
    assert client.get("/api/updates/status", base_url=ORIGIN).json["version"] == "9.0.0"
    token = csrf(client, path="/settings/updates")
    data = dict(csrf=token, password=PASSWORD, version="9.0.0", confirm="install")
    assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}, data=dict(data, csrf="bad")).status_code == 403
    for invalid in (dict(data, confirm=""), dict(data, password="wrong"), dict(data, version="8.0.0")):
        assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}, data=invalid).status_code == 303
    assert calls == []
    access = app.extensions["profile_access"]
    assert access.acquire(True)
    try:
        assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}, data=data).status_code == 503
    finally:
        access.release(True)
    assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}, data=data).status_code == 303
    assert calls == [("install", {"version": "9.0.0", "channel": "stable"})]
    assert client.post("/settings/transfer/activate", base_url=ORIGIN, headers={"Origin": ORIGIN}, data=data).status_code == 503
    assert client.post(path, base_url=ORIGIN, headers={"Origin": ORIGIN}, data=data).status_code == 503
    assert client.get("/api/updates/status", base_url=ORIGIN).json["updater"]["busy"]
