"""Per-copy ownership, including older free-text selections and complete series."""
from flask import abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func
from sqlalchemy.orm import joinedload, selectinload

from . import preferences
from .analytics_storage import selected_seasons
from .metadata import service
from .season_artwork import artwork_urls, download_pictures, local_urls
from .providers import ProviderThrottled
from .catalogue import apply_metadata, apply_ownership
from .images import cleanup, store
from .models import Item, Season, SeasonArtwork, SeasonEdit, db, now
from .progress import STATUS_OPTIONS
from .retention import expiry
from .routes import bp, get, item_url, locked

MAX_SEASON = 999
MAX_EPISODES = 5000


def show(item_id):
    item = get(Item, item_id)
    if item.title.media_type != "tv":
        abort(404)
    return item


def season_counts(item):
    details = item.title.tv
    if not details:
        return {}
    total = min(MAX_SEASON, details.seasons or 0)
    counts = {}
    for info in details.season_info or []:
        if not isinstance(info, dict):
            continue
        number, count = info.get("season_number"), info.get("episode_count")
        if type(number) is int and 1 <= number <= (total or MAX_SEASON):
            counts[number] = count if type(count) is int and 0 < count <= MAX_EPISODES else None
    return {n: counts.get(n) for n in range(1, (total or max(counts, default=0)) + 1)}


def local_image(edit):
    if edit and edit.image_id:
        return url_for("main.artwork", asset_id=edit.image_id)


def series_home(item):
    """Keep More info on the first acquired copy, including after a wishlist move."""
    first = db.session.scalar(db.select(Item.id).filter_by(title_id=item.title_id, ownership_status="owned")
                              .order_by(func.coalesce(Item.acquired_at, Item.added_at), Item.id).limit(1))
    return first or item.id


def series_cards(item):
    # Check availability across the show. Episode views and edits stay copy-specific.
    others = db.session.scalars(db.select(Item).where(Item.title_id == item.title_id, Item.id != item.id)
                               .options(joinedload(Item.television), selectinload(Item.seasons))
                               .order_by(Item.id))
    return season_cards(item, list(others))


def selected_numbers(ownership, counts):
    if not ownership:
        return set()
    if ownership.scope == "Complete series":
        return set(counts)
    scope = "Individual season" if ownership.scope == "Season" else ownership.scope
    return selected_seasons(scope, ownership.selection) or set()


def season_cards(item, others=()):
    counts = season_counts(item)
    copies = [item, *others]
    ids = [copy.id for copy in copies]
    posters = {(copy_id, number): url_for("main.artwork", asset_id=asset_id)
               for copy_id, number, asset_id in db.session.execute(
                   db.select(SeasonArtwork.item_id, SeasonArtwork.season, SeasonArtwork.asset_id)
                   .where(SeasonArtwork.item_id.in_(ids), SeasonArtwork.episode == 0))}
    for edit in db.session.scalars(db.select(SeasonEdit).where(SeasonEdit.item_id.in_(ids), SeasonEdit.episode == 0)):
        if edit.image_id:
            posters[edit.item_id, edit.season] = local_image(edit)
    owned, wishes = {}, {}
    for copy in copies:
        included = selected_numbers(copy.television, counts)
        saved = {s.number: s for s in copy.seasons if 0 <= s.number <= MAX_SEASON}
        target = owned if copy.ownership_status == "owned" else wishes
        for number in included | saved.keys():
            target.setdefault(number, (copy, saved.get(number)))

    known = counts.keys() | owned.keys() | wishes.keys()
    # A manually catalogued later season also implies earlier numbered seasons.
    known.update(range(1, max(counts or known, default=0)))
    cards = []
    for number in sorted(known):
        wish = wishes.get(number)
        source, row = owned.get(number) or wish or (item, None)
        count = (row and row.episode_count) or counts.get(number)
        cards.append(dict(number=number, owned=number in owned, owner_id=source.id if number in owned else None,
                          wish_id=wish[0].id if wish else None, preview=source.preview or item.preview,
                          count=count, progress=row.progress if row else None, available=number in counts,
                          poster=posters.get((source.id, number))))
    return cards


def match_show(provider, title, prefs):
    # A unique title/year match lets a manually catalogued show use an enabled provider.
    # Never guess between remakes or send undated free-form entries to a search API.
    if not title.release_year:
        return None
    rows = service().search_one(provider, "tv", title.title, title.release_year, "", prefs)
    names = {name.casefold().strip() for name in (title.title, title.original_title) if name}
    matches = [r["id"] for r in rows if r.get("release_year") == title.release_year
               and any(name.casefold().strip() in names for name in (r.get("title"), r.get("original")) if name)]
    return matches[0] if len(matches) == 1 else None


def load_episodes(row, item):
    """Use established provider identities first, then a unique title and year match."""
    prefs = preferences()
    ids = {}
    for link in item.title.external:
        if link.identifiers and link.identifiers.get("TMDB TV"):
            ids["tmdb"] = link.identifiers["TMDB TV"]
    ids.update((link.provider, link.provider_id) for link in item.title.external)
    attempted = False
    available = service().available("tv", prefs)
    for provider in sorted(available, key=lambda key: key not in ids):
        if provider not in ("tvmaze", "tmdb"):
            continue
        try:
            identifier = ids.get(provider) or match_show(provider, item.title, prefs)
            if not identifier:
                continue
            attempted = True
            adapter = service().adapter("tv", prefs, provider)
            poster, episodes = adapter.season(identifier, row.number, prefs["language"])
            episodes = [e for e in episodes if type(e.get("number")) is int
                        and 1 <= e["number"] <= MAX_EPISODES][:MAX_EPISODES]
        except ProviderThrottled as exc:
            flash(str(exc), "error")
            return False
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        if not episodes and (not poster or row.episodes):
            continue
        previous_count = max((e["number"] for e in row.episodes or [] if isinstance(e, dict)
                              and type(e.get("number")) is int), default=0)
        row.provider = provider
        row.poster = poster
        row.episodes = episodes
        row.expires_at = expiry(provider)
        if episodes and (not row.episode_count or row.episode_count == previous_count):
            row.episode_count = max(e["number"] for e in episodes)
        result = download_pictures(row, adapter, prefs, artwork_urls(row))
        if result["missing"]:
            flash("Some pictures could not be saved. Retry in Settings under Storage and maintenance.", "error")
        return True
    if attempted:
        flash("Season lookup was unavailable. Your local details are still available.", "error")
    else:
        flash("No matching series found. Check the TV provider, title and release year to refresh this season.")
    return False


@bp.post("/item/<int:item_id>/season-count")
@locked
def season_count(item_id):
    item = show(item_id)
    total = request.form.get("seasons", type=int)
    if item.ownership_status != "owned" or season_counts(item) or not total or not 1 <= total <= MAX_SEASON:
        abort(400)
    apply_metadata(item.title, {"seasons": total}, manual=True)
    db.session.commit()
    flash("Season count saved. Choose Add season to add a season.")
    return redirect(item_url(item))


def save_edit(item, number, episode=0):
    upload = request.files.get("image")
    if not episode and not upload:
        return
    edit = db.session.get(SeasonEdit, (item.id, number, episode)) or SeasonEdit(
        item_id=item.id, season=number, episode=episode)
    if upload:
        edit.image = store(upload.stream, "screenshot" if episode else "cover", preferences())
    if episode:
        edit.title = request.form.get("title", "").strip()[:500] or None
        edit.summary = request.form.get("summary", "").strip()[:10000] or None
    db.session.add(edit)


def new_season(item, number):
    row = Season(item_id=item.id, number=number, progress="Unwatched")
    load_episodes(row, item)
    return row


@bp.post("/item/<int:item_id>/seasons/quick")
@locked
def quick_season(item_id):
    source = show(item_id)
    number = request.form.get("number", type=int)
    destination = request.form.get("destination")
    if destination not in ("owned", "wishlist") or not number or not 1 <= number <= MAX_SEASON:
        abort(400)
    # Recheck the displayed strip under the storage lock, including other editions.
    card = next((c for c in series_cards(source) if c["number"] == number), None)
    if not card:
        abort(400)
    anchor = f"#season-{number}"
    if card["owned"] or card["wish_id"]:
        flash("That season is already in your collection or wishlist.")
        return redirect(item_url(source) + anchor)

    medium = source.format if source.format and source.format.visible else None
    if destination == "wishlist":
        wish = Item(title=source.title, ownership_status="wishlist", format=medium)
        apply_ownership(wish, {"wish_season": str(number)})
        db.session.add(wish)
        target = source
        flash(f"Season {number:02} added to your wishlist.")
    else:
        target = source
        if source.ownership_status == "wishlist":
            target = show(series_home(source))
            if target.ownership_status == "wishlist":
                # Keep the original wishlist entry when this is the first owned season.
                target = Item(title=source.title, ownership_status="owned", format=medium, acquired_at=now())
        target.seasons.append(new_season(target, number))
        db.session.add(target)
        flash(f"Season {number:02} added to your collection.")
    db.session.commit()
    return redirect(item_url(target) + anchor)


@bp.post("/item/<int:item_id>/seasons/remove")
@locked
def remove_season(item_id):
    source = show(item_id)
    number = request.form.get("number", type=int)
    target_id = request.form.get("copy_id", type=int)
    status = request.form.get("destination")
    if number is None or status not in ("owned", "wishlist") or not target_id:
        abort(400)
    card = next((c for c in series_cards(source) if c["number"] == number), None)
    key = "owner_id" if status == "owned" else "wish_id"
    if not card or card[key] != target_id:
        abort(409)

    target = show(target_id)
    ownership = target.television
    included = selected_numbers(ownership, season_counts(target))
    if number in included:
        included.remove(number)
        if included:
            ownership.scope = "Individual season" if len(included) == 1 else "Multiple seasons"
            ownership.selection = ", ".join(map(str, sorted(included)))
        else:
            target.television = None

    remaining = [row for row in target.seasons if row.number != number]
    return_to = item_url(source) + f"#season-{number}"
    if status == "wishlist" and not included and not remaining:
        # A single-season wish is itself a wishlist entry. Keep the shared title.
        if source.id == target.id:
            other = db.session.scalar(db.select(Item).where(Item.title_id == source.title_id, Item.id != source.id)
                                      .order_by(Item.ownership_status, Item.id).limit(1))
            return_to = item_url(other) + "#seasons" if other else url_for("main.wishlist")
        db.session.delete(target)
    else:
        target.seasons = remaining
        db.session.execute(db.delete(SeasonEdit).filter_by(item_id=target.id, season=number))
    db.session.commit()
    cleanup()
    location = "collection" if status == "owned" else "wishlist"
    flash(f"Season {number:02} removed from your {location}.")
    return redirect(return_to)


@bp.post("/item/<int:item_id>/seasons")
@locked
def add_season(item_id):
    item = show(item_id)
    if item.ownership_status != "owned":
        abort(400)
    number = request.form.get("number", type=int)
    editing = request.form.get("edit") == "yes"
    card = next((s for s in season_cards(item) if s["number"] == number), None)
    if editing and (not card or not card["owned"]):
        abort(404)
    if not editing and (not card or not card["available"]):
        abort(400)
    if card["owned"] and not editing:
        flash("That season is already on your shelf.", "error")
        return redirect(item_url(item))
    status = request.form.get("progress", "Unwatched")
    if status not in STATUS_OPTIONS["tv"]:
        abort(400)
    if not editing:
        row = new_season(item, number)
    else:
        row = db.session.get(Season, (item.id, number)) or Season(item_id=item.id, number=number)
        count = request.form.get("episode_count", type=int)
        if request.form.get("episode_count") and (not count or not 1 <= count <= MAX_EPISODES):
            abort(400)
        if count:
            row.episode_count = count
        try:
            save_edit(item, number)
        except ValueError as exc:
            flash(str(exc), "error")
            return redirect(url_for("main.season", item_id=item_id, number=number))
    row.progress = status
    db.session.add(row)
    db.session.commit()
    if editing:
        if request.files.get("image"):
            cleanup()
        return redirect(url_for("main.season", item_id=item_id, number=number))
    flash(f"Season {number:02} added.")
    return redirect(item_url(item) + "#seasons")


def owned_card(item, number):
    card = next((s for s in season_cards(item) if s["number"] == number and s["owned"]), None)
    if not card:
        abort(404)
    return card


@bp.post("/item/<int:item_id>/season/<int:number>/refresh")
@locked
def refresh_season(item_id, number):
    item = show(item_id)
    owned_card(item, number)
    row = db.session.get(Season, (item_id, number)) or Season(item_id=item_id, number=number)
    if load_episodes(row, item):
        db.session.add(row)
        db.session.commit()
        cleanup()
        flash(f"Season {number:02} updated. Your own edits take priority.")
    return redirect(url_for("main.season", item_id=item_id, number=number))


@bp.post("/item/<int:item_id>/season/<int:number>/episode/<int:episode>")
@locked
def edit_episode(item_id, number, episode):
    item = show(item_id)
    card = owned_card(item, number)
    if not 1 <= episode <= min(card["count"] or 0, MAX_EPISODES):
        abort(404)
    try:
        save_edit(item, number, episode)
        db.session.commit()
        if request.files.get("image"):
            cleanup()
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(url_for("main.season", item_id=item_id, number=number, _anchor=f"episode-{episode}"))


@bp.get("/item/<int:item_id>/season/<int:number>")
def season(item_id, number):
    item = show(item_id)
    card = owned_card(item, number)
    row = db.session.get(Season, (item_id, number))
    episodes = {}
    pictures = local_urls(row) if row else {}
    for episode in (row.episodes or []) if row else []:
        if isinstance(episode, dict) and type(episode.get("number")) is int:
            episodes[episode["number"]] = episode | {"image": pictures.get(episode["number"])}
    for edit in db.session.scalars(db.select(SeasonEdit).filter_by(item_id=item.id, season=number)):
        if edit.episode:
            data = episodes.setdefault(edit.episode, {})
            data.update(title=edit.title or data.get("title"), summary=edit.summary or data.get("summary"),
                        image=local_image(edit) or data.get("image"))
    return render_template("season.html", item=item, card=card, episodes=episodes,
                           count=min(card["count"] or 0, MAX_EPISODES), kind="tv",
                           progress_options=STATUS_OPTIONS["tv"])
