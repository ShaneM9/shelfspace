import csv
import io
import json
from collections import OrderedDict, defaultdict
from functools import wraps
from string import ascii_uppercase

from flask import (Blueprint, abort, current_app, flash, redirect, render_template, request,
                   send_file, send_from_directory, url_for)
from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import selectinload

from . import preferences
from .catalogue import (COMMON, OWNERSHIP, SORTS, apply_metadata, apply_ownership,
                        detail_fields, eager_items, existing_title, extra_values, field_values, order_items,
                        scalar, title_match, title_sort_key)
from .config import CATEGORY_LABELS, COLLECTIONS, FAVOURITES, TYPES
from .images import cleanup, set_cover, store
from .progress import ACTIVE, COMPLETED, DATES, STATUS_OPTIONS, progress_value, save_progress
from .models import (Artwork, Category, CustomList, Format, Genre, Item, Membership, Platform, Title, db, item_categories, now)

bp = Blueprint("main", __name__)
bp.add_app_template_filter(progress_value)
PAGE_SIZE = 48
ALPHABET = ("#", *ascii_uppercase)


def locked(function):
    @wraps(function)
    def transaction(*args, **kwargs):
        with current_app.extensions["storage_lock"]:
            try:
                return function(*args, **kwargs)
            finally:
                db.session.rollback()
    return transaction


def get(model, identifier):
    return db.get_or_404(model, identifier)


def all_rows(model, *order):
    return db.session.scalars(select(model).order_by(*order)).all()


def visible_choices(model, *order):
    return db.session.scalars(select(model).where(model.visible.is_(True)).order_by(*order)).all()


def visible_items(query):
    return query.where(
        (Item.platform_id.is_(None) | Item.platform.has(Platform.visible.is_(True))),
        (Item.format_id.is_(None) | Item.format.has(Format.visible.is_(True))),
    )


def catalogue_url(kind, status):
    return url_for("main.collection", kind=kind, status=status)


@bp.app_template_global()
def library_url(item):
    if item.title.media_type == "game" and item.ownership_status == "owned":
        if item.platform and not item.platform.visible:
            return url_for("main.landing", kind="game")
        return url_for("main.console_library", console_id=item.platform_id or 0)
    return catalogue_url(item.title.media_type, item.ownership_status)


def item_url(item):
    return url_for("main.item", item_id=item.id)


def form_context(item=None, kind="game", status="owned"):
    return dict(item=item, kind=kind, status=status, platforms=visible_choices(Platform, Platform.position, Platform.name),
                formats=visible_choices(Format, Format.name), ownership_fields=OWNERSHIP, common=COMMON,
                detail_fields=detail_fields(kind), progress_options=STATUS_OPTIONS[kind],
                progress_dates=DATES | {"progress_last_on": "Last listened on" if kind == "music" else
                                        "Last played on" if kind == "game" else "Last watched on"},
                metadata=field_values(item.title) if item else {},
                lists=all_rows(CustomList, CustomList.position, CustomList.name) if item else [])


@bp.get("/health")
def health():
    if current_app.config.get("SERVER_POLICY"):
        root = current_app.config["DATA_DIR"]
        ready = (not current_app.extensions.get("production_stopping")
                 and not current_app.extensions["profile_access"].recovery_needed
                 and (root / "shelfspace.sqlite3").is_file()
                 and (root / "security.sqlite3").is_file())
        return {"status": "ok" if ready else "unavailable"}, 200 if ready else 503
    return {"status": "ok", "application": current_app.config["EDITION_PROFILE"].name, "instance": current_app.config.get("INSTANCE")}


@bp.post("/exit")
def exit_app():
    if current_app.config["EDITION_PROFILE"].capabilities.desktop_lifecycle != "available":
        abort(404)
    callback = current_app.config.get("SHUTDOWN")
    if not callback:
        flash("Exit is available from the desktop launcher.", "error")
        return redirect(url_for("main.home"))
    callback()
    return render_template("message.html", heading="Shelfspace is closing", message="You can close this browser tab.")


def list_cards(query):
    count = select(func.count()).select_from(Membership).where(Membership.list_id == CustomList.id)
    return db.session.execute(query.add_columns(count.scalar_subquery())).all()


@bp.get("/")
@bp.get("/home")
def home():
    if request.path == "/":
        startup = preferences()["startup"]
        if startup in COLLECTIONS:
            return redirect(url_for("main.landing", kind=startup))
        if startup in {"wishlist", "lists"}:
            return redirect(url_for(f"main.{startup}"))
    totals = dict(db.session.execute(visible_items(select(Title.media_type, func.count(Item.id)).join(Item))
                                    .where(Item.ownership_status == "owned").group_by(Title.media_type)).all())
    wishlist_count = db.session.scalar(visible_items(select(func.count(Item.id))).where(Item.ownership_status == "wishlist"))
    owned = visible_items(eager_items()).where(Item.ownership_status == "owned")
    recent = db.session.scalars(owned.order_by(Item.added_at.desc(), Item.id.desc()).limit(12)).all()
    blades = media_blades(("game", "tv", "movie", "sports", "music"), "owned", totals, landing=True)
    in_progress = db.session.scalars(owned.where(Item.progress.in_(ACTIVE))
        .order_by(Item.progress_updated_at.desc().nulls_last(), Item.added_at.desc(), Item.id.desc()).limit(12)).all()
    sample_lists = list_cards(select(CustomList).order_by(
        CustomList.updated_at.desc(), CustomList.id.desc()).limit(7))
    return render_template("home.html", blades=blades, recent=recent, in_progress=in_progress,
                           wishlist_count=wishlist_count, sample_lists=sample_lists, **discovery(extra=recent + in_progress))


@bp.get("/<any(sports,music):feature>")
def collection_shortcut(feature):
    return landing(feature)


def discovery(kind=None, extra=()):
    from .jellyfin import presentation
    """Count distinct visible titles, so duplicate editions do not skew the genre picker."""
    from .analytics import title_backdrop

    scope = [Item.ownership_status == "owned"]
    if kind:
        scope.append(Title.media_type == kind)
    owned = visible_items(select(Item.id).join(Title)).where(*scope)
    picked = db.session.scalar(owned.order_by(func.random()).limit(1))
    recommendation = db.session.get(Item, picked) if picked else None
    categories = category_tiles(owned, recommendation, title_backdrop())
    tracking_only = kind == "game" or kind in CATEGORY_LABELS
    position = Item.watch_position_seconds
    duration = Item.watch_duration_seconds
    timed = (position > 0) & (position < duration)
    eligible = Item.progress.in_(ACTIVE)
    if not tracking_only:
        scope.append(Title.media_type.in_(("movie", "tv", "sports")))
        eligible |= timed
    progress = case((timed, 100 * position / duration), else_=50)
    if kind in CATEGORY_LABELS:
        progress = func.coalesce(Item.progress_percent, 50)
    elif kind == "game":
        progress = literal(50)
    art = func.coalesce(title_backdrop(), Item.cover_id, Title.cover_id)
    watching = db.session.execute(visible_items(select(Item.id, Title.title, art.label("art"),
        progress.label("percent"))
        .join(Title)).where(*scope, eligible)
        .order_by(func.coalesce(Item.progress_updated_at, Item.updated_at).desc(), Item.id.desc()).limit(12)).all()
    return dict(recommendation=recommendation, categories=categories, watching=watching, discover_kind=kind,
                **presentation([*extra, *watching, *([recommendation] if recommendation else [])]))


def category_tiles(owned, recommendation, backdrop):
    from .presentation import distinct_art

    total = func.count(func.distinct(Title.id))
    grouped = owned.join(Title.genres)
    genres = db.session.execute(grouped.with_only_columns(Genre.id, Genre.name, total.label("total"))
        .group_by(Genre.id).order_by(total.desc(), Genre.name).limit(8)).all()
    if not genres:
        return []
    candidates = defaultdict(list)
    cover = func.coalesce(Item.cover_id, Title.cover_id)
    rows = grouped.with_only_columns(Genre.id, backdrop, cover).where(Genre.id.in_([g.id for g in genres]))
    # Bound the poster candidates sent to Python even for very large genres.
    ranked = rows.add_columns(func.row_number().over(
        partition_by=Genre.id, order_by=(Item.favourite.desc(), Item.id.desc())).label("rank")
    ).where(cover.is_not(None) | backdrop.is_not(None)).subquery()
    for genre, wide, poster, _ in db.session.execute(select(ranked).where(ranked.c.rank <= 24).order_by(ranked.c.rank)):
        if wide or poster:
            candidates[genre].append((wide or poster, poster))
    used = set()
    if recommendation:
        used.update(link.asset_id for link in recommendation.title.gallery if link.asset.role == "backdrop")
        if recommendation.front:
            used.add(recommendation.front.id)
    art = distinct_art(candidates, used)
    return [dict(g._mapping, art=art.get(g.id)) for g in genres]


@bp.get("/browse/<any(movie,tv,game,sports,music):kind>")
def landing(kind):
    mode = preferences()["blade_artwork"]
    counts = visible_items(select(Item.platform_id, func.count(Item.id)).join(Title)).where(
        Title.media_type == kind, Item.ownership_status == "owned")
    if kind == "game":
        totals = dict(db.session.execute(counts.group_by(Item.platform_id)).all())
        covers = blade_covers("owned", mode, Item.platform_id, kind)
        platforms = [(p.id, p.name) for p in visible_choices(Platform, Platform.position, Platform.name)]
        platforms.append((None, "Unspecified"))
        blades = [(kind, name, totals[key], url_for("main.console_library", console_id=key or 0), covers[key])
                  for key, name in platforms if key in totals]
    elif kind in CATEGORY_LABELS:
        key = item_categories.c.category_id
        totals = dict(db.session.execute(counts.outerjoin(item_categories, item_categories.c.item_id == Item.id)
                                         .with_only_columns(key, func.count(Item.id)).group_by(key)).all())
        covers = blade_covers("owned", mode, key, kind)
        groups = [(row.id, row.name) for row in categories.category_choices(kind)]
        if None in totals:
            groups.append((None, "Uncategorised"))
        blades = [(kind, name, totals.get(identifier, 0),
                   url_for("main.category_library", kind=kind, category_id=identifier or 0), covers[identifier])
                  for identifier, name in groups]
    else:
        total = db.session.scalar(counts.with_only_columns(func.count(Item.id)))
        blades = media_blades((kind,), "owned", {kind: total}, mode)
    return render_template("landing.html", kind=kind, blades=blades, **discovery(kind))


@bp.get("/collection/owned/game/console/<int:console_id>")
def console_library(console_id):
    return display_shelf("owned", "game", console_id=console_id)


@bp.get("/collection/owned/<any(sports,music):kind>/category/<int:category_id>")
def category_library(kind, category_id):
    return display_shelf("owned", kind, category_id=category_id)


def blade_covers(status, mode, group, kind=None):
    """Rank copies once per tile, then return at most 18 candidates per tile."""
    covers = defaultdict(list)
    if mode == "minimal":
        return covers
    cover = func.coalesce(
        case((Item.cover_id.is_not(None), func.coalesce(Item.thumbnail_id, Item.cover_id))),
        Title.thumbnail_id, Title.cover_id,
    )
    query = visible_items(select(group.label("tile"), Item.title_id, cover.label("asset"), func.row_number().over(
        partition_by=(group, Item.title_id), order_by=(Item.favourite.desc(), Item.added_at.desc(), Item.id.desc())
    ).label("copy_rank"), Item.favourite.label("favourite"), Item.personal_rating.label("personal"),
        (Title.community_rating / func.nullif(Title.community_rating_scale, 0)).label("community"),
        Item.added_at.label("added")).join(Title)).where(Item.ownership_status == status, cover.is_not(None))
    if kind:
        query = query.where(Title.media_type == kind)
    if kind in CATEGORY_LABELS:
        query = query.outerjoin(item_categories, item_categories.c.item_id == Item.id)
    copies = query.subquery().c
    rank = func.row_number().over(partition_by=copies.tile, order_by=(
        copies.favourite.desc(), copies.personal.desc().nulls_last(), copies.community.desc().nulls_last(),
        copies.added.desc(), copies.title_id))
    ranked = select(copies.tile, copies.asset, rank.label("rank")).where(copies.copy_rank == 1).subquery().c
    limit = 1 if mode == "static" else 18
    for key, asset in db.session.execute(select(ranked.tile, ranked.asset).where(
            ranked.rank <= limit).order_by(ranked.tile, ranked.rank)):
        if len(covers[key]) < 9 and asset not in covers[key]:
            covers[key].append(asset)
    return covers


def media_blades(kinds, status, totals, mode=None, landing=False):
    mode = mode or preferences()["blade_artwork"]
    covers = blade_covers(status, mode, Title.media_type, None if landing or len(kinds) > 1 else kinds[0])
    return [(kind, TYPES[kind], totals.get(kind, 0),
             url_for("main.landing", kind=kind) if landing else catalogue_url(kind, status), covers[kind])
            for kind in kinds]


@bp.get("/wishlist")
def wishlist():
    totals = dict(db.session.execute(visible_items(select(Title.media_type, func.count(Item.id)).join(Item))
                                     .where(Item.ownership_status == "wishlist").group_by(Title.media_type)).all())
    return render_template("wishlist.html", blades=media_blades(tuple(COLLECTIONS), "wishlist", totals))


@bp.get("/collection/<status>/<kind>")
def collection(status, kind):
    if status not in {"owned", "wishlist"} or (kind not in TYPES and (status, kind) not in {("owned", "progress"), ("owned", "all")}):
        abort(404)
    return display_shelf(status, kind)


def display_shelf(status=None, kind=None, custom_list=None, favourites_kind=None, console_id=None, category_id=None):
    prefs = preferences()
    query = visible_items(eager_items().join(Title).outerjoin(Platform).outerjoin(Format))
    category_name = None
    if category_id is not None:
        category_name = categories.category_for(kind, category_id).name if category_id else "Uncategorised"
        if category_id:
            query = query.join(item_categories, item_categories.c.item_id == Item.id).where(
                item_categories.c.category_id == category_id)
        else:
            query = query.where(~Item.categories.any())
    console_name = None
    if console_id is not None:
        platform = get(Platform, console_id) if console_id else None
        if platform and not platform.visible:
            abort(404)
        console_name = platform.name if platform else "Unspecified"
        query = query.where(Item.platform_id == (console_id or None))
    if favourites_kind:
        query = query.where(Title.media_type == favourites_kind, Item.favourite.is_(True))
    elif custom_list:
        query = query.join(Membership).where(Membership.list_id == custom_list.id)
    else:
        query = query.where(Item.ownership_status == status)
        if kind == "progress":
            query = query.where(Item.progress.in_(ACTIVE))
        elif kind == "screen":
            query = query.where(Title.media_type.in_(("movie", "tv")))
        elif kind != "all":
            query = query.where(Title.media_type == kind)
    from .jellyfin import filter_shelf, presentation
    query = filter_shelf(query, request.args.get("digital"))
    from .analytics import MEDIA_RANKINGS

    ranking = request.args.get("ranking", "")
    match = request.args.get("match", "")[:512]
    ranking_label = None
    if status == "owned" and not custom_list and not favourites_kind and match and ranking in MEDIA_RANKINGS:
        label, kinds, criterion = MEDIA_RANKINGS[ranking]
        if kind in kinds:
            value = request.args.get("match", type=int) if ranking == "runtime" else match
            query = query.where(criterion(value))
            ranking_label = label
    search = request.args.get("q", "").strip()[:160]
    if search:
        query = query.where(title_match(search))
    letter = selected_letter()
    query = filter_initial(query, letter, title_sort_key(prefs["ignore_title_article"]))
    for name, column in (("platform", Item.platform_id), ("format", Item.format_id), ("year", Title.release_year)):
        if console_id is not None and name == "platform":
            continue
        value = request.args.get(name, type=int)
        if value:
            query = query.where(column == value)
    if request.args.get("favourite") == "yes":
        query = query.where(Item.favourite.is_(True))
    genre_id = request.args.get("genre", type=int)
    if genre_id:
        query = query.where(Title.genres.any(Genre.id == genre_id))
    status_options = STATUS_OPTIONS.get(favourites_kind or kind) or tuple(dict.fromkeys(
        option for key, options in STATUS_OPTIONS.items() if kind != "screen" or key in ("tv", "movie") for option in options))
    consumption = request.args.get("consumption", "") if status != "wishlist" else ""
    if consumption in ("active", "In Progress") or (
        (favourites_kind or kind) in CATEGORY_LABELS and consumption in ACTIVE and consumption in status_options
    ):
        query = query.where(Item.progress.in_(ACTIVE))
    elif consumption == "unknown":
        query = query.where(Item.progress.is_(None) | (Item.progress == ""))
    elif consumption in COMPLETED and kind == "tv":
        query = query.where(Item.progress.in_(("Watched", "Up to date", "Completed")))
    elif consumption in status_options:
        query = query.where(Item.progress == consumption)
    sort = request.args.get("sort", "custom" if custom_list else "progress" if kind == "progress" else prefs["sort"])
    if status == "wishlist" and sort in {"progress", "completed", "started"}:
        sort = "title"
    if custom_list and sort == "custom":
        query = query.order_by(Membership.position, Item.id)
    grouped_platform = kind == "game" and not custom_list and console_id is None
    grouped_format = kind in {"screen", "tv", "movie", "sports", "music"} and request.args.get("group") == "format"
    if grouped_platform:
        query = query.order_by(Platform.position.asc().nulls_last(), Platform.name)
    if grouped_format:
        query = query.order_by(Format.name.asc().nulls_last())
    query = order_items(query, sort, prefs["ignore_title_article"])
    offset = max(0, request.args.get("offset", 0, type=int))
    fragment = request.args.get("fragment") == "1"
    limit = (max(PAGE_SIZE, min(480, request.args.get("limit", PAGE_SIZE, type=int)))
             if fragment else PAGE_SIZE)
    if not fragment and "offset" not in request.args:
        offset = max(0, min(1_000_000, (request.args.get("page", 1, type=int) - 1) * PAGE_SIZE))
    offset = min(offset, 1_000_000)
    raw = query.with_only_columns(Item.id).order_by(None)
    total = db.session.scalar(select(func.count()).select_from(raw.subquery()))
    if offset >= total and not fragment:
        offset = max(0, ((total - 1) // PAGE_SIZE) * PAGE_SIZE)
    items = db.session.scalars(query.offset(offset).limit(limit)).all()
    grouped = OrderedDict()
    for item in items:
        key = item.platform if grouped_platform else item.format if grouped_format else None
        grouped.setdefault(key, []).append(item)
    if grouped_platform and not prefs["hide_empty"] and not offset and not (
        search or letter or consumption or ranking_label or any(request.args.get(key) for key in
                                                               ("platform", "year", "format", "genre", "favourite"))
    ):
        nonempty = set(db.session.scalars(raw.with_only_columns(Item.platform_id).distinct()))
        for platform in visible_choices(Platform, Platform.position, Platform.name):
            if platform.id not in nonempty:
                grouped.setdefault(platform, [])
        grouped = OrderedDict(sorted(grouped.items(), key=lambda pair: (
            pair[0] is None, pair[0].position if pair[0] else 0, pair[0].name if pair[0] else "")))
    args = {key: value for key, value in request.args.items()
            if key not in ("fragment", "offset", "limit", "page", "per_page", "browse_ids")}

    def shelf_url(**changes):
        params = {key: value for key, value in (args | changes).items() if value is not None}
        return url_for(request.endpoint, **(params | request.view_args))

    next_offset = offset + len(items)
    return render_template("_shelf_batch.html" if fragment else "shelf.html", kind=kind, status=status,
                           **presentation(items), category_id=category_id, category_name=category_name, status_kind=favourites_kind or kind,
                           custom_list=custom_list, grouped=grouped, total=total, offset=offset,
                           next_offset=next_offset, more=next_offset < total,
                           grouped_platform=grouped_platform, grouped_format=grouped_format,
                           ranking_label=ranking_label, ranking=ranking, rank_match=match,
                           platforms=visible_choices(Platform, Platform.position, Platform.name),
                           formats=visible_choices(Format, Format.name),
                           genres=all_rows(Genre, Genre.name), genre_id=genre_id, sorts=SORTS, sort=sort, search=search,
                           status_options=status_options, consumption=consumption, shelf_url=shelf_url,
                           alphabet=ALPHABET, letter=letter, favourites_heading=FAVOURITES.get(favourites_kind),
                           view=request.args.get("view", prefs["view"]),
                           size=request.args.get("size", prefs["cover_size"]), console_name=console_name, console_id=console_id)


@bp.route("/item/new", methods=["GET", "POST"])
@locked
def add_item():
    kind = request.form.get("kind", request.args.get("kind", "game"))
    status = request.values.get("status", "owned")
    if kind not in COLLECTIONS or status not in {"owned", "wishlist"}:
        abort(400)
    if request.method == "GET":
        return render_template("item_form.html", choices=categories.category_choices(), **form_context(kind=kind, status=status))
    data = request.form
    try:
        name = scalar(data.get("title"), "text")
        year = scalar(data.get("release_year"), "number")
        selection = data.get("selection")
        payload = None
        if selection:
            from .metadata import fetch_selection
            payload = fetch_selection(selection, kind)
        if payload:
            title = payload["title"]
        else:
            if not name:
                raise ValueError("Enter a title.")
            if kind in CATEGORY_LABELS and data.get("release_date") and not year:
                year = scalar(data["release_date"], "date").year
            title = existing_title(kind, name, year)
            if title is None or data.get("separate_title"):
                title = Title(media_type=kind, title=name, local_label=name)
                db.session.add(title)
                manual = {"title": name, "release_year": year}
                if kind in CATEGORY_LABELS:
                    manual.update({field: data[field] for field in ("description", "release_date", "genres")
                                   if data.get(field)})
                apply_metadata(title, manual, manual=True)
                db.session.flush()
            elif kind in CATEGORY_LABELS and any(data.get(field) for field in ("description", "release_date", "genres")):
                # Existing copies share one title. Only fill missing values during Add.
                saved = field_values(title)
                incoming = {field: data[field] for field in ("description", "release_date", "genres")
                            if data.get(field) and not saved[field]}
                if incoming:
                    apply_metadata(title, incoming, manual=True)
        item = Item(title=title, ownership_status=status, acquired_at=now() if status == "owned" else None)
        apply_ownership(item, data)
        matching_copies = select(Item).where(
            Item.title_id == title.id, Item.ownership_status == status,
            Item.platform_id == (item.platform.id if item.platform else None),
            Item.format_id == (item.format.id if item.format else None), Item.edition == item.edition)
        if status == "wishlist" and kind == "tv":
            duplicate = any(copy.wish_season == item.wish_season for copy in db.session.scalars(matching_copies))
        else:
            duplicate = db.session.scalar(matching_copies.with_only_columns(Item.id).limit(1))
        if duplicate and not data.get("confirm_duplicate"):
            raise ValueError("A matching copy already exists. Enable Save a duplicate copy to continue.")
        categories.assign_categories(item, data)
        if payload and payload["new"]:
            from .metadata import apply_download
            total = payload["metadata"].get("seasons")
            if data.get("wish_season") and item.wish_season and total and int(item.television.selection) > int(total):
                raise ValueError("Choose a season within the show's season count.")
            title.local_label = scalar(data.get("local_title"), "text")
            apply_download(payload, refresh_art=not data.get("metadata_only"))
        upload = request.files.get("image")
        if kind in CATEGORY_LABELS and upload and upload.filename:
            set_cover(item, upload.stream, preferences())
        db.session.add(item)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return render_template("item_form.html", submitted=data, choices=categories.category_choices(),
                               **form_context(kind=kind, status=status)), 422
    flash("Item added.")
    return redirect(item_url(item))


@bp.get("/item/<int:item_id>")
def item(item_id):
    record = get(Item, item_id)
    return render_item(record)


def render_item(record):
    from .presentation import movie_flag
    from .jellyfin import detail, presentation
    from .seasons import series_cards, series_home

    kind = record.title.media_type
    if request.headers.get("X-Shelfspace-Dialog"):
        return render_template("item_preview.html", digital=detail(record), **presentation(), item=record, kind=kind, status=record.ownership_status,
                               info_id=series_home(record) if kind == "tv" else record.id,
                               progress_options=STATUS_OPTIONS[kind])
    return render_template("item.html", digital=detail(record), **presentation(), **form_context(record, kind, record.ownership_status),
                           flag=movie_flag(record.title) if kind == "movie" else None,
                           seasons=series_cards(record) if kind == "tv" else [])


@bp.post("/item/<int:item_id>/personal")
@locked
def item_personal(item_id):
    record = get(Item, item_id)
    try:
        rating = scalar(request.form.get("personal_rating"), "decimal")
        if rating is not None and not 0 <= rating <= 5:
            raise ValueError("Enter a personal rating between zero and five.")
        save_progress(record, request.form)
        if "personal_rating" in request.form:
            record.personal_rating = rating
        db.session.commit()
    except ValueError as exc:
        flash(str(exc), "error")
        return render_item(record), 422
    if request.accept_mimetypes.best == "application/json":
        return {"value": progress_value(record.progress)}
    flash("Personal details saved.")
    return redirect(item_url(record))


@bp.post("/item/<int:item_id>/favourite")
@locked
def favourite_item(item_id):
    item = get(Item, item_id)
    item.favourite = request.form.get("favourite") == "yes"
    db.session.commit()
    return redirect(item_url(item))


@bp.route("/item/<int:item_id>/edit", methods=["GET", "POST"])
@locked
def edit_item(item_id):
    record = get(Item, item_id)
    context = form_context(record, record.title.media_type, record.ownership_status)
    if record.title.media_type in CATEGORY_LABELS:
        context["choices"] = categories.category_choices(record.title.media_type)
    if request.method == "GET":
        return render_template("item_form.html", **context)
    try:
        apply_ownership(record, request.form)
        categories.assign_categories(record, request.form)
        if request.form.get("detach_title"):
            from .models import Override, ProviderField, TitleArtwork
            original = record.title
            clone = Title(media_type=original.media_type, title=original.title, local_label=original.local_label,
                          cover=original.cover, thumbnail=original.thumbnail)
            db.session.add(clone)
            apply_metadata(clone, field_values(original) | extra_values(original))
            clone.overrides = [Override(field=row.field, value=row.value) for row in original.overrides]
            clone.provider_fields = [ProviderField(field=row.field, expires_at=row.expires_at, provider=row.provider,
                                                    provider_id=row.provider_id, source_url=row.source_url)
                                     for row in original.provider_fields]
            clone.gallery = [TitleArtwork(asset=row.asset) for row in original.gallery]
            record.title = clone
        apply_metadata(record.title, request.form, manual=True)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return render_template("item_form.html", submitted=request.form, **context), 422
    flash("Item updated.")
    return redirect(item_url(record))


@bp.post("/item/<int:item_id>/artwork")
@locked
def item_artwork(item_id):
    record = get(Item, item_id)
    upload = request.files.get("image")
    try:
        if not upload or not upload.filename:
            raise ValueError("Choose an image to upload.")
        set_cover(record, upload.stream, preferences())
        db.session.commit()
        cleanup()
        flash("Cover updated.")
    except ValueError as exc:
        db.session.rollback()
        cleanup(scan_files=True)
        flash(str(exc), "error")
    return redirect(item_url(record))


@bp.route("/item/<int:item_id>/move", methods=["GET", "POST"])
@locked
def move_item(item_id):
    record = get(Item, item_id)
    target = "owned" if record.ownership_status == "wishlist" else "wishlist"
    if request.method == "GET":
        return render_template("move.html", target=target,
                               **form_context(record, record.title.media_type, record.ownership_status))
    try:
        apply_ownership(record, request.form)
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return redirect(url_for("main.move_item", item_id=item_id))
    record.ownership_status = target
    if target == "owned":
        record.acquired_at = now()
    db.session.commit()
    flash("Moved to collection." if target == "owned" else "Moved to wishlist.")
    return redirect(item_url(record))


@bp.post("/item/<int:item_id>/delete")
@locked
def delete_item(item_id):
    record = get(Item, item_id)
    title = record.title
    dest = library_url(record)
    db.session.delete(record)
    if not preferences()["keep_orphan_titles"]:
        db.session.flush()
        if db.session.scalar(select(Item.id).where(Item.title_id == title.id).limit(1)) is None:
            db.session.delete(title)
    db.session.commit()
    cleanup()
    flash("Item deleted.")
    return redirect(dest)


@bp.get("/art/<int:asset_id>")
def artwork(asset_id):
    asset = get(Artwork, asset_id)
    return send_from_directory(current_app.config["DATA_DIR"], asset.path, mimetype="image/webp",
                               max_age=86400)


def selected_letter():
    letter = request.args.get("letter", "").upper()
    return letter if letter in ALPHABET else ""


def filter_initial(query, letter, sort_title):
    if not letter:
        return query
    initial = func.upper(func.substr(sort_title, 1, 1))
    return query.where(~initial.in_(tuple(ascii_uppercase)) if letter == "#" else initial == letter)


@bp.get("/search")
def search():
    return render_template("search.html", initial=request.args.get("q", ""), alphabet=ALPHABET)


@bp.get("/api/search")
def search_api():
    term = request.args.get("q", "").strip()[:160]
    groups = {}
    sort_title = title_sort_key(preferences()["ignore_title_article"])
    letter = selected_letter()
    if term or letter:
        for label, kind, status in [("Games", "game", "owned"), ("Movies", "movie", "owned"),
                                     ("TV", "tv", "owned"), ("Sports", "sports", "owned"),
                                     ("Music", "music", "owned"), ("Wishlist", None, "wishlist")]:
            query = visible_items(eager_items().join(Title)).where(Item.ownership_status == status)
            query = filter_initial(query, letter, sort_title)
            if term:
                query = query.where(title_match(term))
            if kind:
                query = query.where(Title.media_type == kind)
            rows = db.session.scalars(query.order_by(sort_title, Item.id).limit(12)).all()
            if rows:
                groups[label] = [{"title": row.title.title, "url": item_url(row),
                                  "meta": row.platform.name if row.platform else row.format.name if row.format else TYPES[row.title.media_type],
                                  "image": url_for("main.artwork", asset_id=row.preview.id) if row.preview else None}
                                 for row in rows]
        found = db.session.scalars(select(CustomList).where(CustomList.name.icontains(term, autoescape=True))
                                   .order_by(CustomList.name).limit(12)).all() if term and not letter else []
        if found:
            groups["My Lists"] = [{"title": row.name, "url": url_for("main.list_view", list_id=row.id),
                                   "image": url_for("main.artwork", asset_id=row.cover_id) if row.cover_id else None}
                                  for row in found]
    return groups


@bp.get("/random")
def random_item():
    record = db.session.scalar(visible_items(select(Item)).where(Item.ownership_status == "owned")
                               .order_by(func.random()).limit(1))
    if record is None:
        flash("Add something to your collection first.", "error")
        return redirect(url_for("main.home"))
    return redirect(item_url(record))


def export_record(record):
    from .provider_info import PROVIDERS
    provenance = {}
    for row in record.title.provider_fields:
        info = PROVIDERS[row.provider]
        provenance[row.field] = {"provider": info.name, "provider_id": row.provider_id,
                                 "source": row.source_url or info.website, "license": info.license,
                                 "license_url": info.license_url, "modified": "Normalized by Shelfspace"}
    return {"id": record.id, "media_type": record.title.media_type,
            "ownership_status": record.ownership_status,
            "platform": record.platform.name if record.platform else None,
            "format": record.format.name if record.format else None,
            "categories": [{"id": c.id, "name": c.name, "position": c.position} for c in record.categories],
            "provider_links": [{"provider": m.provider, "id": m.provider_id, "type": m.source_kind}
                               for m in record.title.external],
            "lists": [member.custom_list.name for member in record.memberships],
            "metadata_attribution": provenance,
            "artwork_attribution": record.front.attribution if record.front else None,
            "external_identifiers": {row.provider: row.identifiers for row in record.title.external if row.identifiers},
            "progress": record.progress, "favourite": record.favourite,
            "owned_seasons": [{"number": row.number, "episode_count": row.episode_count, "progress": row.progress}
                              for row in record.seasons] if record.title.media_type == "tv" else [],
            **{field: getattr(record, field) for field in (*DATES, "progress_percent", "progress_updated_at",
                                                             "progress_source", "progress_notes")},
            **field_values(record.title),
            **{name: getattr(record, name) for name in OWNERSHIP}}


def export_response(rows, extension, filename):
    from flask import jsonify
    if extension == "json":
        response = jsonify(rows)
        response.headers["Content-Disposition"] = f'attachment; filename="{filename}.json"'
        return response
    if extension != "csv":
        abort(404)
    stream = io.StringIO()
    columns = sorted({key for row in rows for key in row})
    writer = csv.DictWriter(stream, columns)
    writer.writeheader()
    for row in rows:
        writer.writerow({key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list))
                         else "'" + value if isinstance(value, str) and value.lstrip()[:1] in ("=", "+", "-", "@")
                         else value for key, value in row.items()})
    return send_file(io.BytesIO(stream.getvalue().encode("utf-8-sig")), mimetype="text/csv",
                     as_attachment=True, download_name=f"{filename}.csv")


@bp.get("/export/<extension>")
def export(extension):
    titles = selectinload(Item.title)
    query = select(Item).options(
        titles.selectinload(Title.genres), titles.selectinload(Title.game), titles.selectinload(Title.movie),
        titles.selectinload(Title.tv), titles.selectinload(Title.cover), titles.selectinload(Title.external),
        titles.selectinload(Title.provider_fields), selectinload(Item.cover), selectinload(Item.categories),
        selectinload(Item.memberships).selectinload(Membership.custom_list), selectinload(Item.seasons),
        selectinload(Item.platform), selectinload(Item.format),
    )
    rows = [export_record(record) for record in db.session.scalars(query.order_by(Item.id))]
    return export_response(rows, extension, "shelfspace")


@bp.get("/item/<int:item_id>/download")
def download_item(item_id):
    return export_response([export_record(get(Item, item_id))], "json", f"shelfspace-item-{item_id}")


from . import analytics_routes, categories, lists, metadata, seasons, settings  # Register route groups on the blueprint.
