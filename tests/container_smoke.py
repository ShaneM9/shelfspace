"""Exercise production Shelfspace over HTTP with disposable Docker resources."""

import io
import json
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

import requests
from PIL import Image

from shelfspace import create_app
from shelfspace.models import Item, db

ORIGIN = "http://shelfspace.test"
PROFILE = "/var/lib/shelfspace"
TITLE = "Desktop transfer example"


def docker(*args, stdin=None, check=True):
    result = subprocess.run(["docker", *args], input=stdin, capture_output=True, timeout=120)
    if check and result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace") or result.stdout.decode(errors="replace"))
    return result


def http_session():
    browser = requests.Session()
    browser.trust_env = False
    browser.headers.update({"Host": "shelfspace.test", "Origin": ORIGIN})
    return browser


def csrf(page):
    match = re.search(rb'name="csrf(?:-token)?" (?:value|content)="([^"]+)"', page)
    assert match, "Could not read a CSRF token"
    return match[1].decode()


def desktop_fixture(root, title):
    desktop = create_app({"DATA_DIR": root, "TESTING": True})
    client = desktop.test_client()
    try:
        code = csrf(client.get("/home").data)
        for kind in ("game", "movie", "tv", "sports", "music"):
            result = client.post(f"/item/new?kind={kind}", data={
                "csrf": code, "title": f"{title} {kind}", "notes": "A portable note",
                "new_category": "Live events" if kind in ("sports", "music") else "",
            })
            assert result.status_code == 302
        result = client.post("/item/1/lists", data={"csrf": code, "new_list": "Test collection"})
        assert result.status_code == 302
        picture = io.BytesIO()
        Image.new("RGB", (48, 72), "purple").save(picture, "PNG")
        picture.seek(0)
        result = client.post("/item/2/artwork", data={"csrf": code, "image": (picture, "fixture.png")})
        assert result.status_code == 302
        assert client.post("/settings/transfer/export", data={"csrf": code}).status_code == 303
        token = desktop.extensions["transfer_export"].token
        download = client.get(f"/settings/transfer/download/{token}")
        try:
            return download.data
        finally:
            download.close()
    finally:
        with desktop.app_context():
            db.engine.dispose()


def assert_desktop_import(root, payload):
    desktop = create_app({"DATA_DIR": root, "TESTING": True})
    client = desktop.test_client()
    try:
        code = csrf(client.get("/home").data)
        assert client.post("/settings/transfer/preview", data={
            "csrf": code, "archive": (io.BytesIO(payload), "server.shelfspace"),
        }).status_code == 303
        draft = desktop.extensions["transfer_import"]
        assert client.post("/settings/transfer/activate", data={
            "csrf": code, "token": draft.token, "confirm": "replace",
        }).status_code == 303
        with desktop.app_context():
            assert db.session.get(Item, 1).title.title == f"{TITLE} game"
            assert db.session.get(Item, 2).cover is not None
            assert db.session.get(Item, 3).notes == "A portable note"
            for item_id, kind in [(4, "sports"), (5, "music")]:
                assert db.session.get(Item, item_id).categories[0].media_type == kind
    finally:
        with desktop.app_context():
            db.engine.dispose()


def main(image):
    suffix = secrets.token_hex(5)
    name = f"shelfspace-smoke-{suffix}"
    password = secrets.token_urlsafe(32)
    volume = name + "-profile"
    restored_volume = name + "-restored"
    mount = ["--mount", f"type=volume,source={volume},target={PROFILE}"]
    flags = ["--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
             "--pids-limit", "64", "--memory", "2g", "--tmpfs", "/tmp:size=16m",
             "-e", f"SHELFSPACE_PUBLIC_URL={ORIGIN}"]

    def offline(script, data=None, check=True):
        return docker("run", "--rm", "-i", *flags, "--network", "none", *mount,
                      "--entrypoint", "python", image, "-c", script, stdin=data, check=check)

    def start(selected_mount=mount):
        docker("run", "-d", "--init", "--name", name, *flags, *selected_mount, "--stop-timeout", "100",
               "-p", "127.0.0.1::8766", image)
        mapping = docker("port", name, "8766/tcp").stdout.decode().strip()
        return "http://" + mapping

    def stop():
        docker("stop", "-t", "100", name)
        assert docker("inspect", "-f", "{{.State.ExitCode}}", name).stdout.strip() == b"0"
        docker("rm", name)

    def ready(browser, url):
        for _ in range(80):
            try:
                response = browser.get(url + "/health", timeout=1)
                if response.ok and response.json() == {"status": "ok"}:
                    assert docker("exec", name, "python", "server.py", "healthcheck").returncode == 0
                    return
            except requests.RequestException:
                pass
            time.sleep(.25)
        raise RuntimeError("Container did not become ready.")

    missing = docker("run", "--rm", *flags, image, check=False)
    assert missing.returncode != 0 and b"profile directory is missing" in missing.stderr
    docker("volume", "create", "--label", "shelfspace.disposable-smoke=true", volume)
    try:
        # Initialise this test-owned volume's Linux UID/GID without granting the service extra privileges.
        wrong_owner = docker("run", "--rm", *flags, *mount, image, check=False)
        assert wrong_owner.returncode != 0 and b"permissions" in wrong_owner.stderr
        docker("run", "--rm", "--network", "none", "--user", "0:0", *mount,
               "--entrypoint", "python", image, "-c",
               f"import os; os.chown('{PROFILE}',10001,10001); os.chmod('{PROFILE}',0o700)")
        blank = docker("run", "--rm", *flags, *mount, image, check=False)
        assert blank.returncode != 0 and b"initialise" in blank.stderr
        init = """
import os, sys
from pathlib import Path
from shelfspace.production import main
path = Path('/tmp/shelfspace-smoke-password')
os.umask(0o077)
path.write_bytes(sys.stdin.buffer.read())
try:
    raise SystemExit(main(['init', '--password-file', str(path)]))
finally:
    path.unlink()
"""
        offline(init, password.encode())
        twice = offline(init, password.encode(), check=False)
        assert twice.returncode != 0 and b"already has an owner store" in twice.stderr

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            from_desktop = desktop_fixture(root / "desktop", TITLE)
            interruption = desktop_fixture(root / "interruption", "Uncommitted replacement")

            with http_session() as browser:
                url = start()
                ready(browser, url)
                uid = docker("exec", name, "id", "-u").stdout.strip()
                assert uid == b"10001"
                assert b"linux" in docker("exec", name, "uname", "-s").stdout.lower()
                assert docker("exec", name, "python", "-c", """
from pathlib import Path
import importlib.util
assert all(not path.stat().st_mode & 0o6000
           for folder in ('/usr/bin', '/usr/sbin') for path in Path(folder).iterdir()
           if path.is_file() and not path.is_symlink())
assert importlib.util.find_spec('keyring') is None
assert not Path('/app/shelfspace/desktop_credentials.py').exists()
assert not Path('/app/.env').exists()
""").returncode == 0
                locked = docker("run", "--rm", *flags, *mount, image, check=False)
                assert locked.returncode != 0 and b"owns this profile" in locked.stderr
                assert browser.get(url + "/art/1", timeout=10).status_code == 401
                assert browser.get(url + "/health", headers={"Host": "wrong.test"}, timeout=10).status_code == 400
                code = csrf(browser.get(url + "/auth/login", timeout=10).content)
                signed = browser.post(url + "/auth/login", data={"csrf": code, "password": password},
                                      allow_redirects=False, timeout=10)
                assert signed.status_code == 303
                code = csrf(browser.get(url + "/home", timeout=10).content)
                response = browser.post(url + "/settings/transfer/preview", data={"csrf": code},
                                        files={"archive": ("desktop.shelfspace", from_desktop)}, timeout=30)
                assert b"Archive validated" in response.content
                draft = re.search(rb'name="token" value="([^"]+)"', response.content)[1].decode()
                response = browser.post(url + "/settings/transfer/activate",
                                        data={"csrf": code, "token": draft, "confirm": "replace"}, timeout=30)
                assert b"Collection imported" in response.content
                assert f"{TITLE} movie".encode() in browser.get(url + "/collection/owned/movie", timeout=10).content
                art = browser.get(url + "/art/1", timeout=10)
                assert art.ok and art.headers["Content-Type"] == "image/webp"
                assert browser.get(url + "/analytics/stats", timeout=10).ok
                for kind in ("sports", "music"):
                    assert b"Live events" in browser.get(url + "/browse/" + kind, timeout=10).content

                # Wait for the configured Docker-native probe as well as checking the HTTP endpoint.
                for _ in range(30):
                    if docker("inspect", "-f", "{{.State.Health.Status}}", name).stdout.strip() == b"healthy":
                        break
                    time.sleep(.5)
                else:
                    raise AssertionError("Docker health status never became healthy.")
                stop()
                url = start()
                ready(browser, url)
                assert f"{TITLE} movie".encode() in browser.get(url + "/home", timeout=10).content
                response = browser.post(url + "/settings/transfer/export", data={"csrf": code}, timeout=30)
                path = re.search(rb'href="(/settings/transfer/download/[^"]+)"', response.content)[1].decode()
                with http_session() as stranger:
                    assert stranger.get(url + path, timeout=10).status_code == 401
                from_server = browser.get(url + path, timeout=10).content
                with ZipFile(io.BytesIO(from_server)) as package:
                    assert json.loads(package.read("manifest.json"))["source_edition"] == "server"
                    assert "security.sqlite3" not in package.namelist()
                assert_desktop_import(root / "destination", from_server)

                stop()
                interrupted = offline("""
import io, os, sys
from pathlib import Path
from shelfspace import create_app, transfer_activation
from shelfspace.editions import Edition
from shelfspace.server_policy import ServerPolicy
from shelfspace.transfer_archive import stage_import
root = Path('/var/lib/shelfspace')
app = create_app({'DATA_DIR': root, 'SERVER_POLICY': ServerPolicy.from_env()}, edition=Edition.SERVER)
stage = root / 'temporary' / 'transfer-import-smoke'
stage.mkdir()
with app.app_context():
    prepared = stage_import(io.BytesIO(sys.stdin.buffer.read()), stage)
    transfer_activation.clear_marker = lambda root: os._exit(77)
    transfer_activation.activate(root, stage, prepared)
""", interruption, check=False)
                assert interrupted.returncode == 77, interrupted.stderr.decode()
                url = start()
                ready(browser, url)
                assert f"{TITLE} movie".encode() in browser.get(url + "/home", timeout=10).content
                result = browser.get(url + "/settings/transfer", timeout=10)
                assert b"recovered your previous collection" in result.content
                assert b"Uncommitted replacement" not in browser.get(url + "/home", timeout=10).content
                stop()

                full_backup = docker("run", "--rm", "--network", "none", *mount, "--entrypoint", "tar", image,
                                     "--numeric-owner", "-C", PROFILE, "-cpf", "-", ".").stdout
                docker("volume", "create", "--label", "shelfspace.disposable-smoke=true", restored_volume)
                restored_mount = ["--mount", f"type=volume,source={restored_volume},target={PROFILE}"]
                docker("run", "--rm", "-i", "--network", "none", "--user", "0:0", *restored_mount,
                       "--entrypoint", "tar", image, "--numeric-owner", "--same-owner", "-C", PROFILE, "-xpf", "-",
                       stdin=full_backup)
                url = start(restored_mount)
                ready(browser, url)
                assert f"{TITLE} movie".encode() in browser.get(url + "/home", timeout=10).content
                assert browser.get(url + "/art/1", timeout=10).ok
                stop()

                prepare_old = """
import os, sqlite3
from pathlib import Path
from shelfspace import create_app
from shelfspace.backups import migrate_file
from shelfspace.editions import Edition
from shelfspace.models import db
from shelfspace.server_policy import ServerPolicy
root = Path('/var/lib/shelfspace')
app = create_app({'DATA_DIR': root, 'SERVER_POLICY': ServerPolicy.from_env(),
                  'AUTO_MIGRATE': False}, edition=Edition.SERVER)
old = root / 'smoke-old.sqlite3'
with app.app_context():
    migrate_file(old, '0005')
    db.engine.dispose()
with sqlite3.connect(old) as connection:
    connection.execute("INSERT INTO media_titles(id, media_type, title) VALUES (50,'game','Migrated container title')")
    connection.execute("INSERT INTO collection_items(id,title_id,ownership_status,progress) VALUES (60,50,'owned','In progress')")
    if conflict:
        connection.execute("CREATE INDEX ix_collection_items_progress_updated_at ON collection_items (id)")
os.replace(old, root / 'shelfspace.sqlite3')
"""
                offline("conflict = True\n" + prepare_old)
                rejected = docker("run", "--rm", *flags, *mount, image, check=False)
                assert rejected.returncode != 0, rejected.stdout.decode()
                offline("""
import sqlite3
from pathlib import Path
root = Path('/var/lib/shelfspace')
with sqlite3.connect(root / 'shelfspace.sqlite3') as connection:
    assert connection.execute('SELECT version_num FROM alembic_version').fetchone() == ('0005',)
    assert connection.execute('PRAGMA integrity_check').fetchone() == ('ok',)
assert list((root / 'backups').glob('pre-migration-*.sqlite3'))
""")
                offline("conflict = False\n" + prepare_old)
                url = start()
                ready(browser, url)
                assert b"Migrated container title" in browser.get(url + "/home", timeout=10).content
                stop()

            # The network test reaches Waitress from distinct TCP peers. Only the nominated proxy may set HTTPS.
            docker("run", "-d", "--init", "--name", name, *flags, *mount,
                   "-e", "SHELFSPACE_PUBLIC_URL=https://shelfspace.test",
                   "-e", "SHELFSPACE_TRUSTED_PROXY=127.0.0.1", image)
            verified = docker("exec", name, "python", "-c", """
import http.client, time
for _ in range(40):
    try:
        connection = http.client.HTTPConnection('127.0.0.1', 8766, timeout=.5)
        connection.request('GET', '/health', headers={'Host': 'shelfspace.test'})
        if connection.getresponse().status == 200:
            break
    except OSError:
        pass
    finally:
        connection.close()
    time.sleep(.25)
else:
    raise RuntimeError('HTTPS backend did not come up')
headers = {'Host': 'shelfspace.test', 'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': 'invalid.test'}
for ip, expected in [('127.0.0.1', 200), ('127.0.0.2', 400)]:
    connection = http.client.HTTPConnection('127.0.0.1', 8766, source_address=(ip, 0), timeout=5)
    connection.request('GET', '/auth/login', headers=headers)
    response = connection.getresponse()
    assert response.status == expected, (ip, response.status)
    if expected == 200:
        cookie = response.getheader('Set-Cookie')
        assert cookie.startswith('__Host-shelfspace=') and 'Secure' in cookie
        assert response.getheader('Strict-Transport-Security')
    connection.close()
""")
            assert verified.returncode == 0
            stop()
        print("Production Linux container smoke passed, including cross-edition Transfer, interrupted recovery and complete-profile restore.")
    except Exception:
        logs = docker("logs", name, check=False)
        print(logs.stdout.decode(errors="replace"), logs.stderr.decode(errors="replace"), file=sys.stderr)
        raise
    finally:
        docker("rm", "-f", name, check=False)
        docker("volume", "rm", volume, restored_volume, check=False)


if __name__ == "__main__":
    main(sys.argv[1])
