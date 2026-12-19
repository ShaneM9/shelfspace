"""Network-free regression coverage for TV artwork and provider retention."""
import re
from datetime import timedelta

import pytest
import requests

from shelfspace import create_app
from shelfspace.images import cleanup
from shelfspace.models import Artwork, External, Item, Season, SeasonArtwork, Setting, db, now
from shelfspace.providers import ProviderError, ProviderThrottled
from shelfspace.retention import expire
from tests.test_shelfspace import add, app, client, identifier, image, submit

STORAGE = "/settings/season-artwork"
POSTER = "https://image.tmdb.org/t/p/w342/cover.jpg"
STILL = "https://image.tmdb.org/t/p/w300/first.jpg"


def setup_show(app, submit, monkeypatch):
    link = add(submit, "On the shelf", "tv")
    submit(link + "/season-count", {"seasons": 3})
    with app.app_context():
        item = db.session.get(Item, identifier(link))
        item.title.external.append(External(provider="tmdb", provider_id="34", media_type="tv"))
        db.session.merge(Setting(key="tmdb_enabled", value=True))
        db.session.commit()
    adapter = app.extensions["providers"].adapters["tmdb"]
    monkeypatch.setattr(adapter, "season", lambda *_: (POSTER, [
        {"number": 1, "title": "The pilot", "summary": "Offline synopsis", "image": STILL},
        {"number": 2, "title": "Twin", "image": STILL}]))
    return link


def picture_paths(client, path):
    page = client.get(path).text
    assert "/api/metadata/thumbnail/" not in page
    return re.findall(r'class="provider-still" src="(/art/[0-9]+)"', page)


@pytest.mark.parametrize("quick", [False, True])
def test_real_transport_restart_and_refresh(app, submit, client, monkeypatch, tmp_path, quick):
    link = setup_show(app, submit, monkeypatch)
    requests_made = []

    class Picture:
        status_code = 200
        headers = {}

        def __init__(self, url):
            self.url = url

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, size):
            requests_made.append(self.url)
            yield image("red" if self.url == POSTER else "gold").read()

    monkeypatch.setattr(requests, "request", lambda method, url, **kwargs: Picture(url))
    route = "/seasons/quick" if quick else "/seasons"
    assert submit(link + route, {"number": 1, "destination": "owned"}).status_code == 302
    assert requests_made == [POSTER, STILL]
    with app.app_context():
        cleanup()
        assert db.session.query(SeasonArtwork).count() == 3
        db.session.merge(Setting(key="tmdb_enabled", value=False))
        db.session.commit()
        db.engine.dispose()

    def offline(*args, **kwargs):
        pytest.fail("Browsing must never contact an artwork or metadata provider")

    monkeypatch.setattr(requests, "request", offline)
    restarted = create_app(dict(DATA_DIR=tmp_path, TESTING=True))
    browser = restarted.test_client()
    episode = link + "/season/1"
    posters = picture_paths(browser, link)
    stills = picture_paths(browser, episode)
    assert len(posters) == 1 and len(stills) == 2 and stills[0] == stills[1]
    assert "Offline synopsis" in browser.get(episode).text
    for path in posters + stills:
        response = browser.get(path)
        assert response.status_code == 200 and response.data.startswith(b"RIFF")
        response.close()
    with restarted.app_context():
        db.engine.dispose()
    with app.app_context():
        db.session.merge(Setting(key="tmdb_enabled", value=True))
        db.session.commit()
    transport = app.extensions["providers"]
    monkeypatch.setattr(transport, "download", lambda *_: image("blue"))
    assert submit(episode + "/refresh").status_code == 302
    replacement = picture_paths(client, episode)
    assert len(replacement) == 2 and replacement != stills

    def unavailable(*args):
        raise ProviderError("offline")

    monkeypatch.setattr(transport, "download", unavailable)
    assert submit(episode + "/refresh").status_code == 302
    assert picture_paths(client, episode) == replacement
    assert submit(link + "/seasons/remove", {"number": 1, "destination": "owned",
                                             "copy_id": identifier(link)}).status_code == 302
    with app.app_context():
        assert not db.session.query(SeasonArtwork).count()
        assert not db.session.query(Artwork).count()


def test_existing_season_resumable_download_and_expiry(app, submit, client, monkeypatch):
    link = setup_show(app, submit, monkeypatch)
    key = (identifier(link), 2)
    due = now() + timedelta(days=17)
    with app.app_context():
        db.session.add(Season(item_id=key[0], number=2, episode_count=2, provider="tmdb",
                              poster=POSTER, expires_at=due, progress="In Progress",
                              episodes=[{"number": 1, "image": STILL}, {"number": 2, "image": "https://bad.invalid"}]))
        db.session.commit()
    assert not picture_paths(client, link)
    episode = link + "/season/2"
    assert not picture_paths(client, episode)
    assert submit(STORAGE, {"action": "plan"}).json["jobs"] == [{"item": key[0], "number": 2, "count": 2}]
    calls = []

    def partial(adapter, url):
        calls.append(url)
        if url == STILL and len(calls) == 2:
            raise ProviderThrottled("try later")
        return image("green" if url == POSTER else "navy")

    monkeypatch.setattr(app.extensions["providers"], "download", partial)
    job = {"action": "save", "item": key[0], "number": 2}
    assert submit(STORAGE, job).json == {"saved": 1, "missing": 1, "stopped": True}
    assert submit(STORAGE, job).json == {"saved": 1, "missing": 0, "stopped": False}
    plan = submit(STORAGE, {"action": "plan"}).json
    assert plan["jobs"] == [] and plan["saved"] == plan["total"] == 2
    assert plan["expiry"] == due.date().isoformat()
    assert "2 of 2" in client.get("/settings").text
    with app.app_context():
        assert all(a.expires_at == due for a in db.session.query(Artwork))
    assert calls == [POSTER, STILL, STILL]
    assert len(picture_paths(client, episode)) == 1
    assert submit(episode + "/episode/1", {"title": "My own name", "image": (image("pink"), "mine.png")}).status_code == 302
    custom = picture_paths(client, episode)
    assert submit(episode + "/refresh").status_code == 302
    assert picture_paths(client, episode)[0] == custom[0]
    assert "My own name" in client.get(episode).text
    assert submit("/settings/maintain", {"action": "tmdb", "confirm": "yes"}).status_code == 302
    assert picture_paths(client, episode) == custom
    assert "My own name" in client.get(episode).text
    with app.app_context():
        assert db.session.get(Season, key).progress == "In Progress"
        assert not db.session.query(SeasonArtwork).count()
        assert db.session.query(Artwork).count() == 1


def test_automatic_expiry_does_not_delete_manual_uploads(app, client, submit, monkeypatch):
    link = setup_show(app, submit, monkeypatch)
    monkeypatch.setattr(app.extensions["providers"], "download", lambda *_: image("blue"))
    submit(link + "/seasons", {"number": 1})
    submit(link + "/seasons", {"number": 1, "edit": "yes", "image": (image("yellow"), "manual.png")})
    posters = picture_paths(client, link)
    with app.app_context():
        db.session.get(Season, (identifier(link), 1)).expires_at = now() - timedelta(days=1)
        db.session.commit()
        expire()
    assert picture_paths(client, link) == posters and len(posters) == 1
    assert not picture_paths(client, link + "/season/1")
