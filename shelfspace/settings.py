import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from tempfile import SpooledTemporaryFile
from zipfile import BadZipFile

from flask import (abort, current_app, flash, redirect, render_template, request, send_file, url_for)
from sqlalchemy import delete, exists, func, select

from . import preferences
from .backups import make_backup, restore
from .catalogue import SORTS, scalar
from .config import DEFAULTS, PLATFORMS, RATIOS, ROLES
from .images import cleanup, store
from .models import Artwork, Format, Item, Platform, Season, Setting, Title, TitleArtwork, Usage, db
from .providers import CREDENTIALS, ProviderError, credentials
from .provider_info import DEFAULT_ORDERS, PROVIDERS, ordered
from .libretro import PLATFORMS as LIBRETRO_PLATFORMS
from .routes import all_rows, bp, get, locked, visible_choices
from .season_artwork import IMAGE_HOSTS, artwork_plan, artwork_urls, download_pictures, missing_images

OPTIONS = {
    "progress_indicators": ("Shelf progress indicators", {"both": "Status and progress", "status": "Status only",
                                                           "bar": "Progress only", "hidden": "Hidden"}),
    "blade_artwork": ("Homepage blade artwork", {"collage": "Artwork collages", "static": "Single cover",
                                                "minimal": "Minimal"}),
    "startup": ("Default startup page", {"home": "Home", "game": "Games", "movie": "Movies", "tv": "TV",
                                         "sports": "Sports", "music": "Music",
                                        "wishlist": "Wishlist", "lists": "My Lists"}),
    "sort": ("Default sort order", SORTS),
    "view": ("Default view", {"shelf": "Shelf", "grid": "Compact grid"}),
    "cover_size": ("Cover size", {"small": "Small", "medium": "Medium", "large": "Large"}),
}
TOGGLES = {
    "ignore_title_article": "Ignore leading The when sorting titles",
    "confirm": "Confirm destructive actions", "motion": "Enable animations", "shelf_edges": "Show shelf edges",
    "labels": "Show title labels", "ratings": "Show personal ratings", "formats": "Show platform and format labels",
    "hide_empty": "Hide empty platforms", "list_ownership": "Show wishlist indicators in lists", "high_res": "Store high-resolution covers",
    "keep_orphan_titles": "Keep title metadata after deleting its final copy", "backdrops": "Download backdrops", "screenshots": "Download screenshots",
}


def set_pref(key, value):
    db.session.merge(Setting(key=key, value=value))


def sizes():
    root = current_app.config["DATA_DIR"]
    totals = {name: sum(path.stat().st_size for path in folder.iterdir() if path.is_file())
              for name, folder in ((role, root / directory) for role, directory in ROLES.items())}
    totals["database"] = sum(path.stat().st_size for path in root.glob("shelfspace.sqlite3*") if path.is_file())
    totals["temporary"] = sum(path.stat().st_size for path in (root / "temporary").iterdir() if path.is_file())
    totals["artwork"] = sum(totals[role] for role in ROLES)
    totals["assets"] = db.session.scalar(select(func.count(Artwork.id)))
    return totals


@bp.get("/settings")
def settings():
    from .jellyfin import overview
    status = {}
    service = current_app.extensions["providers"]
    catalogue = service.adapters["libretro"].status()
    for provider, info in PROVIDERS.items():
        try:
            if info.blocked:
                status[provider] = "Permission pending"
            elif info.credentials:
                status[provider] = "Configured" if all(credentials(provider).values()) else "Credentials required"
            elif provider == "libretro":
                status[provider] = "Available offline" if catalogue["count"] else "Platform download required"
            else:
                status[provider] = "Public API ? no credentials required"
        except ProviderError:
            status[provider] = "Credential store unavailable"
    return render_template("settings.html", jellyfin=overview(), platforms=all_rows(Platform, Platform.position, Platform.name),
                           formats=all_rows(Format, Format.name), options=OPTIONS, toggles=TOGGLES,
                           providers=PROVIDERS, usage={row.provider: row for row in all_rows(Usage)},
                           catalogue=catalogue, libretro_platforms=libretro_platform_choices(),
                           orders={kind: ordered(kind, preferences()) for kind in DEFAULT_ORDERS},
                           status=status, data_directory=current_app.config["DATA_DIR"], sizes=sizes(),
                           tv_art=artwork_plan(preferences()))


@bp.post("/settings/preferences")
@locked
def save_preferences():
    form = request.form
    try:
        for key, (_, options) in OPTIONS.items():
            if form.get(key) in options:
                set_pref(key, form[key])
        for key in TOGGLES:
            set_pref(key, key in form)
        for key, pattern in {"accent": r"#[0-9a-fA-F]{6}", "currency": r"[A-Z]{3}",
                             "language": r"[a-z]{2}(?:-[A-Z]{2})?"}.items():
            if not re.fullmatch(pattern, form.get(key, DEFAULTS[key])):
                raise ValueError(f"Check the {key} setting.")
            set_pref(key, form.get(key, DEFAULTS[key]))
        quality = form.get("image_quality", DEFAULTS["image_quality"], type=int)
        screenshots = form.get("screenshot_limit", DEFAULTS["screenshot_limit"], type=int)
        set_pref("image_quality", min(95, max(50, quality)))
        set_pref("screenshot_limit", min(10, max(0, screenshots)))
        db.session.commit()
        flash("Preferences saved.")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.settings", _anchor="preferences"))


@bp.post("/settings/provider/<provider>")
@locked
def provider_settings(provider):
    if provider not in PROVIDERS or PROVIDERS[provider].blocked:
        return redirect(url_for("main.settings"))
    app_service = current_app.extensions["providers"]
    action = request.form.get("action")
    manages_credentials = current_app.config["EDITION_PROFILE"].capabilities.browser_credential_management == "available"
    if not manages_credentials and provider in CREDENTIALS:
        if action == "remove" or any(field in request.form for field in CREDENTIALS[provider]):
            abort(403)
    try:
        if action == "remove" and provider in CREDENTIALS:
            credentials(provider, remove=True)
            set_pref(f"{provider}_enabled", False)
            db.session.commit()
            app_service.clear()
            flash("Credentials removed.")
        elif action == "test":
            app_service.adapters[provider].test()
            flash("Connection successful.")
        else:
            if provider in CREDENTIALS:
                if manages_credentials:
                    credentials(provider, form=request.form)
                if "enabled" in request.form and not all(credentials(provider).values()):
                    raise ProviderError("Save all required credentials before enabling this provider.")
            set_pref(f"{provider}_enabled", "enabled" in request.form)
            app_service.clear()
            db.session.commit()
            flash("Provider settings saved.")
        if provider == "igdb" and action != "test":
            app_service.adapters["igdb"].token = None
    except ProviderError as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.settings", _anchor="integrations"))


@bp.post("/settings/provider/<provider>/artwork")
@locked
def provider_artwork_settings(provider):
    if provider not in {"igdb", "tmdb"}:
        return redirect(url_for("main.settings", _anchor="integrations"))
    set_pref(f"{provider}_native_artwork", "native_artwork" in request.form)
    db.session.commit()
    flash("Artwork settings saved.")
    return redirect(url_for("main.settings", _anchor="integrations"))


@bp.post("/settings/provider-order")
@locked
def provider_order():
    for kind, providers in DEFAULT_ORDERS.items():
        ranked = sorted(providers, key=lambda provider: request.form.get(
            f"rank_{kind}_{provider}", providers.index(provider) + 1, type=int))
        set_pref(f"provider_order_{kind}", ranked)
    db.session.commit()
    flash("Provider preferences saved.")
    return redirect(url_for("main.settings", _anchor="integrations"))


def libretro_platform_choices():
    return [row.name for row in visible_choices(Platform, Platform.name) if row.name in LIBRETRO_PLATFORMS]


@bp.post("/settings/libretro-catalogue")
@locked
def libretro_catalogue():
    service = current_app.extensions["providers"]
    try:
        platform = request.form.get("platform", "")
        if platform not in libretro_platform_choices():
            raise ValueError("Select a visible Libretro platform.")
        service.adapters["libretro"].refresh(platform)
        service.clear()
        flash("Libretro catalogue is up to date.")
    except ValueError as exc:
        flash(str(exc) if isinstance(exc, ProviderError) else "The Libretro catalogue could not be read.", "error")
    return redirect(url_for("main.settings", _anchor="integrations"))


@bp.post("/settings/platform")
@bp.post("/settings/platform/<int:identifier>")
@locked
def platform_settings(identifier=None):
    form = request.form
    try:
        if form.get("action") == "reset":
            for idx, platform in enumerate(all_rows(Platform, Platform.id)):
                platform.visible = True
                platform.position = PLATFORMS.index(platform.name) if platform.name in PLATFORMS else len(PLATFORMS) + idx
                platform.ratio = RATIOS.get(platform.name, .73)
            set_pref("hide_empty", DEFAULTS["hide_empty"])
        else:
            record = get(Platform, identifier) if identifier else Platform()
            name = scalar(form.get("name"), "text")
            if not name or db.session.scalar(select(Platform.id).where(
                    func.lower(Platform.name) == name.lower(), Platform.id != (identifier or -1)).limit(1)):
                raise ValueError("Enter a unique platform name.")
            record.name = name
            record.visible = "visible" in form
            record.position = form.get("position", 0, type=int)
            record.ratio = min(2, max(.4, form.get("ratio", .73, type=float)))
            accent = form.get("accent", "")
            record.accent = accent if re.fullmatch(r"#[0-9a-fA-F]{6}", accent) else None
            igdb_id = form.get("igdb", type=int)
            record.mappings = {"igdb": igdb_id} if igdb_id and igdb_id > 0 else {}
            upload = request.files.get("image")
            if upload and upload.filename:
                record.logo = store(upload.stream, "logo", preferences())
            if form.get("remove_logo"):
                record.logo = None
            db.session.add(record)
        db.session.commit()
        cleanup()
        flash("Platform settings saved.")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.settings", _anchor="platforms"))


@bp.post("/settings/format")
@bp.post("/settings/format/<int:identifier>")
@locked
def format_settings(identifier=None):
    record = get(Format, identifier) if identifier else Format()
    name = request.form.get("name", "").strip()[:100]
    if not name or db.session.scalar(select(Format.id).where(
            func.lower(Format.name) == name.lower(), Format.id != (identifier or -1)).limit(1)):
        flash("Enter a unique format name.", "error")
    else:
        record.name = name
        record.visible = "visible" in request.form
        record.ratio = min(2, max(.4, request.form.get("ratio", .69, type=float)))
        db.session.add(record)
        db.session.commit()
        flash("Format saved.")
    return redirect(url_for("main.settings", _anchor="formats"))


@bp.post("/settings/season-artwork")
@locked
def offline_artwork():
    """Explicit, resumable download in season-sized transactions. Never accept URLs from the browser."""
    prefs = preferences()
    service = current_app.extensions["providers"]
    if request.form.get("action") == "plan":
        return artwork_plan(prefs)
    if request.form.get("action") != "save":
        abort(400)
    item_id = request.form.get("item", type=int)
    number = request.form.get("number", type=int)
    if item_id is None or number is None:
        abort(400)
    row = db.get_or_404(Season, (item_id, number))
    if row.provider not in IMAGE_HOSTS or row.provider not in service.available("tv", prefs):
        abort(409)
    adapter = service.adapter("tv", prefs, row.provider)
    result = download_pictures(row, adapter, prefs, missing_images(row, artwork_urls(row)))
    db.session.commit()
    return result


@bp.post("/settings/maintain")
@locked
def maintain():
    action = request.form.get("action")
    if request.form.get("confirm") != "yes":
        flash("Confirm the maintenance action first.", "error")
        return redirect(url_for("main.settings", _anchor="storage"))
    root = current_app.config["DATA_DIR"]
    if action == "temp":
        for path in (root / "temporary").iterdir():
            if path.is_file():
                path.unlink(missing_ok=True)
        current_app.extensions["providers"].clear()
    elif action == "screenshots":
        db.session.execute(delete(TitleArtwork).where(TitleArtwork.asset_id.in_(
            select(Artwork.id).where(Artwork.role == "screenshot"))))
        db.session.commit()
        cleanup()
    elif action == "orphans":
        titles = select(Title.id).where(~exists().where(Item.title_id == Title.id))
        db.session.execute(delete(Title).where(Title.id.in_(titles)))
        db.session.commit()
        cleanup(scan_files=True)
    elif action == "tmdb":
        from .models import External, ProviderField, now
        from .retention import expire
        moment = now()
        db.session.execute(db.update(Season).where(Season.provider == "tmdb").values(expires_at=moment))
        db.session.execute(db.update(ProviderField).where(ProviderField.provider == "tmdb").values(expires_at=moment))
        db.session.execute(db.update(External).where(External.provider == "tmdb").values(expires_at=moment))
        db.session.execute(db.update(Artwork).where(Artwork.source == "tmdb").values(expires_at=moment))
        db.session.commit()
        expire()
        current_app.extensions["providers"].clear()
    elif action == "thumbnails":
        prefs = preferences()
        for model in (Title, Item):
            for target in db.session.scalars(select(model).where(model.cover_id.is_not(None))):
                if target.cover and (root / target.cover.path).is_file():
                    with (root / target.cover.path).open("rb") as stream:
                        cover = target.cover
                        target.thumbnail = store(stream, "thumbnail", prefs, cover.source, cover.source_url,
                                                 inherited_expiry=cover.expires_at, attribution=cover.attribution)
        db.session.commit()
        cleanup()
    flash("Maintenance complete.")
    return redirect(url_for("main.settings", _anchor="storage"))


@bp.post("/settings/backup")
@locked
def backup():
    root = current_app.config["DATA_DIR"]
    archive = SpooledTemporaryFile(max_size=8 * 1024 ** 2, dir=root / "temporary")
    try:
        make_backup(archive)
        size = archive.tell()
        archive.seek(0)
    except (OSError, ValueError, sqlite3.Error) as exc:
        archive.close()
        flash(f"Backup could not be created. {exc}", "error")
        return redirect(url_for("main.settings", _anchor="backup"))
    response = send_file(archive, mimetype="application/zip", as_attachment=True,
                         download_name=f"shelfspace-{datetime.now():%Y-%m-%d}.zip")
    response.content_length = size
    return response


@bp.post("/settings/restore")
@locked
def restore_backup():
    upload = request.files.get("backup")
    if not upload or not upload.filename or request.form.get("confirm") != "yes":
        flash("Choose a backup and confirm the restore.", "error")
        return redirect(url_for("main.settings", _anchor="backup"))
    root = current_app.config["DATA_DIR"]
    pre_restore = root / "backups" / f"pre-restore-{time.time_ns()}.zip"
    try:
        from .jellyfin import config, retire
        previous = config()
        restore(upload.stream, pre_restore)
        retire(previous)
        from .retention import expire
        expire()
        current_app.extensions["providers"].clear()
        flash(f"Backup restored. Previous data is in {pre_restore.name}.")
    except (BadZipFile, OSError, ValueError, sqlite3.Error, RuntimeError, TypeError):
        flash("The backup could not be restored. Check that it was created by this version of Shelfspace.", "error")
    return redirect(url_for("main.settings", _anchor="backup"))


@bp.get("/about")
def about():
    return render_template("about.html")
