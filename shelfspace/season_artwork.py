"""Save provider pictures at import or explicit refresh. Browsing only reads local files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from flask import current_app, url_for
from sqlalchemy.orm import selectinload

from . import preferences
from .images import store
from .models import Season, SeasonArtwork, db
from .providers import ProviderError, ProviderThrottled, image_url_allowed

IMAGE_HOSTS = {"tmdb": "image.tmdb.org", "tvmaze": "static.tvmaze.com"}


def artwork_urls(row):
    images = {0: row.poster}
    for episode in row.episodes or []:
        if isinstance(episode, dict) and type(episode.get("number")) is int and episode["number"] > 0:
            images[episode["number"]] = episode.get("image")
    return {n: url for n, url in images.items() if isinstance(url, str) and image_url_allowed(url)
            and urlsplit(url).hostname == IMAGE_HOSTS.get(row.provider)}


def local_urls(row):
    return {link.episode: url_for("main.artwork", asset_id=link.asset_id) for link in row.artwork}


def missing_images(row, images):
    root = current_app.config["DATA_DIR"]
    saved = {link.episode for link in row.artwork if (root / link.asset.path).is_file()}
    return {n: url for n, url in images.items() if n not in saved}


def save_picture(row, number, url, stream, prefs):
    from .metadata import artwork_credit
    asset = store(stream, "screenshot" if number else "cover", prefs, row.provider, url,
                  inherited_expiry=row.expires_at, attribution=artwork_credit(row.provider, url))
    link = next((link for link in row.artwork if link.episode == number), None)
    if link is None:
        row.artwork.append(SeasonArtwork(episode=number, asset=asset))
    else:
        link.asset = asset


def download_pictures(row, adapter, prefs, images):
    """Finish network calls before DB writes, since provider usage uses a separate transaction."""
    saved = 0
    stopped = False
    with TemporaryDirectory(dir=current_app.config["DATA_DIR"] / "temporary") as folder:
        files = {}
        failures = 0
        for url in dict.fromkeys(images.values()):
            try:
                with current_app.extensions["providers"].download(adapter, url) as stream:
                    path = Path(folder) / str(len(files))
                    path.write_bytes(stream.read())
                    files[url] = path
                failures = 0
            except ProviderThrottled:
                stopped = True
                break
            except ProviderError:
                failures += 1
                if failures >= 3:
                    stopped = True
                    break
        for number, url in images.items():
            if url in files:
                try:
                    with files[url].open("rb") as stream:
                        save_picture(row, number, url, stream, prefs)
                    saved += 1
                except ValueError:
                    # A corrupt image must not prevent the other pictures or the episode list being saved.
                    continue
    return {"saved": saved, "missing": len(images) - saved, "stopped": stopped}


def artwork_plan(prefs):
    """Count provider image slots backed by files, without contacting any provider."""
    available = current_app.extensions["providers"].available("tv", prefs)
    rows = db.session.scalars(db.select(Season).where(Season.provider.in_(IMAGE_HOSTS))
                              .options(selectinload(Season.artwork).joinedload(SeasonArtwork.asset))
                              .order_by(Season.item_id, Season.number))
    jobs = []
    total = saved = disabled = 0
    expiry = None
    for row in rows:
        if row.provider == "tmdb" and row.expires_at:
            expiry = min(expiry or row.expires_at, row.expires_at)
        images = artwork_urls(row)
        count = len(missing_images(row, images))
        total += len(images)
        saved += len(images) - count
        if row.provider not in available:
            disabled += count
        elif count:
            jobs.append({"item": row.item_id, "number": row.number, "count": count})
    return {"jobs": jobs, "disabled": disabled, "saved": saved, "total": total,
            "expiry": expiry.date().isoformat() if expiry else None}
