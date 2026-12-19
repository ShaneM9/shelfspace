import hashlib
import io
import os
import tempfile
import warnings
from pathlib import Path

from flask import current_app
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import exists, or_, select

from .config import ROLES
from .models import Artwork, CustomList, Item, Platform, SeasonArtwork, SeasonEdit, Title, TitleArtwork, db

MAX_IMAGE_BYTES = 20 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 30_000_000


def encode(stream, role, prefs):
    raw = stream.read(MAX_IMAGE_BYTES + 1)
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Choose an image no larger than 20 MB.")
    limits = {"cover": (1600, 1600) if prefs.get("high_res") else (1000, 1000),
              "thumbnail": (320, 320), "backdrop": (1280, 1280), "screenshot": (960, 960),
              "logo": (500, 500), "list": (1000, 1000)}
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"]) as source:
                image = ImageOps.exif_transpose(source)
                image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
                image.thumbnail(limits[role], Image.Resampling.LANCZOS)
                result = io.BytesIO()
                image.save(result, format="WEBP", quality=prefs["image_quality"])
                return result.getvalue(), image.size
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ValueError("Choose a supported, valid image.") from exc


def store(stream, role, prefs, source=None, url=None, inherited_expiry=None, attribution=None):
    data, (width, height) = encode(stream, role, prefs)
    digest = hashlib.sha256(data).hexdigest()
    existing = db.session.scalar(select(Artwork).where(Artwork.digest == digest, Artwork.role == role))
    relative = f"{ROLES[role]}/{digest}.webp"
    root = current_app.config["DATA_DIR"]
    destination = root / relative
    if not destination.is_file():
        with tempfile.NamedTemporaryFile(dir=root / "temporary", delete=False) as tmp:
            tmp.write(data)
        try:
            os.replace(tmp.name, destination)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    from .retention import expiry
    expires = inherited_expiry or expiry(source)
    if existing:
        if source is None:
            existing.source = None
            existing.source_url = None
            existing.attribution = None
            existing.expires_at = None
        elif existing.source == source and expires:
            existing.expires_at = max(existing.expires_at or expires, expires)
        if existing.source == source and attribution:
            existing.attribution = attribution
        return existing
    asset = Artwork(path=relative, role=role, digest=digest, width=width, height=height,
                    size=len(data), source=source, source_url=url, expires_at=expires, attribution=attribution)
    db.session.add(asset)
    return asset


def set_cover(target, stream, prefs, source=None, url=None, attribution=None):
    target.cover = store(stream, "cover", prefs, source, url, attribution=attribution)
    stream.seek(0)
    target.thumbnail = store(stream, "thumbnail", prefs, source, url, attribution=attribution)


def orphan_query():
    used = or_(
        exists().where(or_(Item.cover_id == Artwork.id, Item.thumbnail_id == Artwork.id)),
        exists().where(or_(Title.cover_id == Artwork.id, Title.thumbnail_id == Artwork.id)),
        exists().where(Platform.logo_id == Artwork.id),
        exists().where(CustomList.cover_id == Artwork.id),
        exists().where(SeasonEdit.image_id == Artwork.id),
        exists().where(SeasonArtwork.asset_id == Artwork.id),
        exists().where(TitleArtwork.asset_id == Artwork.id),
    )
    return select(Artwork).where(~used)


def cleanup(scan_files=False):
    root = current_app.config["DATA_DIR"]
    orphaned = list(db.session.scalars(orphan_query()))
    for asset in orphaned:
        db.session.delete(asset)
    db.session.commit()
    for asset in orphaned:
        remove_unreferenced_file(root / asset.path)
    if scan_files:
        referenced = set(db.session.scalars(select(Artwork.path)))
        for directory in ROLES.values():
            for path in (root / directory).glob("*.webp"):
                if path.relative_to(root).as_posix() not in referenced:
                    remove_unreferenced_file(path)
    return len(orphaned)


def remove_unreferenced_file(path):
    try:
        path.unlink(missing_ok=True)
    except PermissionError:
        current_app.logger.info("Artwork file is still in use. Maintenance can retry removal.")
