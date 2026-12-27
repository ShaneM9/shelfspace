import io
import re

from flask import abort, current_app, flash, redirect, render_template, request, send_file, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import select

from . import preferences
from .catalogue import COMMON, apply_metadata, detail_fields, extra_values, field_values
from .config import CATEGORY_LABELS, COLLECTIONS
from .images import cleanup, set_cover, store
from .models import External, Item, Platform, Title, TitleArtwork, db, now
from .provider_info import PROVIDERS
from .providers import ProviderError, image_url_allowed
from .retention import expiry, mark_fields
from .routes import bp, get, item_url, locked

EXTRA_FIELDS = {"platform_releases": "Platform releases", "links": "External links",
                "season_info": "Season information", "external_ids": "External identifiers"}


def service():
    return current_app.extensions["providers"]


def signer(purpose):
    return URLSafeTimedSerializer(current_app.secret_key, salt=f"shelfspace-{purpose}")


def source_kinds(kind):
    return ("movie", "tv") if kind in CATEGORY_LABELS else (kind,)


def mapping_scope(kind, source):
    return f"{kind}:{source}" if kind != source else kind


def details(kind, provider, identifier, prefs):
    adapter = service().adapter(kind, prefs, provider)
    metadata, artwork, source_url = adapter.details(kind, identifier, prefs["language"])
    return {"adapter": adapter, "metadata": metadata, "artwork": artwork,
            "source_url": source_url, "kind": kind, "identifier": identifier, "prefs": prefs}


def selection(token, kind):
    try:
        chosen_kind, source, provider, identifier = signer("metadata-selection").loads(token, max_age=900)
        if chosen_kind != kind or source not in source_kinds(kind) or provider not in PROVIDERS:
            raise ValueError
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", identifier):
            raise ValueError
        return source, provider, identifier
    except (BadSignature, ValueError, TypeError) as exc:
        raise ValueError("Search again and select a result for this media type.") from exc


def matching_link(kind, provider, identifier):
    return db.session.scalar(select(External).where(External.provider == provider,
                            External.provider_id == identifier, External.media_type == kind))


def thumb_url(kind, provider, url):
    if not url or not image_url_allowed(url):
        return None
    token = signer("provider-thumbnail").dumps([kind, provider, url])
    return url_for("main.provider_thumbnail", kind=kind, token=token)


@bp.get("/api/metadata/providers/<kind>")
def provider_options(kind):
    if kind not in COLLECTIONS:
        abort(404)
    prefs = preferences()
    keys = dict.fromkeys(key for source in source_kinds(kind) for key in service().available(source, prefs))
    return {"providers": [{"id": key, "name": PROVIDERS[key].name} for key in keys]}


@bp.get("/api/metadata/search")
def provider_search():
    kind = request.args.get("kind")
    query = request.args.get("q", "").strip()[:150]
    year = request.args.get("year", type=int)
    platform = request.args.get("platform", "")[:150]
    selector = request.args.get("provider", "preferred")
    if kind not in COLLECTIONS or not query:
        return {"error": "Enter a title and choose the media type."}, 400
    if selector not in {"preferred", "all", *PROVIDERS}:
        return {"error": "Choose an available metadata provider."}, 400
    prefs = preferences()
    platform_record = db.session.scalar(select(Platform).where(Platform.name == platform)) if platform and kind == "game" else None
    platform_id = (platform_record.mappings or {}).get("igdb") if platform_record else None
    if kind != "game":
        platform = ""
    results, warnings = [], []
    searched = False
    for source in source_kinds(kind):
        available = service().available(source, prefs)
        if not available or selector not in ("preferred", "all", *available):
            continue
        try:
            rows, errors = service().search(source, query, year, platform, prefs, platform_id, selector,
                                            strict_platform=request.args.get("strict_platform") == "yes")
        except ProviderError as exc:
            warnings.append(str(exc))
            continue
        searched = True
        warnings.extend(f"{PROVIDERS[key].name}: {value}" for key, value in errors.items())
        for row in rows:
            provider = row["provider"]
            row["type"] = source
            row["selection"] = signer("metadata-selection").dumps([kind, source, provider, str(row["id"])])
            row["thumbnail"] = thumb_url(source, provider, row.pop("thumb", None))
            results.append(row)
    if not searched:
        return {"error": " ".join(warnings) or "Enable a compatible provider in Settings or save manually."}, 502
    return {"results": results, "warnings": list(dict.fromkeys(warnings))}


@bp.get("/api/metadata/thumbnail/<kind>/<token>")
def provider_thumbnail(kind, token):
    try:
        signed_kind, provider, url = signer("provider-thumbnail").loads(token, max_age=900)
        if kind not in COLLECTIONS or kind != signed_kind:
            abort(404)
        adapter = service().adapter(kind, preferences(), provider)
        image = service().thumbnail(adapter, url)
    except (BadSignature, ValueError):
        abort(404)
    return send_file(io.BytesIO(image), mimetype="image/webp", max_age=300)


def fetch_selection(token, kind):
    source, provider, identifier = selection(token, kind)
    prefs = preferences()
    service().adapter(source, prefs, provider)
    mapping = matching_link(mapping_scope(kind, source), provider, identifier)
    if mapping:
        return {"title": db.session.get(Title, mapping.title_id), "new": False}
    payload = details(source, provider, identifier, prefs)
    payload["title"] = Title(media_type=kind, title=payload["metadata"]["title"])
    payload["new"] = True
    return payload


def download_artwork(payload):
    artwork = payload["artwork"]
    prefs = payload["prefs"]
    urls = [("cover", artwork.get("cover"))]
    if prefs["backdrops"]:
        urls.append(("backdrop", artwork.get("backdrop")))
    if prefs["screenshots"]:
        urls.extend(("screenshot", url) for url in artwork.get("screenshots", [])[:prefs["screenshot_limit"]])
    downloads = []
    for role, url in urls:
        if not url:
            continue
        try:
            downloads.append((role, url, service().download(payload["adapter"], url)))
        except ProviderError:
            flash("Some provider artwork could not be downloaded.", "error")
    return downloads


def artwork_credit(provider, source, choice=None):
    info = PROVIDERS[provider]
    choice = choice or {}
    return {"provider": info.name, "source": choice.get("source") or source,
            "credit": choice.get("credit") or info.name,
            "license": choice.get("license") or ("See original image rights" if provider == "tvmaze" else info.license),
            "license_url": choice.get("license_url"), "modified": "Resized as needed and converted to WebP"}


def apply_download(payload, fields=None, refresh_art=False):
    title = payload["title"]
    prefs = payload["prefs"]
    adapter = payload["adapter"]
    provider = adapter.name
    is_new = payload.get("new", False)
    downloads = download_artwork(payload) if refresh_art else []
    incoming = {key: value for key, value in payload["metadata"].items()
                if value not in (None, "", [], {}) and (fields is None or key in fields)}
    apply_metadata(title, incoming)
    expires_at = expiry(provider)
    link = payload["source_url"]
    identifier = payload["identifier"]
    mark_fields(title, {key: value for key, value in incoming.items() if key != "external_ids"},
                expires_at, provider, identifier, link)
    if ("release_date" in incoming and title.release_date and "release_year" not in incoming
            and not any(override.field == "release_year" for override in title.overrides)):
        mark_fields(title, {"release_year": title.release_year}, expires_at, provider, identifier, link)
    if fields:
        for override in list(title.overrides):
            if override.field in incoming:
                title.overrides.remove(override)
    mapping = payload.get("mapping")
    if mapping is None:
        mapping = External(provider=provider, provider_id=identifier, media_type=mapping_scope(title.media_type, payload["kind"]),
                           source_url=link)
        title.external.append(mapping)
    if not is_new:
        mapping.refreshed_at = now()
    mapping.expires_at = expires_at
    if "external_ids" in incoming:
        mapping.identifiers = incoming["external_ids"]
    credit = artwork_credit(provider, link)
    existing_gallery = list(title.gallery)
    replaced_roles = set()
    for role, url, image in downloads:
        try:
            if role == "cover":
                set_cover(title, image, prefs, provider, url, attribution=credit)
            else:
                asset = store(image, role, prefs, provider, url, attribution=credit)
                if role not in replaced_roles:
                    for row in existing_gallery:
                        if row.asset.role == role and row.asset != asset:
                            title.gallery.remove(row)
                if not any(row.asset == asset for row in title.gallery):
                    title.gallery.append(TitleArtwork(asset=asset))
                replaced_roles.add(role)
        except ValueError:
            flash("Some provider artwork could not be processed.", "error")


def identity_for(item, prefs):
    token = request.args.get("selection")
    if token:
        return selection(token, item.title.media_type)
    mapping_id = request.args.get("mapping", type=int)
    sources = source_kinds(item.title.media_type)
    mapping = next((link for link in item.title.external
                    if (mapping_id is None or mapping_id == link.id) and link.source_kind in sources
                    and link.provider in service().available(link.source_kind, prefs)), None)
    if not mapping:
        raise ValueError("Search for a title from an enabled provider first.")
    return mapping.source_kind, mapping.provider, mapping.provider_id


@bp.route("/item/<int:item_id>/metadata", methods=["GET", "POST"])
@locked
def item_metadata(item_id):
    item = get(Item, item_id)
    title = item.title
    kind = title.media_type
    prefs = preferences()
    try:
        if request.method == "POST":
            identity, incoming, artwork, link = signer("metadata-preview").loads(request.form.get("preview", ""), max_age=600)
            if identity[:2] != [item.id, title.id]:
                raise ValueError("Open the metadata preview again.")
            source, provider, identifier = identity[2:]
            adapter = service().adapter(source, prefs, provider)
            mapping = matching_link(mapping_scope(kind, source), provider, identifier)
            if mapping and mapping.title_id != title.id:
                raise ValueError("This provider title is already linked to another title in your collection.")
            fields = set(request.form.getlist("field")) & (COMMON.keys() | detail_fields(kind).keys() | EXTRA_FIELDS.keys())
            if fields or request.form.get("artwork"):
                payload = {"title": title, "metadata": incoming, "artwork": artwork, "source_url": link,
                           "kind": source, "identifier": identifier, "adapter": adapter, "prefs": prefs, "mapping": mapping}
                with db.session.no_autoflush:
                    apply_download(payload, fields, bool(request.form.get("artwork")))
                db.session.commit()
                cleanup()
                flash("Metadata updated.")
            return redirect(item_url(item))

        source, provider, identifier = identity_for(item, prefs)
        payload = details(source, provider, identifier, prefs)
        current = field_values(title)
        current.update(extra_values(title))
        mapping = matching_link(mapping_scope(kind, source), provider, identifier)
        if mapping and mapping.title_id == title.id:
            current["external_ids"] = mapping.identifiers
        override_fields = {over.field for over in title.overrides}
        human_fields = COMMON | detail_fields(kind) | {field: (label, "") for field, label in EXTRA_FIELDS.items()}
        proposed = [(field, human_fields[field][0], current.get(field), value, field in override_fields)
                    for field, value in payload["metadata"].items()
                    if field in human_fields and value not in (None, "", [], {})
                    and str(value) != str(current.get(field) or "")]
        preview = signer("metadata-preview").dumps([[item.id, title.id, source, provider, identifier], payload["metadata"],
                                                     payload["artwork"], payload["source_url"]])
        return render_template("metadata.html", item=item, proposed=proposed, preview=preview,
                               provider=PROVIDERS[provider], has_artwork=any(payload["artwork"].values()))
    except (ValueError, BadSignature) as exc:
        flash(str(exc) if isinstance(exc, ValueError) else "Open the metadata preview again.", "error")
        return redirect(item_url(item))


@bp.route("/item/<int:item_id>/provider-artwork", methods=["GET", "POST"])
@locked
def provider_artwork(item_id):
    item = get(Item, item_id)
    prefs = preferences()
    kind = item.title.media_type
    try:
        if request.method == "GET":
            source, provider, identifier = identity_for(item, prefs)
            adapter = service().adapter(source, prefs, provider)
            choices = service().artwork(adapter, source, identifier, prefs["language"])
            for choice in choices:
                choice["token"] = signer("artwork-choice").dumps([item.id, kind, source, provider, choice])
                choice["thumbnail"] = thumb_url(source, provider, choice.get("thumb"))
            return render_template("provider_artwork.html", item=item, choices=choices, provider=PROVIDERS[provider])
        target, media_type, source, provider, choice = signer("artwork-choice").loads(request.form.get("image", ""), max_age=900)
        if target != item_id or media_type != kind or not image_url_allowed(choice["url"]):
            raise ValueError("Select an artwork result for this item.")
        adapter = service().adapter(source, prefs, provider)
        image = service().download(adapter, choice["url"])
        credit = artwork_credit(provider, choice.get("source"), choice)
        role = choice["role"]
        if role == "cover":
            set_cover(item, image, prefs, provider, choice["url"], attribution=credit)
        elif role in {"screenshot", "backdrop"}:
            asset = store(image, role, prefs, provider, choice["url"], attribution=credit)
            if role == "backdrop":
                item.title.gallery[:] = [row for row in item.title.gallery if row.asset.role != role]
            elif sum(row.asset.role == role for row in item.title.gallery) >= prefs["screenshot_limit"]:
                raise ValueError("The title has reached the screenshot limit in Settings.")
            if not any(row.asset == asset for row in item.title.gallery):
                item.title.gallery.append(TitleArtwork(asset=asset))
        else:
            raise ValueError("That artwork type is unsupported.")
        db.session.commit()
        cleanup()
        flash("Artwork updated.")
    except (ValueError, BadSignature) as exc:
        flash(str(exc) if isinstance(exc, ValueError) else "Open the artwork choices again.", "error")
    return redirect(item_url(item))
