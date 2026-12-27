"""All API and credential responses here are synthetic. No external service required."""
import io
import json
import socket
import ssl
from itertools import product
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from shelfspace import jellyfin as jf, jellyfin_api as api
from shelfspace.editions import Edition
from shelfspace.jellyfin_match import Index, coverage
from shelfspace.models import DigitalMatch, DigitalMedia, External, Item, TVDetails, Title, db
from tests.test_transfer import profiles, submit, entry, export, preview, TRANSFER

URL = "https://fixture.invalid/media"
TOKEN = "only-a-fake-jellyfin-session"
LOGIN = dict(action="connect", username="reader", password="synthetic-fixture-password", url=URL)
SETTINGS = "/settings/jellyfin"


def sample():
    return [
        dict(Id="movie", Name="After Hours", Type="Movie", ProductionYear=2025, MediaSourceCount=2,
             ProviderIds={"Tmdb": "123"}, Path="/private/ignored.mkv"),
        dict(Id="show", Name="Northline", Type="Series", ProductionYear=2024),
        dict(Id="season1", Name="Season 1", Type="Season", SeriesId="show", IndexNumber=1),
        dict(Id="pilot", Name="Pilot", Type="Episode", SeriesId="show", ParentIndexNumber=1,
             IndexNumber=1, IndexNumberEnd=2),
        dict(Id="ova", Name="Alternate pilot", Type="Episode", SeriesId="show", ParentIndexNumber=0, IndexNumber=1),
        dict(Id="twin1", Name="High Tide", Type="Movie", ProductionYear=2025, RunTimeTicks=48000000000),
        dict(Id="twin2", Name="High Tide", Type="Movie", ProductionYear=2025, RunTimeTicks=60000000000),
        dict(Id="concert", Name="Bright Lights", Type="MusicVideo", ProductionYear=2025),
        dict(Id="race", Name="Apex", Type="Video", ProductionYear=2025),
        dict(Id="empty", Type="Movie"), dict(Id="virtual", Type="Episode", LocationType="Virtual")
    ]


class Fake:
    def __init__(self):
        self.rows = sample()
        self.calls = []
        self.server = "fixture"
        self.failure = None
        self.views = [dict(Id="film", Name="Cinema"), dict(Id="other", Name="Concerts")]

    def request(self, client, path, query=None, body=None):
        self.calls.append(path)
        if self.failure:
            raise self.failure
        if path == "/System/Info/Public":
            return dict(ServerName="Screen room", Id=self.server, Version="10.11.10")
        if path == "/Users/AuthenticateByName":
            assert body == {"Username": "reader", "Pw": LOGIN["password"]}
            return dict(User=dict(Id="owner"), AccessToken=TOKEN)
        assert client.token == TOKEN
        if path == "/Users/Me":
            return dict(Name="reader", Id="owner")
        if path == "/UserViews":
            return dict(Items=self.views)
        if path == "/Sessions/Logout":
            return {}
        assert path == "/Items" and query["userId"] == "owner" and query["limit"] <= 200
        rows = self.rows if query["parentId"] == "film" else []
        start = query["startIndex"]
        return dict(Items=rows[start:start+3], TotalRecordCount=len(rows))


@pytest.fixture
def fake(monkeypatch):
    stub = Fake()
    monkeypatch.setattr(api.Client, "request", lambda self, *a, **kw: stub.request(self, *a, **kw))
    return stub


def post(client, path=SETTINGS, **fields):
    with client.session_transaction() as session:
        session["csrf"] = "synthetic"
    return client.post(path, data=dict(csrf="synthetic", **fields))


def refresh(app, browser, libraries="film"):
    assert post(browser, action="refresh", library=libraries).status_code == 303
    thread = app.extensions["jellyfin"].thread
    thread.join(10)
    assert not thread.is_alive()
    with app.app_context():
        return jf.config()


@pytest.mark.parametrize("bad", ["ftp://host", "http://me:p@host", "https://host?url=x", "file:///x",
                                 "http://host/../", "http://host/%2e", "https://host:0", "https://host#fragment",
                                 "http://host\\bad", "http://169.254.169.254", "http://[::ffff:169.254.169.254]",
                                 "http://0.0.0.0", "http://metadata.google.internal"])
def test_destination(bad):
    with pytest.raises(api.Problem):
        api.address(api.endpoint(bad))


def test_transport(monkeypatch):
    assert api.endpoint(URL).path == "/media"
    assert api.address(api.endpoint("http://192.168.1.10:8096/base")) == ("192.168.1.10", 8096)
    calls = []
    class Response(io.BytesIO):
        status = 200

    class Transport:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, method, target, body, headers):
            calls.append((method, target, headers))

        def getresponse(self):
            return Response(self.raw)

        def close(self):
            pass

    monkeypatch.setattr(api.http.client, "HTTPConnection", Transport)
    monkeypatch.setattr(api, "address", lambda url: ("127.0.0.1", 443))
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: SimpleNamespace(settimeout=lambda t: None))
    def wrap(ctx, sock, server_hostname):
        assert ctx.check_hostname and ctx.verify_mode == ssl.CERT_REQUIRED and server_hostname == "fixture.invalid"
        return sock
    monkeypatch.setattr(ssl.SSLContext, "wrap_socket", wrap)
    client = api.Client(URL, "test", TOKEN)
    Transport.raw = b'{"Id":"fixture","Version":"12.4.0"}'
    assert client.public()["server"] == "fixture"
    method, path, headers = calls.pop()
    assert method == "GET" and path == "/media/System/Info/Public" and TOKEN in headers["Authorization"]
    Transport.raw = b"not-json"
    for status, expected in [(200, api.BAD_DATA), (302, api.INVALID), (401, api.AUTH), (403, api.AUTH), (503, api.OFFLINE)]:
        Response.status = status
        with pytest.raises(api.Problem) as exc:
            client.public()
        assert exc.value.status == expected and TOKEN not in str(exc.value)
    assert len(calls) == 5
    for error, status in [(socket.timeout(), api.OFFLINE), (ssl.SSLError(), api.INVALID)]:
        def fail(*args, **kwargs):
            raise error
        monkeypatch.setattr(socket, "create_connection", fail)
        with pytest.raises(api.Problem) as exc:
            client.public()
        assert exc.value.status == status


def test_discovery_and_corrections(profiles, fake):
    app, b = profiles("api", Edition.SERVER)
    film = entry(b, "Different name")
    show = entry(b, "Northline", "tv", release_year=2024)
    twin = entry(b, "High Tide", release_year=2025)
    concert = entry(b, "Bright Lights", "music", release_year=2025)
    race = entry(b, "Apex", "sports", release_year=2025)
    game = entry(b, "Apex", "game", release_year=2025)
    with app.app_context():
        title = db.session.get(Item, film).title
        title.external.append(External(provider="tmdb", provider_id="123", media_type="movie"))
        db.session.get(Item, show).title.tv = TVDetails(seasons=1, season_info=[dict(season_number=1,episode_count=3)])
        db.session.commit()
    assert b"Digital Library" not in b.get(f"/item/{film}").data
    assert post(b, **LOGIN).status_code == 303
    data = refresh(app, b)
    assert data["status"] == "Connected" and data["count"] == 10
    assert fake.calls.count("/Items") == 4
    with app.app_context():
        for key, state in [(film,"available"), (show,"partial"), (twin,"review"), (concert,"available"), (race,"available")]:
            assert db.session.get(DigitalMatch,key).state == state
        assert db.session.get(DigitalMatch,game) is None
        assert "/private" not in json.dumps(db.session.get(DigitalMedia,"movie").info)
    calls = len(fake.calls)
    shelf = b.get("/collection/owned/all?digital=partial").text
    assert "Northline" in shelf and "Different name" not in shelf
    assert "Digital Library" not in b.get(f"/item/{game}").text
    assert "2 versions" in b.get(f"/item/{film}").text
    modal = b.get(f"/item/{show}",headers={"X-Shelfspace-Dialog":"1"}).text
    assert "2/3" in modal and "Specials" in modal and "data-play" not in modal
    assert "Alternate pilot" in b.get(f"/item/{show}/digital?series=show").text
    assert len(fake.calls) == calls
    path = f"/item/{twin}/digital"
    assert "Review matches" in b.get(path).text
    assert "Bright Lights" in b.get(path+"?q=Bright").text
    def decide(action, key):
        assert post(b, path, action=action, media=key, snapshot=data["snapshot"]).status_code == 303
    decide("link","twin1")
    decide("link","twin2")
    decide("replace","movie")
    data = refresh(app,b)
    with app.app_context():
        assert db.session.get(DigitalMatch,twin).details["links"] == {"movie":"Manual"}
    decide("remove","movie")
    data = refresh(app,b)
    assert "No association" in b.get(f"/item/{twin}").text
    decide("reconsider","twin1")
    assert "Digitally available" in b.get(f"/item/{twin}").text
    decide("reject","twin1")
    assert "Excluded matches" in b.get(path).text
    fake.failure = api.Problem("Synthetic failure",api.OFFLINE)
    assert refresh(app,b)["success"] == data["success"]
    assert "Cached" in b.get(f"/item/{film}").text
    fake.failure = None
    fake.server = "changed"
    assert refresh(app,b)["status"] == api.IDENTITY
    fake.server = "fixture"
    fake.rows = []
    assert refresh(app,b)["count"] == 0
    assert "No longer accessible" in b.get(f"/item/{film}").text
    post(b, action="disable")
    assert "Digital Library" not in b.get(f"/item/{film}").text
    post(b, action="enable")
    post(b, action="disconnect")
    with app.app_context():
        assert not jf.config() and not db.session.query(DigitalMatch).count()
        assert not list(app.config["DATA_DIR"].glob("*.token"))


@pytest.mark.parametrize("origin,destination", list(product(Edition, repeat=2)))
def test_private_transfer(profiles, fake, monkeypatch, origin, destination):
    vault = {}
    def credentials(slot, value=None):
        if value is not None:
            vault[slot] = value
        return vault.get(slot)
    monkeypatch.setattr(jf, "credential", credentials)
    app,b = profiles("from",origin)
    entry(b,"Apex","sports",release_year=2025)
    post(b,**LOGIN)
    data = refresh(app,b,["film","other"])
    assert data["success"]
    payload = export(app,b)
    for text in (b.get("/settings").text, b.get("/home").text, (app.config["DATA_DIR"]/"shelfspace.log").read_text()):
        assert TOKEN not in text and LOGIN["password"] not in text
    with ZipFile(io.BytesIO(payload)) as z:
        raw = b"".join(z.read(name) for name in z.namelist())
        for secret in (TOKEN, URL, LOGIN["password"], "Screen room", "Alternate pilot", data["device"]):
            assert secret.encode() not in raw
    target,receiver = profiles("target",destination)
    post(receiver,**LOGIN)
    draft = preview(target,receiver,payload)
    submit(receiver,TRANSFER+"/activate",token=draft.token,confirm="replace")
    with target.app_context():
        assert not jf.config() and not db.session.query(DigitalMedia).count()
        assert db.session.query(Item).one().title.media_type == "sports"


def test_matching_constraints():
    def media(**args):
        return DigitalMedia(**api.media(dict(dict(Id="a", Name="Copper Road", Type="Movie", ProductionYear=2026,
                                           ProviderIds={"Tmdb":"12","Imdb":"tt13"}), **args),"f","server"))
    def suggest(title="Copper Road", year=2026, kind="movie", namespace="movie", provider=None,
                ids=None, original=None, rows=None):
        record = Title(title=title, original_title=original, release_year=year, media_type=kind)
        if provider:
            record.external.append(External(provider="tmdb",provider_id=provider,media_type=namespace,identifiers=ids))
        return Index(rows or [media()]).suggest(record, [])
    assert suggest(provider="12",title="Other")[0] == {"a":"Provider ID"}
    assert suggest(title="Other",original="Copper-Road")[0] == {"a":"Title and year"}
    assert suggest(year=None) == ({},["a"])
    assert suggest(year=2025) == ({},["a"])
    assert suggest(provider="12",ids={"IMDb":"tt14"}) == ({},["a"])
    assert suggest(provider="99") == ({},["a"])
    assert suggest(provider="12",namespace="music:tv",kind="music") == ({},["a"])
    assert suggest(provider="12",namespace="tv",kind="tv") == ({},[])
    assert suggest(provider="12",namespace="sports:movie",kind="sports")[0] == {"a":"Provider ID"}
    assert suggest(title="Copper Roads") == ({},["a"])
    assert suggest(rows=[media(),media(Id="b")]) == ({},["a","b"])


def test_numbering():
    def dto(**args):
        return DigitalMedia(**api.media(args,"film","server"))
    series = dto(Id="a", Type="Series")
    item = Item(title=Title(media_type="tv", tv=TVDetails(seasons=1)))
    pilot = dto(Id="b", Type="Episode", ParentIndexNumber=1, IndexNumber=1, IndexNumberEnd=2)
    alternate = dto(Id="c", Type="Episode", ParentIndexNumber=1, IndexNumber=1)
    special = dto(Id="d", Type="Episode", ParentIndexNumber=0, IndexNumber=1)
    assert coverage(item,series,[pilot])[0] == "unknown"
    item.title.tv.season_info = [{"season_number":1,"episode_count":2}]
    assert coverage(item,series,[])[0] == "unknown"
    assert coverage(item,series,[special])[0] == "unknown"
    assert coverage(item,series,[alternate,special])[0] == "partial"
    assert coverage(item,series,[pilot,special,alternate]) == ("available",["S1 · 2/2","Specials · 1"])
    odd = dto(Id="e", Type="Episode", IndexNumber=423)
    assert coverage(item,series,[pilot,odd])[0] == "unknown"
    series.info["order"] = "dvd"
    assert coverage(item,series,[pilot])[0] == "unknown"


def test_restart_overlap_and_rollback(profiles, fake, monkeypatch):
    from threading import Event
    app, b = profiles("restart",Edition.SERVER)
    film = entry(b,"After Hours",release_year=2025)
    post(b,**LOGIN)
    first = refresh(app,b)
    entered, resume = Event(), Event()
    def blocked(*args):
        entered.set()
        assert resume.wait(5)
        raise api.Problem("Stopped",api.OFFLINE)
    with monkeypatch.context() as patch:
        patch.setattr(api.Client,"pages",blocked)
        post(b,action="refresh",library="film")
        assert entered.wait(3)
        worker = app.extensions["jellyfin"].thread
        assert b"After Hours" in b.get("/collection/owned/movie").data
        post(b,action="refresh",library="film")
        assert app.extensions["jellyfin"].thread is worker
        resume.set()
        worker.join(5)
    fake.rows = []
    def broken(*args):
        raise ValueError("Simulated failure before commit")
    with monkeypatch.context() as patch:
        patch.setattr(jf,"rebuild",broken)
        assert refresh(app,b)["status"] == jf.INTERRUPTED
    with app.app_context():
        assert db.session.get(DigitalMatch,film).state == "available"
        assert db.session.get(DigitalMedia,"movie")
        jf.save(first | dict(status=jf.BUSY))
        db.engine.dispose()
    app,b = profiles("restart",Edition.SERVER)
    with app.app_context():
        assert jf.config()["status"] == jf.INTERRUPTED
        assert jf.config()["success"] == first["success"]
    assert b"Cached" in b.get(f"/item/{film}").data
    fake.failure = api.Problem("Sign in again",api.AUTH)
    assert refresh(app,b)["status"] == api.AUTH
    fake.failure = None
    fake.views = []
    assert refresh(app,b)["selected"] == []
    assert "No longer accessible" in b.get(f"/item/{film}").text


def test_incomplete_page_and_credentials(profiles, fake, monkeypatch):
    app,b = profiles("login",Edition.SERVER)
    fake.failure = api.Problem("Invalid credentials",api.AUTH)
    post(b,**LOGIN)
    assert "Authentication failed" in b.get("/settings").text
    assert not list(app.config["DATA_DIR"].glob("*.token"))
    fake.failure = None
    post(b,**LOGIN)
    first = refresh(app,b)
    original = fake.request
    def incomplete(client,path,query=None,body=None):
        if path == "/Items" and query["startIndex"]:
            return dict(Items=[],TotalRecordCount=len(fake.rows))
        return original(client,path,query,body)
    monkeypatch.setattr(fake,"request",incomplete)
    last = refresh(app,b)
    assert last["status"] == api.BAD_DATA and last["snapshot"] == first["snapshot"]
    assert set(fake.calls) <= {"/System/Info/Public","/Users/AuthenticateByName","/Users/Me","/UserViews","/Items"}


def test_keyring_scoping(profiles, fake, monkeypatch):
    from shelfspace import desktop_credentials
    vault = {}
    monkeypatch.setattr(desktop_credentials.keyring,"set_password",lambda s,k,v:vault.update({(s,k):v}))
    monkeypatch.setattr(desktop_credentials.keyring,"get_password",lambda s,k:vault.get((s,k)))
    monkeypatch.setattr(desktop_credentials.keyring,"delete_password",lambda s,k:vault.pop((s,k)))
    app,b = profiles("desktop")
    post(b,**LOGIN)
    assert list(vault.values()) == [TOKEN]
    assert refresh(app,b)["success"]
    post(b,action="disconnect")
    assert not vault


def test_failed_import_keeps_private_state(profiles, fake, monkeypatch):
    from shelfspace import transfer_activation
    from shelfspace.backups import make_backup

    app, b = profiles("receiving", Edition.SERVER)
    film = entry(b, "After Hours", release_year=2025)
    post(b, **LOGIN)
    initial = refresh(app, b)
    with app.app_context():
        portable = io.BytesIO()
        make_backup(portable)
        with ZipFile(portable) as archive:
            raw = archive.read("shelfspace.sqlite3")
            assert URL.encode() not in raw and initial["snapshot"].encode() not in raw
    sender, client = profiles("sending")
    entry(client, "Replacement")
    draft = preview(app, b, export(sender, client))

    def stop(*args):
        raise OSError("simulate interrupted install")

    monkeypatch.setattr(transfer_activation, "install_artwork", stop)
    submit(b, TRANSFER+"/activate", token=draft.token, confirm="replace")
    with app.app_context():
        assert db.session.get(DigitalMatch, film).state == "available"
        assert jf.config()["snapshot"] == initial["snapshot"]
    assert refresh(app, b)["success"]
