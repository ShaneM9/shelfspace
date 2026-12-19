"""Deterministic, local insights and collector milestones."""
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from .analytics import COMMUNITY, MEDIA, RELEASE_YEAR, Analytics, Scope, ratio, title_backdrop
from .analytics_storage import project
from .models import Genre, Item, Platform, Setting, Title, db

ACHIEVEMENTS = (
    ("beginnings", "Humble Beginnings", "Own 10 entries", "entries", 10),
    ("shelf-builder", "Shelf Builder", "Own 100 entries", "entries", 100),
    ("archivist", "The Archivist", "Own 500 entries", "entries", 500),
    ("1k", "The 1K Club", "Own 1,000 entries", "entries", 1000),
    ("curator", "The Curator", "Own 2,500 entries", "entries", 2500),
    ("universe", "A Universe of Media", "Own 5,000 entries", "entries", 5000),
    ("cinema", "Private Cinema", "Own 500 movie titles", "movie", 500),
    ("vault", "The Game Vault", "Own 250 game titles", "game", 250),
    ("binge", "Binge Master", "Own 100 TV titles", "tv", 100),
    ("hopper", "Platform Hopper", "Own games across 5 platforms", "platforms", 5),
    ("connoisseur", "Console Connoisseur", "Own games across 10 platforms", "platforms", 10),
    ("traveller", "Time Traveller", "Own titles from 6 different release decades", "decades", 6),
    ("explorer", "Genre Explorer", "Own titles across 10 recognised genres", "genres", 10),
    ("list-maker", "The List Maker", "Create a custom list", "lists", 1),
    ("mixed-list", "The Curator's Shelf", "Create a mixed-media custom list", "mixed", 1),
    ("covers", "Cover to Cover", "Give every owned copy a cover with at least 10 copies", "covers", 1),
)
ACHIEVEMENTS += tuple(
    (f"entries-{target}", f"{target:,} on the shelves", f"Own {target:,} entries", "entries", target)
    for target in (25, 50, 250, 750, 1500, 2000, 7500, 10000, 25000)
)
ACHIEVEMENTS += tuple(
    (f"{key}-{target}", f"{target:,} {name.lower()}", f"Own {target:,} distinct {name.lower()}",
     key, target)
    for key, name in MEDIA.items() for target in (10, 25, 50, 100, 250, 500, 1000)
    if (key, target) not in (("movie", 500), ("game", 250), ("tv", 100))
)
ACHIEVEMENTS += tuple(
    (f"era-{year}-{target}", label, f"Own {target} titles released in the {year}s", f"era-{year}", target)
    for year, label in ((1980, "Eighties Kid"), (1990, "Nineties Nostalgia"), (2000, "Millennium Bug"))
    for target in (10, 25, 50)
)
PHYSICAL_BADGES = {"vhs": "VHS", "dvd": "DVD", "blu-ray": "Blu-ray"}
ACHIEVEMENTS += tuple(
    (f"{key}-{target}", f"{label} collection", f"Own {target} {label} entries", key, target)
    for key, label in PHYSICAL_BADGES.items() for target in (10, 25, 50)
)
ARCHETYPES = {
    "action": ("The Thrill Seeker", ("action", "shooter", "fighting", "beat 'em up")),
    "strategy": ("The Strategist", ("strategy", "tactical", "real time strategy (rts)", "turn-based strategy (tbs)")),
    "worlds": ("The World Traveller", ("role-playing (rpg)", "role-playing", "adventure", "fantasy")),
    "future": ("The Futurist", ("science fiction", "sci-fi", "sci-fi & fantasy")),
    "horror": ("The Night Owl", ("horror", "survival horror")),
    "mystery": ("The Sleuth", ("mystery", "crime", "thriller")),
    "comedy": ("The Comedy Collector", ("comedy",)),
    "drama": ("The Story Seeker", ("drama", "romance")),
    "family": ("The Family Curator", ("animation", "family", "kids")),
}
ACHIEVEMENTS += tuple(
    (f"genre-{key}-{target}", title, f"Own {target} titles in this genre group", key, target)
    for key, (title, _) in ARCHETYPES.items() for target in (10, 25, 50)
)
ACHIEVEMENTS += (
    ("rated-25", "First Reviews", "Personally rate 25 owned entries", "personal", 25),
    ("rated-100", "Shelf Critic", "Personally rate 100 owned entries", "personal", 100),
    ("cover-100", "Gallery Wall", "Give 100 owned entries covers", "covered", 100),
    ("runtime-50", "Timed to Perfection", "Record runtime for 50 movies", "movie_runtime", 50),
    ("rated-10", "Getting to Know Your Shelf", "Personally rate 10 owned titles", "rated_titles", 10),
    ("rated-50", "Review Regular", "Personally rate 50 owned titles", "rated_titles", 50),
    ("rated-500", "The Review Archive", "Personally rate 500 owned titles", "rated_titles", 500),
    ("lists-5", "Shelf Organiser", "Create five custom lists", "lists", 5),
    ("format-explorer", "Format Explorer", "Own entries in five recorded formats", "formats", 5),
    ("retro-25", "Retro Shelf", "Own 25 titles released before 2000", "retro", 25),
)
PREFIX = "analytics_achievement:"


def leaders(rows):
    if not rows:
        return [], 0
    best = max(row[1] for row in rows)
    return [row[0] for row in rows if row[1] == best], best


def personality(analytics, counts, known, used=None):
    def result(title, stat, copy, art=()):
        return dict(title=title, stat=stat, copy=copy, art=art)

    if known < 5:
        return result("A collection in the making", f"{known} owned titles with genres",
                      "Add genres to at least five titles to discover your collector personality.")
    ordered = sorted(counts, key=lambda key: (-counts[key], key))
    winner, runner_up = ordered[:2]
    hits = counts[winner]
    if hits < known * .35 or hits - counts[runner_up] < max(2, known * .1):
        return result("The Eclectic Collector", f"{known} owned titles with genres",
                      "Your shelves have room for many different stories and styles.",
                      showcase(analytics, Title.genres.any(), 10, covers_only=True, used=used))
    name, genres = ARCHETYPES[winner]
    return result(name, f"{hits} of {known} titles with genres",
                  "Based on the genres represented most strongly on your shelves.",
                  showcase(analytics, Title.genres.any(func.lower(Genre.name).in_(genres)), 10, covers_only=True, used=used))


def showcase(analytics, criterion, limit=1, *, covers_only=False, used=None):
    artwork = func.coalesce(Item.cover_id, Title.cover_id)
    backdrop = title_backdrop()
    available = artwork.is_not(None)
    if not covers_only:
        available |= backdrop.is_not(None)
    if used:
        available &= (artwork.is_(None) | artwork.not_in(used)) & (backdrop.is_(None) | backdrop.not_in(used))
    query = (analytics.query(Title.title, func.min(Item.id).label("id"),
                             func.max(artwork).label("cover"), backdrop.label("backdrop"))
             .where(criterion, available).group_by(Title.id).order_by(Title.title, Title.id))
    if used is None:
        return analytics.rows(query.limit(limit))
    result = []
    for row in analytics.rows(query.limit(max(32, limit))):
        if row.cover in used or row.backdrop in used:
            continue
        used.update(asset for asset in (row.cover, row.backdrop) if asset)
        result.append(row)
        if len(result) == limit:
            break
    return result


def evaluate_achievements(progress, persist=False, extra=()):
    definitions = ACHIEVEMENTS + tuple(extra)
    keys = [PREFIX + code for code, *_ in definitions]
    previous = dict(db.session.execute(select(Setting.key, Setting.value).where(Setting.key.in_(keys))).all())
    newly_earned = [PREFIX + code for code, _, _, metric, target in definitions                    if progress.get(metric, 0) >= target and PREFIX + code not in previous]
    if persist and newly_earned:
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        statement = insert(Setting).on_conflict_do_nothing(index_elements=["key"])
        db.session.execute(statement, [{"key": key, "value": timestamp} for key in newly_earned])
        db.session.commit()
        previous = dict(db.session.execute(select(Setting.key, Setting.value).where(Setting.key.in_(keys))).all())
    return [dict(key=code, title=title, description=description, current=progress.get(metric, 0),
                 target=target, group=badge_group(code, metric), family=badge_family(metric), unlocked=PREFIX + code in previous or progress.get(metric, 0) >= target,
                 recognised=previous.get(PREFIX + code))
            for code, title, description, metric, target in definitions]


def badge_family(metric):
    return {"covers": "covered", "personal": "rated_titles"}.get(metric, metric)


def badge_group(code, metric):
    if metric == "entries":
        return "Milestones"
    if metric in MEDIA or metric in PHYSICAL_BADGES:
        return "Media and formats"
    if metric in ARCHETYPES or metric == "genres":
        return "Genres"
    if metric.startswith(("platform-", "family-")) or metric == "platforms":
        return "Platforms"
    if metric in ("decades", "retro") or metric.startswith("era-"):
        return "Release eras"
    return "Collection management"


def fun_dashboard(variation=0, persist=False, explore=False):
    unique = Analytics(Scope(count="titles"))
    copies = Analytics()
    summary = unique.overview()
    release = unique.release()
    platforms = unique.platform_counts()
    genres, mixed = unique.variety()
    health = {field: (present, applicable) for field, _, present, applicable, _ in copies.health()}
    covered, eligible = health.get("cover", (0, 0))
    progress = summary | summary["media"] | {"genres": genres, "mixed": mixed, "decades": len(release["decades"]),
                                               "covers": int(eligible >= 10 and covered == eligible)}
    genre_data = {
        key: unique.rows(unique.query(unique.count).where(
            Title.genres.any(func.lower(Genre.name).in_(names))))[0][0]
        for key, (_, names) in ARCHETYPES.items()
    }
    known_genres = unique.rows(unique.query(unique.count).where(Title.genres.any()))[0][0]
    progress.update({f"era-{year}": count for year, count in release["decades"]})
    progress.update(genre_data)
    progress["rated_titles"] = unique.rows(unique.query(unique.count).where(Item.personal_rating.is_not(None)))[0][0]
    progress.update(covered=covered, personal=health.get("personal", (0, 0))[0],
                    movie_runtime=health.get("movie_runtime", (0, 0))[0],
                    retro=sum(count for year, _, count in release["years"] if year < 2000))
    progress.update({name.lower(): count for name, count, _, _ in copies.format_counts()
                     if name and name.lower() in PHYSICAL_BADGES})
    extra = []
    platform_totals = {identifier: count for _, count, identifier, _, _ in platforms}
    families = {
        "nintendo": ("Nintendo", {18, 19, 4, 21, 5, 41, 130, 33, 22, 24, 20, 37}),
        "playstation": ("PlayStation", {7, 8, 9, 48, 167, 38, 46}),
        "sega": ("Sega", {64, 29, 32, 23, 35}),
        "xbox": ("Xbox", {11, 12, 49, 169}),
        "classic": ("Classic systems", {59, 15, 25, 16}),
        "pc": ("PC", {6}),
    }
    registered = db.session.scalars(select(Platform).order_by(Platform.position, Platform.id)).all()
    recognised_keys = set(db.session.scalars(select(Setting.key).where(Setting.key.startswith(PREFIX))))
    named_platform_badges = {
        (8, 100): "PS2 Professional", (4, 10): "N64 Novice", (11, 50): "Xbox Fanatic",
        (23, 25): "Dreamcast Dreamer", (33, 50): "Game Boy Veteran", (19, 100): "Super Nintendo Specialist",
        (7, 10): "PlayStation Pioneer", (52, 50): "Arcade Archaeologist",
    }
    for platform in registered:
        key = f"platform-{platform.id}"
        count = platform_totals.get(platform.id, 0)
        progress[key] = count
        for target in (10, 25, 50, 100, 250):
            code = f"{key}-{target}"
            if explore or (platform.visible and count) or count >= target or PREFIX + code in recognised_keys:
                mapping = str((platform.mappings or {}).get("igdb", ""))
                title = named_platform_badges.get((int(mapping), target)) if mapping.isdecimal() else None
                extra.append((code, title or f"{platform.name}: {target} games",
                              f"Own {target} games on {platform.name}", key, target))
    for family, (name, identifiers) in families.items():
        matching = [platform.id for platform in registered if str((platform.mappings or {}).get("igdb"))
                    in {str(identifier) for identifier in identifiers}]
        key = f"family-{family}"
        progress[key] = unique.rows(unique.query(unique.count).where(
            Title.media_type == "game", Item.platform_id.in_(matching)))[0][0] if matching else 0
        for target in (25, 50, 100):
            code = f"{key}-{target}"
            if explore or progress[key] or PREFIX + code in recognised_keys:
                extra.append((code, name, f"Own {target} distinct games in the {name} family", key, target))
    unlocked = evaluate_achievements(progress, persist, extra)
    known_years = sorted(((year, titles) for year, _, titles in release["years"]),
                         key=lambda row: (-row[1], row[0]))[:5]
    pending = unique.rows(unique.query(unique.count).where(
        Title.media_type == "game", Item.progress == "Unplayed"))[0][0]
    celebrations = [
        ("backlog", "The Backlog", pending or summary["media"].get("game", 0),
         "marked unplayed" if pending else "owned games ready to explore"),
        ("movie-night", "Movie Night", summary["media"].get("movie", 0), "owned movies"),
        ("binge", "Binge Material", summary["media"].get("tv", 0), "owned TV titles"),
        ("milestones", "Milestones", sum(badge["unlocked"] for badge in unlocked), "achievements earned"),
    ]
    if known_years:
        celebrations.append(("era", "Golden Era", known_years[0][0], f"{known_years[0][1]} owned titles"))

    facts = []

    def fact(key, title, value, copy, cover=None, item=None):
        facts.append(dict(key=key, title=title, value=value, copy=copy, cover=cover, item=item))

    years, year_count = leaders([(year, titles) for year, _, titles in release["years"]])
    decades, decade_count = leaders(release["decades"])
    if years:
        fact("year", "Favourite release year" if len(years) == 1 else "Joint favourite release years",
             ", ".join(map(str, years)), f"{year_count} unique titles released in each listed year.")
    if decades:
        fact("decade", "Favourite decade" if len(decades) == 1 else "Joint favourite decades",
             ", ".join(f"{item}s" for item in sorted(decades)), f"{decade_count} unique titles per decade.")
    oldest, newest = release["oldest"], release["newest"]
    if oldest and newest:
        for key, label, row in (("oldest", "Oldest known title", oldest), ("newest", "Newest known title", newest)):
            fact(key, label, row.title, f"Released in {row.year}.", row.cover, row.id)
        if oldest.year < newest.year:
            fact("span", "Across the years", f"{newest.year - oldest.year} years",
                 f"From {oldest.year} to {newest.year}, using known release years.")
    movie, _ = unique.runtimes()
    if movie[0] >= 2:
        fact("movie-time", "A movie marathon", f"{movie[1] / 60:.1f} hours",
             f"Watching the {movie[0]} movies with known runtimes back to back would take {movie[1] / 1440:.1f} days.")
    projection = project(unique.owned_video())
    tv = projection["media"]["tv"]
    if tv["known_minutes"]:
        fact("tv-time", "Next episode?", f"{tv['known_minutes'] / 60:.1f} hours",
             f"Known episode counts and runtimes for {tv['known']} owned TV titles. At two hours a day, that's {tv['known_minutes'] / 120:.1f} days.")
    games = summary["media"].get("game", 0)
    if games >= 5:
        fact("game-days", "One game a day", f"{games} days",
             "Try a different owned game each day. Your playtime is up to you.")
    gem = unique.lowest_popularity_gem()
    if gem:
        fact("gem", "Hidden gem", gem.title, f"{gem.rating:.1f} / 5 from {gem.votes} votes. Eligible titles have at least 4 / 5 and 5–100 votes.", gem.cover, gem.id)
    longest = unique.ranking("movie", "runtime", limit=1)
    if longest:
        row = longest[0]
        fact("longest", "Settle in", row.title, f"The longest known movie runs for {row.rating} minutes.", row.cover, row.id)
    if variation and len(facts) > 2:
        tail = facts[2:]
        offset = variation % len(tail)
        facts[2:] = tail[offset:] + tail[:offset]
    from .models import GameDetails, MediaCompany, Company, Credit, Person
    rank_sources = [
        ("Gaming platforms", [(row[0], row[1]) for row in platforms if row[0]][:5],
         lambda value: Title.media_type == "game", next((row[2] for row in platforms if row[0]), None)),
        ("Genres", unique.genres(limit=5), lambda value: Title.genres.any(Genre.name == value), None),
        ("Release years", known_years, lambda value: RELEASE_YEAR == value, None),
        ("Release decades", release["decades"][:5],
         lambda value: RELEASE_YEAR.between(value, value + 9), None),
        ("Directors", unique.credits("director", "movie"),
         lambda value: Title.credits.any((Credit.role == "director") & Credit.person.has(Person.name == value)), None),
        ("Developers", unique.credits("developer", "game"),
         lambda value: Title.companies.any((MediaCompany.role == "developer") & MediaCompany.company.has(Company.name == value)), None),
        ("Franchises", unique.details_grouped(GameDetails.franchise, GameDetails, 5),
         lambda value: Title.id.in_(select(GameDetails.title_id).where(GameDetails.franchise == value)), None),
    ]
    used = set()
    ranks = []
    for label, rows, criterion, platform in rank_sources:
        if not rows:
            continue
        winner = rows[0][0]
        condition = criterion(winner)
        if platform:
            condition &= Item.platform_id == platform
        ranks.append((label, rows, showcase(unique, condition, used=used)))
    celebration_art = {key: showcase(unique, Title.media_type == kind, used=used) for key, kind in
                       (("backlog", "game"), ("movie-night", "movie"), ("binge", "tv"))}
    if known_years:
        celebration_art["era"] = showcase(unique, RELEASE_YEAR == known_years[0][0], used=used)
    celebration_art["milestones"] = showcase(unique, Title.id.is_not(None), used=used)
    coverage = unique.rows(unique.query(Title.media_type, unique.count,
        func.count(func.distinct(Title.id)).filter((Title.community_rating_count >= 5) & (COMMUNITY.is_not(None))),
        func.count(func.distinct(Title.id)).filter(Title.community_rating_count.is_(None) & (COMMUNITY.is_not(None))))
        .group_by(Title.media_type))
    gallery_coverage = {key: (total, eligible, missing) for key, total, eligible, missing in coverage}
    gallery_coverage["all"] = tuple(sum(row[index] for row in coverage) for index in (1, 2, 3))
    gallery = {key: unique.ranking(key, limit=8) for key in MEDIA}
    gallery["all"] = unique.ranking(limit=8)
    return dict(summary=summary, personality=personality(unique, genre_data, known_genres, used), facts=facts,
                used_art=sorted(used),
                ranks=ranks, achievements=unlocked, years=known_years, celebrations=celebrations,
                celebration_art=celebration_art, gallery=gallery, gallery_coverage=gallery_coverage,
                media_names=MEDIA, explore=explore)
