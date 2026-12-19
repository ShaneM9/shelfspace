"""Synthetic fixtures for local dashboard totals, coverage, projections and scale."""
from datetime import date, datetime
import os
from types import SimpleNamespace
import time

import pytest
from sqlalchemy import select

from shelfspace.analytics import Analytics, Scope
from shelfspace.analytics_fun import ARCHETYPES, evaluate_achievements, fun_dashboard, leaders, personality
from shelfspace.analytics_routes import rating_context
from shelfspace.analytics_storage import Assumptions, measure_storage, project, television_ownership
from shelfspace.models import (Company, Credit, CustomList, Format, GameDetails, Genre, Item,
                               MediaCompany, Membership, Person, Platform, TVDetails,
                               TelevisionOwnership, Title, db)
from tests.test_shelfspace import app, client, submit


def seed():
    console = db.session.scalar(select(Platform).where(Platform.name == "NES"))
    console.visible = False
    dvd = db.session.scalar(select(Format).where(Format.name == "DVD"))
    digital = db.session.scalar(select(Format).where(Format.name == "Digital"))
    action, drama = Genre(name="Action"), Genre(name="Drama")
    director = Person(name="Director A")
    studio = Company(name="Studio A")
    film = Title(title="Local film", media_type="movie", genres=[action, drama], release_year=1995,
                 release_date=date(1996, 6, 1), runtime_minutes=120, community_rating=80,
                 community_rating_scale=100, community_rating_count=55,
                 credits=[Credit(person=director, role="director", position=0)])
    game = Title(title="Local game", media_type="game", release_year=1996, genres=[action],
                 community_rating=8, community_rating_scale=10, community_rating_count=4,
                 game=GameDetails(franchise="Series A"),
                 companies=[MediaCompany(company=studio, role="developer", position=0)])
    show = Title(title="Local show", media_type="tv", runtime_minutes=30,
                 tv=TVDetails(seasons=3, episodes=20, season_info=[
                     {"season_number": 1, "episode_count": 6},
                     {"season_number": 2, "episode_count": 8},
                 ]))
    added = datetime(2025, 2, 3, 12)
    entries = [
        Item(title=film, format=dvd, purchase_price_minor_units=0, purchase_currency="GBP",
             added_at=added, personal_rating=5),
        Item(title=film, format=digital, purchase_price_minor_units=1250, purchase_currency="USD", added_at=added),
        Item(title=game, platform=console, progress="Unplayed", added_at=added),
        Item(title=show, format=dvd, television=TelevisionOwnership(scope="Individual season", selection="Season 1"),
             added_at=datetime(2025, 3, 1)),
        Item(title=show, format=digital, television=TelevisionOwnership(scope="Multiple seasons", selection="1, 2"),
             added_at=datetime(2025, 3, 1)),
        Item(title=Title(title="Wish only", media_type="movie"), ownership_status="wishlist",
             target_price_minor_units=1900, target_currency="EUR"),
    ]
    shelf = CustomList(name="Mixed")
    db.session.add_all([*entries, shelf, Membership(custom_list=shelf, item=entries[0]),
                        Membership(custom_list=shelf, item=entries[2])])
    db.session.commit()
    return entries


def test_local_counts_and_rankings(app, client):
    with app.app_context():
        seed()
        entries = Analytics()
        titles = Analytics(Scope(count="titles"))
        assert entries.overview()["entries"] == 5
        assert titles.overview()["titles"] == 3
        assert titles.overview()["copies"] == 2
        assert titles.overview()["wishlist_all"] == 1
        assert titles.overview()["lists"] == 1
        assert titles.platform_counts()[0][:2] == ("NES", 1)
        assert titles.platform_counts()[0].visible is False
        assert titles.format_counts()[0][:2] == ("DVD", 2)
        assert dict(titles.genres()) == {"Action": 2, "Drama": 1}
        assert sum(dict(titles.genres("movie")).values()) == 2
        assert titles.credits("director", "movie") == [("Director A", 1)]
        assert entries.credits("director", "movie") == [("Director A", 2)]
        assert titles.variety() == (2, 1)
        assert Analytics(Scope(ownership="wishlist")).overview()["entries"] == 1
        assert titles.release()["years"] == [(1996, 3, 2)]
        assert titles.release()["decades"] == [(1990, 2)]
        assert titles.release()["missing"] == 1
        assert leaders([(1996, 2), (1997, 2), (1998, 1)]) == ([1996, 1997], 2)
        assert titles.growth(date(2025, 2, 9))["week"] == 3
        assert titles.growth()["busiest"] == ["2025-02"]
        assert titles.ratings()["community"] == (4.0, 2)
        assert titles.ratings()["personal"] == (5.0, 1)
        assert len(titles.ranking()) == 1
        assert titles.ranking()[0].votes == 55
        assert titles.runtimes()[0][:2] == (1, 120)
        assert entries.runtimes()[0][:2] == (2, 240)
        spending = entries.finances()
        assert spending["priced"] == 2 and spending["denominator"] == 5
        assert {row.currency: row.total for row in spending["owned"]} == {"GBP": 0, "USD": 1250}
        assert Analytics(Scope(ownership="all")).finances()["target"] == [("EUR", 1900, 1)]
        health = {key: (have, total, percent) for key, _, have, total, percent in titles.health()}
        assert health["platform"] == (1, 1, 100)
        assert health["purchase"] == (2, 5, 40)
        assert health["community"] == (3, 5, 60)
        assert titles.random_pick("game", True).title == "Local game"
        assert titles.random_pick("movie", True) is None
        assert titles.random_pick("tv").title == "Local show"

    stats = client.get("/analytics/stats?count=titles&ownership=all")
    assert stats.status_code == 200
    assert b"Owned titles" in stats.data and b"Recorded spending" not in stats.data
    for tab in ("catalogue", "media", "ratings", "storage", "health"):
        assert client.get(f"/analytics/stats?tab={tab}").status_code == 200
    assert b"10.00 / 10" in client.get("/analytics/stats?tab=ratings").data
    year = client.get("/analytics/year?year=1996").json
    assert len(year["items"]) == 2 and {item["media"] for item in year["items"]} == {"Movies", "Games"}
    assert len(client.get("/analytics/year?year=1996&media=movie").json["items"]) == 1
    media = client.get("/analytics/stats?tab=media").data
    assert b"Movie rankings" in media and b"ranking=director" in media
    ranked = client.get("/collection/owned/movie?ranking=director&match=Director+A")
    assert b"Local film" in ranked.data and b"Clear ranking filter" in ranked.data
    assert b"Local film" not in client.get("/collection/owned/movie?ranking=director&match=Unknown").data
    assert b"Local film" in client.get("/collection/owned/movie?ranking=runtime&match=120").data
    assert client.get("/analytics/health/movie_runtime?tab=media").status_code == 200
    assert b"Local show" in client.get("/analytics/health/release").data
    assert b"Wish only" not in client.get("/analytics/health/release").data


def test_partial_season_projection(app):
    with app.app_context():
        seed()
        video = Analytics().owned_video()
        known = project(video)
        assert known["media"]["tv"]["episodes"] == 14
        assert known["media"]["tv"]["seasons"] == 2
        assert known["media"]["tv"]["known_minutes"] == 420
        assert known["media"]["movie"]["known_minutes"] == 120
        assert known["total"] == 540 * 60 * 1_000_000
        assert known["capacity"] == known["total"] * 5 // 4
        changed = project(video, Assumptions(bitrate=4, extras_percent=20))
        assert changed["capacity"] == known["total"] * 3 // 4
    unknown = SimpleNamespace(id=1, title_id=1, media_type="tv", runtime_minutes=None, format="DVD",
                              scope="Individual special", selection="Holiday", seasons=3, episodes=99, season_info=[])
    assert television_ownership([unknown]) == (None, None)
    assert project([unknown])["media"]["tv"]["bytes"] is None
    result = project([unknown], Assumptions(episode_minutes=20, episodes=4, estimate_missing=True))
    assert result["media"]["tv"]["minutes"] == 80
    assert result["media"]["tv"]["estimated"] == 1
    assert result["media"]["tv"]["episodes"] is None


def test_storage_boundaries(tmp_path, monkeypatch):
    root = tmp_path / "collection"
    root.mkdir()
    covers = root / "covers"
    covers.mkdir()
    (covers / "cover").write_bytes(b"1234")
    os.link(covers / "cover", covers / "same-file")
    (root / "shelfspace.sqlite3").write_bytes(b"123")
    (root / "unrecognised").write_bytes(b"outside the scan")
    outside = tmp_path / "unrelated"
    outside.mkdir()
    (outside / "extra").write_bytes(b"outside the scan")
    linked = False
    try:
        (covers / "link").symlink_to(outside, target_is_directory=True)
        linked = True
    except OSError:
        pass
    assert measure_storage(root)["total"] == 7
    if linked:
        assert measure_storage(root)["skipped"] == 1
    scandir = os.scandir
    def unreadable(path):
        if path == covers:
            raise PermissionError
        return scandir(path)
    monkeypatch.setattr(os, "scandir", unreadable)
    result = measure_storage(root)
    assert result["total"] == 3 and result["skipped"] == 1
    monkeypatch.undo()


def test_empty_and_live_changes(app, client, submit):
    assert b"Analytics Dashboards" in client.get("/home").data
    assert b"Unavailable" in client.get("/analytics/stats?tab=ratings").data
    assert b"A collection in the making" in client.get("/analytics/fun").data
    assert client.get("/analytics/pick").json == {"item": None}
    with app.app_context():
        assert not fun_dashboard()["facts"]
        threshold = evaluate_achievements({"entries": 10}, persist=True)
        assert threshold[0]["unlocked"] and threshold[0]["recognised"]
        assert evaluate_achievements({"entries": 0})[0]["unlocked"]
        seed()
        summary = Analytics(Scope(count="titles")).overview()
        assert summary["entries"] == 5
        assert personality(Analytics(), {}, 3)["title"] == "A collection in the making"
        counts = dict.fromkeys(ARCHETYPES, 0) | {"action": 9}
        assert personality(Analytics(), counts, 10)["title"] == "The Thrill Seeker"
        assert fun_dashboard()["facts"]
    picked = client.get("/analytics/pick?media=game&pending=yes").json
    assert picked["item"]["title"] == "Local game"
    fun_page = client.get("/analytics/fun").data
    assert b"Director A" in fun_page
    assert b"Add genres to at least five titles" in fun_page
    assert b"built-in method" not in fun_page
    for _ in range(20):
        snapshot = client.get("/analytics/storage").json
        if snapshot["result"]:
            break
        time.sleep(.025)
    assert snapshot["result"]["total"] > 0
    assert submit("/analytics/storage/refresh").status_code == 302


def test_ratings_remediation_and_projection_reconcile(app, client):
    with app.app_context():
        entries = seed()
        entries[1].personal_rating = 3
        entries[3].title.runtime_minutes = None
        db.session.commit()
        owned = Analytics(Scope(count="titles"))
        ratings = rating_context(owned)
        assert ratings["total"] == 3
        assert ratings["own"] == [8]
        assert ratings["paired"][0].community == 8
        assert ratings["signed"] == ratings["absolute"] == 0
        assert dict(owned.title_styles()) == {"Mixed formats": 2, "Unspecified": 1}
        projection = project(owned.owned_video(), Assumptions(estimate_missing=True))
        assert sum(value for _, value in projection["formats"]) == projection["total"]
        assert 0 < sum(projection["assumed_by_format"].values()) < projection["total"]
        movie = entries[0].id
        game = entries[2].id

    assert b"Local film" not in client.get("/analytics/health/personal?tab=ratings").data
    assert b"Local game" in client.get("/analytics/health/personal?tab=ratings").data
    assert client.get(f"/analytics/pick?exclude={movie}&exclude={game}").json["item"]["media"] == "TV"


@pytest.mark.parametrize("volume", [1000, 10000])
def test_synthetic_dashboard_scale(app, client, volume):
    with app.app_context():
        db.session.execute(db.insert(Title), [{"id": i, "title": f"Synthetic {i}",
            "media_type": ("movie", "game", "tv")[i % 3], "release_year": 1970 + i % 55}
            for i in range(1, volume + 1)])
        db.session.execute(db.insert(Item), [{"title_id": i, "ownership_status": "owned",
            "added_at": datetime(2025, i % 12 + 1, 1)} for i in range(1, volume + 1)])
        db.session.commit()
        assert Analytics().overview()["entries"] == volume
    started = time.perf_counter()
    stats = client.get("/analytics/stats")
    first = time.perf_counter() - started
    started = time.perf_counter()
    fun = client.get("/analytics/fun")
    second = time.perf_counter() - started
    print(f"Synthetic {volume}: stats {first:.3f}s, fun {second:.3f}s")
    assert stats.status_code == fun.status_code == 200
    assert len(stats.data) < 1_000_000 and len(fun.data) < 250_000
    assert first < 10 and second < 10
