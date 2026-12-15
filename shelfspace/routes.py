import csv
import io
import json
from collections import OrderedDict
from functools import wraps
from string import ascii_uppercase

from flask import (Blueprint, abort, current_app, flash, redirect, render_template, request,
                   send_file, send_from_directory, url_for)
from sqlalchemy import case, func, select

from . import preferences
from .catalogue import (COMMON, DETAILS, OWNERSHIP, SORTS, apply_metadata, apply_ownership,
                        eager_items, existing_title, field_values, order_items, scalar, title_match, title_sort_key)
from .config import FAVOURITES, TYPES
from .images import cleanup, set_cover, store
from .progress import ACTIVE, DATES, STATUS_OPTIONS, save_progress
from .models import (Artwork, CustomList, Format, Genre, Item, Membership, Platform, Title, db, now)

bp = Blueprint("main", __name__)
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


def item_url(item):
    return url_for("main.item", item_id=item.id)


def form_context(item=None, kind="game", status="owned"):
    return dict(item=item, kind=kind, status=status, platforms=visible_choices(Platform, Platform.position, Platform.name),
                formats=visible_choices(Format, Format.name), ownership_fields=OWNERSHIP, common=COMMON,
                detail_fields=DETAILS[kind][1], progress_options=STATUS_OPTIONS[kind], progress_dates=DATES, metadata=field_values(item.title) if item else {},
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


@bp.get("/")
@bp.get("/home")
def home():
    if request.path == "/":
        startup = preferences()["startup"]
        if startup in TYPES:
            return redirect(catalogue_url(startup, "owned"))
        if startup in {"wishlist", "lists"}:
            return redirect(url_for(f"main.{startup}"))
    totals = dict(db.session.execute(visible_items(select(Title.media_type, func.count(Item.id)).join(Item))
                                    .where(Item.ownership_status == "owned").group_by(Title.media_type)).all())
    wishlist_count = db.session.scalar(visible_items(select(func.count(Item.id))).where(Item.ownership_status == "wishlist"))
    list_count = db.session.scalar(select(func.count(CustomList.id)))
    recent = db.session.scalars(visible_items(eager_items()).where(Item.ownership_status == "owned")
                                .order_by(Item.added_at.desc(), Item.id.desc()).limit(12)).all()
    artwork_mode = preferences()["blade_artwork"]
    blades = media_blades(("game", "tv", "movie"), "owned", totals, artwork_mode)
    list_art = [] if artwork_mode == "minimal" else db.session.scalars(
        select(CustomList.cover_id).where(CustomList.cover_id.is_not(None))
        .group_by(CustomList.cover_id).order_by(func.min(CustomList.position), func.min(CustomList.id))
        .limit(1 if artwork_mode == "static" else 9)
    ).all()
    blades.extend([
        ("lists", "My Lists", list_count, url_for("main.lists"), list_art),
        ("wish", "Wishlist", wishlist_count, url_for("main.wishlist"), blade_covers("wishlist", None, artwork_mode)),
    ])
    in_progress = db.session.scalars(visible_items(eager_items()).where(
        Item.ownership_status == "owned", Item.progress.in_(ACTIVE))
        .order_by(Item.progress_updated_at.desc().nulls_last(), Item.added_at.desc(), Item.id.desc()).limit(12)).all()
    return render_template("home.html", blades=blades, recent=recent, totals=totals, in_progress=in_progress,
                           wishlist_count=wishlist_count, list_count=list_count,
                           sample_lists=all_rows(CustomList, CustomList.position, CustomList.name)[:6])


def blade_covers(status, kind, mode):
    if mode == "minimal":
        return []
    cover = func.coalesce(
        case((Item.cover_id.is_not(None), func.coalesce(Item.thumbnail_id, Item.cover_id))),
        Title.thumbnail_id, Title.cover_id,
    )
    query = visible_items(select(Item.title_id, cover.label("asset"), func.row_number().over(
        partition_by=Item.title_id, order_by=(Item.favourite.desc(), Item.added_at.desc(), Item.id.desc())
    ).label("copy_rank"), Item.favourite.label("favourite"), Item.personal_rating.label("personal"),
        (Title.community_rating / func.nullif(Title.community_rating_scale, 0)).label("community"),
        Item.added_at.label("added")).join(Title)).where(Item.ownership_status == status, cover.is_not(None))
    if kind:
        query = query.where(Title.media_type == kind)
    candidates = query.subquery()
    ranked = db.session.scalars(select(candidates.c.asset).where(candidates.c.copy_rank == 1).order_by(
        candidates.c.favourite.desc(), candidates.c.personal.desc().nulls_last(),
        candidates.c.community.desc().nulls_last(), candidates.c.added.desc(), candidates.c.title_id).limit(18))
    return list(dict.fromkeys(ranked))[:1 if mode == "static" else 9]


def media_blades(kinds, status, totals, mode=None):
    mode = mode or preferences()["blade_artwork"]
    return [(kind, TYPES[kind], totals.get(kind, 0), catalogue_url(kind, status), blade_covers(status, kind, mode))
            for kind in kinds]


@bp.get("/wishlist")
def wishlist():
    totals = dict(db.session.execute(visible_items(select(Title.media_type, func.count(Item.id)).join(Item))
                                     .where(Item.ownership_status == "wishlist").group_by(Title.media_type)).all())
    return render_template("wishlist.html", blades=media_blades(("game", "movie", "tv"), "wishlist", totals))


@bp.get("/collection/<status>/<kind>")
def collection(status, kind):
    if status not in {"owned", "wishlist"} or (kind not in TYPES and (status, kind) != ("owned", "progress")):
        abort(404)
    return display_shelf(status, kind)


def display_shelf(status=None, kind=None, custom_list=None, favourites_kind=None):
    prefs = preferences()
    query = visible_items(eager_items().join(Title).outerjoin(Platform).outerjoin(Format))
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
        else:
            query = query.where(Title.media_type == kind)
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
        value = request.args.get(name, type=int)
        if value:
            query = query.where(column == value)
    if request.args.get("favourite") == "yes":
        query = query.where(Item.favourite.is_(True))
    genre_id = request.args.get("genre", type=int)
    if genre_id:
        query = query.where(Title.genres.any(Genre.id == genre_id))
    status_options = STATUS_OPTIONS.get(favourites_kind or kind) or tuple(dict.fromkeys(
        option for key, options in STATUS_OPTIONS.items() if kind != "screen" or key != "game" for option in options))
    consumption = request.args.get("consumption", "")
    if consumption == "active":
        query = query.where(Item.progress.in_(ACTIVE))
    elif consumption == "unknown":
        query = query.where(Item.progress.is_(None) | (Item.progress == ""))
    elif consumption in status_options:
        query = query.where(Item.progress == consumption)
    sort = request.args.get("sort", "custom" if custom_list else "progress" if kind == "progress" else prefs["sort"])
    if custom_list and sort == "custom":
        query = query.order_by(Membership.position, Item.id)
    grouped_platform = kind == "game" and not custom_list
    grouped_format = kind in {"screen", "tv", "movie"} and request.args.get("group") == "format"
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
                           custom_list=custom_list, grouped=grouped, total=total, offset=offset,
                           next_offset=next_offset, more=next_offset < total,
                           grouped_platform=grouped_platform, grouped_format=grouped_format,
                           ranking_label=ranking_label, ranking=ranking, rank_match=match,
                           platforms=visible_choices(Platform, Platform.position, Platform.name),
                           formats=visible_choices(Format, Format.name),
                           genres=all_rows(Genre, Genre.name), sorts=SORTS, sort=sort, search=search,
                           status_options=status_options, consumption=consumption, shelf_url=shelf_url,
                           alphabet=ALPHABET, letter=letter, favourites_heading=FAVOURITES.get(favourites_kind),
                           view=request.args.get("view", prefs["view"]),
                           size=request.args.get("size", prefs["cover_size"]))


@bp.route("/item/new", methods=["GET", "POST"])
@locked
def add_item():
    kind = request.values.get("kind", "game")
    status = request.values.get("status", "owned")
    if kind not in DETAILS or status not in {"owned", "wishlist"}:
        abort(400)
    if request.method == "GET":
        return render_template("item_form.html", **form_context(kind=kind, status=status))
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
            title = existing_title(kind, name, year)
            if title is None or data.get("separate_title"):
                title = Title(media_type=kind, title=name, local_label=name)
                db.session.add(title)
                apply_metadata(title, {"title": name, "release_year": year}, manual=True)
        item = Item(title=title, ownership_status=status, acquired_at=now() if status == "owned" else None)
        apply_ownership(item, data)
        duplicate = db.session.scalar(select(Item.id).where(
            Item.title_id == title.id, Item.ownership_status == status,
            Item.platform_id == (item.platform.id if item.platform else None),
            Item.format_id == (item.format.id if item.format else None), Item.edition == item.edition).limit(1))
        if duplicate and not data.get("confirm_duplicate"):
            raise ValueError("A matching copy already exists. Enable Save a duplicate copy to continue.")
        if payload and payload["new"]:
            from .metadata import apply_download
            title.local_label = scalar(data.get("local_title"), "text")
            apply_download(payload, refresh_art=not data.get("metadata_only"))
        db.session.add(item)
        db.session.commit()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return render_template("item_form.html", submitted=data, **form_context(kind=kind, status=status)), 422
    flash("Item added.")
    return redirect(item_url(item))


@bp.get("/item/<int:item_id>")
def item(item_id):
    record = get(Item, item_id)
    return render_template("item.html", **form_context(record, record.title.media_type, record.ownership_status))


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
        return render_template("item.html", **form_context(record, record.title.media_type,
                                                            record.ownership_status)), 422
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
    if request.method == "GET":
        return render_template("item_form.html", **context)
    try:
        apply_ownership(record, request.form)
        if request.form.get("detach_title"):
            from .models import Override, ProviderField, TitleArtwork
            original = record.title
            clone = Title(media_type=original.media_type, title=original.title, local_label=original.local_label,
                          cover=original.cover, thumbnail=original.thumbnail)
            db.session.add(clone)
            detail = getattr(original, original.media_type)
            extras = {field: getattr(detail, field) for field in ("platform_releases", "links", "season_info")
                      if hasattr(detail, field)}
            apply_metadata(clone, field_values(original) | extras)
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
    dest = catalogue_url(title.media_type, record.ownership_status)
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
                                     ("TV", "tv", "owned"), ("Wishlist", None, "wishlist")]:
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
            "lists": [member.custom_list.name for member in record.memberships],
            "metadata_attribution": provenance,
            "artwork_attribution": record.front.attribution if record.front else None,
            "external_identifiers": {row.provider: row.identifiers for row in record.title.external if row.identifiers},
            "progress": record.progress, "favourite": record.favourite,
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
    rows = [export_record(record) for record in db.session.scalars(eager_items().order_by(Item.id))]
    return export_response(rows, extension, "shelfspace")


@bp.get("/item/<int:item_id>/download")
def download_item(item_id):
    return export_response([export_record(get(Item, item_id))], "json", f"shelfspace-item-{item_id}")


from . import analytics_routes, lists, metadata, settings  # Register route groups on the blueprint.
