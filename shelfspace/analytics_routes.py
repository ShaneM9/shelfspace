"""Views for Shelfspace's offline dashboards."""
from collections import Counter, defaultdict
from itertools import accumulate, zip_longest
from statistics import mean

from sqlalchemy import case, func

from flask import abort, current_app, redirect, render_template, request, url_for

from .analytics import COMMUNITY, HEALTH, MEDIA, MEDIA_RANKINGS, RELEASE_YEAR, Analytics, Scope, ratio
from .analytics_fun import fun_dashboard, showcase
from .analytics_storage import PROFILES, Assumptions, project
from .models import Format, Item, MovieDetails, Platform, TVDetails, Title
from .routes import bp, locked

PALETTE = {"game": "#4dd7ef", "movie": "#ad8bff", "tv": "#f78abb", "sports": "#65e2bb", "music": "#ff995e",
           "wishlist": "#ffd078", "neutral": "#8492b7"}
PROJECTION_KEYS = ("quality", "bitrate", "movie_minutes", "episode_minutes", "episodes",
                   "free_percent", "extras_percent", "estimate_missing")


def url_args(keys):
    return {key: request.args[key] for key in keys if key in request.args}


COLOURS = (PALETTE["game"], PALETTE["movie"], PALETTE["tv"], PALETTE["wishlist"], "#65e2bb", "#a5a9cf")


def storage_size(size):
    if size is None:
        return "Unavailable"
    value = size
    for unit in ("B", "KiB", "MiB", "GiB", "TiB", "PiB"):
        if value < 1024 or unit == "PiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024


def minutes_display(minutes):
    return "Unavailable" if minutes is None else f"{minutes / 60:,.1f} h"


def chart(title, rows, kind="bar", series="Titles", colours=None):
    labels = [str(row[0]) for row in rows]
    values = [row[1] for row in rows]
    return dict(title=title, labels=labels, series=[dict(label=series, data=values, colour=colours or COLOURS[1])],
                kind=kind)


def stacked(title, rows, kind="bar", periods=None):
    values = {(period, media): count for period, media, count in rows}
    periods = periods if periods is not None else sorted({period for period, _ in values})
    return dict(title=title, labels=list(map(str, periods)), kind=kind, stacked=True,
                series=[dict(label=label, colour=PALETTE[media], data=[values.get((period, media), 0) for period in periods])
                        for media, label in MEDIA.items() if any(key[1] == media for key in values)])


def growth_charts(growth):
    counts = defaultdict(int)
    for period, _, count in growth["rows"]:
        counts[period] += count
    periods = sorted(counts)
    if periods:
        first_year, first_month = map(int, periods[0].split("-"))
        last_year, last_month = map(int, periods[-1].split("-"))
        start = first_year * 12 + first_month - 1
        end = last_year * 12 + last_month - 1
        if end - start <= 600:
            periods = [f"{offset // 12:04d}-{offset % 12 + 1:02d}" for offset in range(start, end + 1)]
    cumulative = list(zip(periods, accumulate(counts[period] for period in periods)))
    monthly = stacked("Catalogue additions by month", growth["rows"], periods=periods)
    return [monthly, chart("Catalogue Volume", cumulative, "line", "Entries")]


TABS = dict(overview="Overview", catalogue="Catalogue", media="Media", ratings="Ratings",
            storage="Storage", health="Health")


def donut(title, rows, colours=None, limit=None):
    rows = list(rows)
    if limit and len(rows) > limit:
        rows = rows[:limit] + [("Other", sum(value for _, value in rows[limit:]))]
    colour_list = colours or [COLOURS[index % len(COLOURS)] for index in range(len(rows))]
    return chart(title, rows, "doughnut", colours=colour_list)


def breakdown(title, rows):
    pairs = [(row[0] or "Unspecified", row[1]) for row in rows]
    colours = [COLOURS[index % len(COLOURS)] for index in range(len(pairs))]
    return (donut(f"{title} share", pairs, limit=7),
            chart(title, pairs, "horizontal", colours=colours))


def rating_context(analytics):
    personal = case((Item.personal_rating.between(0, 5), Item.personal_rating * 2.0))
    rows = analytics.rows(analytics.query(
        Title.title, Title.media_type, func.min(Item.id).label("id"),
        func.max(func.coalesce(Item.cover_id, Title.cover_id)).label("cover"),
        func.avg(personal).label("personal"), (COMMUNITY * 2).label("community"),
    ).group_by(Title.id).order_by(Title.title, Title.id))
    own = [row.personal for row in rows if row.personal is not None]
    community = [row.community for row in rows if row.community is not None]
    paired = [row for row in rows if row.personal is not None and row.community is not None]
    deltas = [row.personal - row.community for row in paired]
    bucket_values = [Counter(round(value) for value in values) for values in (own, community)]
    distribution = dict(title="Rating distribution", kind="bar", labels=list(range(11)),
                        series=[dict(label=label, colour=COLOURS[index],
                                     data=[counts[bucket] for bucket in range(11)])
                                for index, (label, counts) in enumerate(zip(("Personal", "Community"), bucket_values))])
    points = Counter((round(row.community, 2), round(row.personal, 2)) for row in paired)
    agreement = dict(title="Personal and community agreement", kind="scatter",
                     labels=[f"{x:.2f} / {y:.2f}" for x, y in points],
                     series=[dict(label="Titles", colour=COLOURS[1],
                                  data=[dict(x=x, y=y, count=count) for (x, y), count in points.items()])])
    coverage = []
    for key, name in MEDIA.items():
        subset = [row for row in rows if row.media_type == key]
        coverage.append((name, len(subset), sum(row.personal is not None for row in subset),
                         sum(row.community is not None for row in subset)))
    return dict(total=len(rows), own=own, community=community, paired=paired, coverage=coverage,
                avg_own=mean(own) if own else None, avg_community=mean(community) if community else None,
                signed=mean(deltas) if deltas else None, absolute=mean(map(abs, deltas)) if deltas else None,
                distribution=distribution, agreement=agreement,
                comparisons=[
                    ("Closest agreement", sorted(paired, key=lambda row: abs(row.personal-row.community))[:5]),
                    ("You rated higher", sorted((row for row in paired if row.personal > row.community),
                                                 key=lambda row: row.community-row.personal)[:5]),
                    ("You rated lower", sorted((row for row in paired if row.personal < row.community),
                                                key=lambda row: row.personal-row.community)[:5]),
                ])


@bp.get("/analytics/stats")
def analytics_stats():
    tab = request.args.get("tab", "overview")
    if tab not in TABS:
        abort(404)
    scope = Scope(count="titles")
    analytics = Analytics(scope)
    context = dict(tab=tab, tabs=TABS, scope=scope, media_names=MEDIA, ratio=ratio,
                   size=storage_size, duration=minutes_display)
    if tab == "overview":
        overview = analytics.overview()
        media = [(MEDIA[key], value) for key, value in overview["media"].items()]
        styles = analytics.title_styles()
        context.update(overview=overview, charts=[
            donut("Collection composition", media, [PALETTE[key] for key in overview["media"]]),
            donut("Physical and digital", styles),
            *breakdown("Gaming platforms", analytics.platform_counts()),
            *breakdown("Media formats", analytics.format_counts()),
        ])
    elif tab == "catalogue":
        release, growth = analytics.release(), analytics.growth()
        context.update(release=release, growth=growth, charts=[
            dict(title="Release year: entries and unique titles", kind="bar",
                 labels=[str(row[0]) for row in release["years"]],
                 series=[dict(label=label, colour=colour, data=[row[index] for row in release["years"]])
                         for index, label, colour in [(1, "Entries", COLOURS[1]), (2, "Unique titles", COLOURS[0])]]),
            stacked("Release years by media type", release["media"]),
            chart("Release decades", sorted(release["decades"])),
            *growth_charts(growth),
        ])
    elif tab == "media":
        overview = analytics.overview()
        movies, television = analytics.runtimes()
        genres = analytics.genres(limit=None)
        media_charts = [donut("Combined genre share", genres, limit=8)] + [
            chart(f"{name} by genre", analytics.genres(key), "horizontal", colours=PALETTE[key])
            for key, name in MEDIA.items()]
        fields = {"country": (MovieDetails.country, MovieDetails),
                  "network": (TVDetails.production, TVDetails), "series_status": (TVDetails.status, TVDetails)}
        used_art = set()
        categories = {key: [] for key in MEDIA}
        for rank, (label, kinds, criterion) in MEDIA_RANKINGS.items():
            if rank == "runtime":
                continue
            for key in kinds:
                rows = (analytics.details_grouped(*fields[rank], limit=5, kind=key) if rank in fields
                        else analytics.credits(rank, key))
                if not rows:
                    continue
                art = showcase(analytics, (Title.media_type == key) & criterion(rows[0][0]), used=used_art)
                links = [(name, count, url_for("main.collection", status="owned", kind=key,
                                               ranking=rank, match=name)) for name, count in rows]
                categories[key].append((label, links, art))
        runtime_ranks = []
        for name, low in (("Longest movies", False), ("Shortest movies", True)):
            rows = analytics.ranking("movie", "runtime", low=low)
            cover = next((row.cover for row in rows if row.cover and row.cover not in used_art), None)
            if cover:
                used_art.add(cover)
            runtime_ranks.append((name, rows, cover))
        context.update(overview=overview, movies=movies, television=television,
                       charts=media_charts, categories=categories,
                       measured=project(analytics.owned_video(), unique=True),
                       runtime_ranks=runtime_ranks)
    elif tab == "ratings":
        context.update(rating_context(analytics))
    elif tab == "storage":
        assumptions = Assumptions.parse(request.args)
        projection = project(analytics.owned_video(), assumptions, unique=True)
        formats = projection["formats"]
        assumed = projection["assumed_by_format"]
        projection_chart = dict(title="Estimated space by format", kind="horizontal", stacked=True,
                                labels=[name for name, _ in formats], units="bytes",
                                series=[
                                    dict(label="Known metadata", colour=COLOURS[1],
                                         data=[total - assumed.get(name, 0) for name, total in formats]),
                                    dict(label="Assumed metadata", colour=COLOURS[2],
                                         data=[assumed.get(name, 0) for name, _ in formats]),
                                ])
        context.update(assumptions=assumptions, profiles=PROFILES, projection=projection,
                       storage_args=url_args(PROJECTION_KEYS), projection_chart=projection_chart)
    else:
        health = analytics.health()
        fields = {row[0]: row for row in health}
        context.update(health=health, fields=fields,
                       maintenance=sum(applicable - present for key, _, present, applicable, _ in health
                                       if key not in ("personal", "purchase")))
    return render_template("analytics_stats.html", **context)


@bp.get("/analytics/health/<field>")
def analytics_health(field):
    if field not in HEALTH:
        abort(404)
    from math import ceil

    analytics = Analytics()
    label, scope, condition = HEALTH[field]
    criteria = (analytics.applicable(scope), func.coalesce(condition, False).is_(False))
    total = analytics.rows(analytics.query(func.count(Item.id)).outerjoin(TVDetails).where(*criteria))[0][0]
    pages = max(1, ceil(total / 24))
    page = min(pages, max(1, request.args.get("page", 1, type=int)))
    tab = request.args.get("tab", "health")
    if tab not in ("health", "media", "ratings"):
        tab = "health"
    query = analytics.query(Item.id, Title.title, Title.media_type, Platform.name.label("platform"),
                            Format.name.label("format"),
                            func.coalesce(Item.cover_id, Title.cover_id).label("cover"))
    missing = analytics.rows(query.outerjoin(TVDetails).outerjoin(Platform).outerjoin(Format)
                             .where(*criteria).order_by(Title.title, Item.id).offset((page-1)*24).limit(24))
    return render_template("analytics_health.html", label=label, missing=missing,
                           field=field, tab=tab, page=page, pages=pages, total=total)


@bp.get("/analytics/storage")
def analytics_storage():
    snapshot = current_app.extensions["storage_analysis"].snapshot()
    if snapshot["result"]:
        result = snapshot["result"]
        snapshot["result"] = result | {
            "total_display": storage_size(result["total"]),
            "rows": [row | {"display": storage_size(row["bytes"])} for row in result["rows"]],
        }
    return snapshot


@bp.post("/analytics/storage/refresh")
def analytics_storage_refresh():
    current_app.extensions["storage_analysis"].snapshot(refresh=True)
    return redirect(url_for("main.analytics_stats", tab="storage", **url_args(PROJECTION_KEYS), _anchor="actual-storage"))


@bp.get("/analytics/fun")
@locked
def analytics_fun():
    return render_template("analytics_fun.html", **fun_dashboard(
        request.args.get("variation", 0, type=int), persist=True, explore=request.args.get("badges") == "all"))


def title_panel_row(row):
    return dict(id=row.id, title=row.title, media=MEDIA[row.media_type], year=row.year,
                cover=url_for("main.artwork", asset_id=row.cover) if row.cover else None,
                url=url_for("main.item", item_id=row.id))


@bp.get("/analytics/year")
def analytics_year():
    year = request.args.get("year", type=int)
    media = request.args.get("media", "all")
    if year is None or not 1 <= year <= 9999 or media not in ("all", *MEDIA):
        abort(400)
    analytics = Analytics()
    query = analytics.query(Title.title, Title.media_type, RELEASE_YEAR.label("year"),
                            func.min(Item.id).label("id"),
                            func.max(func.coalesce(Item.cover_id, Title.cover_id)).label("cover"))
    query = query.where(RELEASE_YEAR == year).group_by(Title.id)
    if media == "all":
        samples = [iter(analytics.rows(query.where(Title.media_type == kind).order_by(func.random()).limit(8)))
                   for kind in MEDIA]
        rows = [title for batch in zip_longest(*samples) for title in batch if title is not None][:8]
    else:
        rows = analytics.rows(query.where(Title.media_type == media).order_by(func.random()).limit(8))
    used = {asset for asset in request.args.getlist("used", type=int)[:60] if 0 < asset < 2**63}
    art = showcase(analytics, RELEASE_YEAR == year, used=used)
    return dict(items=[title_panel_row(row) for row in rows],
                backdrop=url_for("main.artwork", asset_id=art[0].backdrop or art[0].cover) if art else None)


@bp.get("/analytics/pick")
def analytics_pick():
    excluded = tuple(value for value in request.args.getlist("exclude", type=int)[:8] if value > 0)
    item = Analytics().random_pick(request.args.get("media", "all"), request.args.get("pending") == "yes", excluded)
    if item is None:
        return {"item": None}
    return {"item": title_panel_row(item) | dict(progress=item.progress, progress_percent=item.progress_percent, description=item.description,
                platform=item.platform, runtime=item.runtime,
                backdrop=url_for("main.artwork", asset_id=item.backdrop or item.cover) if item.backdrop or item.cover else None, genres=sorted(genre.name for genre in item.Title.genres),
                personal=item.personal, community=item.community)}
