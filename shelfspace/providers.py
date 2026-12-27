import io
import json
import os
import random
import re
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import unquote, urlsplit

import requests
from flask import current_app
from sqlalchemy.dialects.sqlite import insert

from .images import MAX_IMAGE_BYTES
from .models import Usage, db
from .provider_info import PROVIDERS, ordered

CREDENTIALS = {key: info.credentials for key, info in PROVIDERS.items() if info.credentials}
IMAGE_HOSTS = {"images.igdb.com", "image.tmdb.org", "static.tvmaze.com", "upload.wikimedia.org"}


class ProviderError(ValueError):
    pass


class ProviderThrottled(ProviderError):
    pass


def credentials(provider, form=None, remove=False):
    fields = CREDENTIALS[provider]
    profile = current_app.config["EDITION_PROFILE"]
    if profile.capabilities.browser_credential_management != "available":
        if remove or form is not None:
            raise ProviderError("Set provider credentials in the server environment.")
        values = {}
        for field in fields:
            name = f"SHELFSPACE_{provider.upper()}_{field.upper()}"
            path = os.environ.get(f"{name}_FILE")
            if path:
                try:
                    with open(path, encoding="utf-8") as source:
                        secret = source.read(4097).rstrip("\r\n")
                    if not secret or len(secret) > 4096:
                        raise ValueError
                except (OSError, ValueError) as exc:
                    raise ProviderError("A configured provider credential file is unavailable or invalid.") from exc
                values[field] = secret
            else:
                values[field] = os.environ.get(name)
        return values

    from . import desktop_credentials

    try:
        return desktop_credentials.credentials(fields, provider, form, remove)
    except desktop_credentials.ERRORS as exc:
        raise ProviderError("The operating system credential store is unavailable.") from exc


class Gate:
    def __init__(self, per_second, concurrent):
        self.interval = 1 / per_second
        self.capacity = threading.BoundedSemaphore(concurrent)
        self.lock = threading.Lock()
        self.next_start = 0

    def __enter__(self):
        self.capacity.acquire()
        with self.lock:
            time.sleep(max(0, self.next_start - time.monotonic()))
            self.next_start = time.monotonic() + self.interval

    def __exit__(self, *_):
        self.capacity.release()


def retry_delay(value, attempt):
    try:
        seconds = float(value)
    except (ValueError, TypeError):
        try:
            seconds = (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        except (ValueError, TypeError, OverflowError):
            seconds = 2 ** attempt + random.uniform(0, .3)
    return max(0, seconds)


def image_url_allowed(url):
    try:
        target = urlsplit(url)
        return (target.scheme == "https" and target.hostname in IMAGE_HOSTS
                and target.port in (None, 443) and not target.username and not target.password
                and not target.query and not target.fragment
                and re.fullmatch(r"/[a-zA-Z0-9_%./~!()+,-]+", target.path)
                and ".." not in unquote(target.path) and "\\\\" not in unquote(target.path))
    except ValueError:
        return False


def usage(provider, status):
    # A separate short transaction avoids committing changes made by the caller.
    with db.engine.begin() as connection:
        failed = int(status != "ok")
        statement = insert(Usage).values(provider=provider, requests=1, failures=failed, last_status=status)
        connection.execute(statement.on_conflict_do_update(
            index_elements=["provider"], set_={"requests": Usage.requests + 1,
                "failures": Usage.failures + failed, "last_status": status,
                "updated_at": datetime.utcnow()}))


class Transport:
    def __init__(self, name, rate, concurrent):
        self.name = name
        self.gate = Gate(rate, concurrent)
        self.cooldown = 0

    def request(self, method, url, *, image=False, catalogue=False, **kwargs):
        if image and not image_url_allowed(url):
            raise ProviderError("The artwork address is invalid.")
        if time.monotonic() < self.cooldown:
            raise ProviderThrottled("The provider is rate-limiting requests. Try again later.")
        for attempt in range(3):
            code, wait = 0, None
            try:
                with self.gate, requests.request(method, url, allow_redirects=False, timeout=(3, 6),
                                                 stream=True, **kwargs) as response:
                    code = response.status_code
                    wait = response.headers.get("Retry-After")
                    if catalogue and code == 304:
                        usage(self.name, "ok")
                        return None, response.headers
                    if code == 200:
                        limit = 24 * 1024 ** 2 if catalogue else MAX_IMAGE_BYTES if image else 12_000_000
                        body = io.BytesIO()
                        for chunk in response.iter_content(64 * 1024):
                            body.write(chunk)
                            if body.tell() > limit:
                                raise ProviderError("The provider response exceeded the size limit.")
                        content = body.getvalue() if image or catalogue else json.loads(body.getvalue())
                        if catalogue:
                            content = (content, response.headers)
                        usage(self.name, "ok")
                        return content
            except (requests.RequestException, UnicodeError, json.JSONDecodeError):
                code = 0
            usage(self.name, f"HTTP {code}" if code else "offline")
            if code == 429 and image:
                self.cooldown = time.monotonic() + max(60, retry_delay(wait, attempt))
                raise ProviderThrottled("The provider is rate-limiting requests. Try again later.")
            if code == 401:
                raise ProviderError("The provider rejected these credentials.")
            if code not in (0, 429, 500, 502, 503, 504):
                break
            delay = retry_delay(wait, attempt)
            if attempt == 2 or delay > 12:
                break
            time.sleep(delay)
        if code == 429:
            self.cooldown = time.monotonic() + max(60, retry_delay(wait, attempt))
            raise ProviderThrottled("The provider is rate-limiting requests. Try again later.")
        raise ProviderError("The provider is unavailable. Your local collection is still accessible.")


def date_fields(value):
    if not value:
        return {}
    return {"release_date": value, "release_year": int(value[:4])}


def timestamp(value):
    return datetime.fromtimestamp(value, timezone.utc).date().isoformat() if value else None


def names(records):
    return ", ".join(dict.fromkeys(record["name"] for record in records if record.get("name")))


class IGDB:
    name = "igdb"
    base_fields = "name,first_release_date,summary,platforms.name,platforms.id,cover.image_id,alternative_names.name,version_title"
    full_fields = (base_fields + ",storyline,genres.name,game_modes.name,franchises.name,"
                   "rating,rating_count,involved_companies.company.name,involved_companies.developer,"
                   "involved_companies.publisher,release_dates.date,release_dates.platform.name,"
                   "screenshots.image_id,artworks.image_id,websites.url,slug")

    def __init__(self):
        self.http = Transport(self.name, 3, 2)
        self.auth_lock = threading.Lock()
        self.token = None
        self.expires = 0

    def query(self, body):
        cred = credentials(self.name)
        if not all(cred.values()):
            raise ProviderError("Enter the Twitch client ID and secret in Settings.")
        for attempt in range(2):
            with self.auth_lock:
                if not self.token or time.monotonic() >= self.expires:
                    response = self.http.request("POST", "https://id.twitch.tv/oauth2/token",
                                                data=cred | {"grant_type": "client_credentials"})
                    self.token = response["access_token"]
                    self.expires = time.monotonic() + max(0, response["expires_in"] - 60)
                token = self.token
            try:
                return self.http.request("POST", "https://api.igdb.com/v4/games", data=body.encode(),
                                         headers={"Client-ID": cred["client_id"], "Authorization": f"Bearer {token}"})
            except ProviderError as exc:
                if attempt or "credentials" not in str(exc):
                    raise
                with self.auth_lock:
                    if self.token == token:
                        self.token = None

    @staticmethod
    def art(node, size):
        image_id = (node or {}).get("image_id", "")
        if re.fullmatch(r"[A-Za-z0-9_]+", image_id):
            return f"https://images.igdb.com/igdb/image/upload/t_{size}/{image_id}.jpg"
        return None

    def search(self, kind, query, language):
        # JSON quoting escapes the user's string inside the provider query.
        quoted = json.dumps(re.sub(r"[;\x00-\x1f]", " ", query), ensure_ascii=False)
        results = self.query(f"search {quoted}; fields {self.base_fields}; limit 20;")
        return [{"id": str(row["id"]), "title": row["name"], "type": kind,
                 "original": names(row.get("alternative_names", [])[:1]),
                 "platforms": names(row.get("platforms", [])), "edition": row.get("version_title"),
                 "platform_ids": [p["id"] for p in row.get("platforms", []) if p.get("id")],
                 "desc": row.get("summary", "")[:250],
                 "thumb": self.art(row.get("cover"), "thumb"),
                 **date_fields(timestamp(row.get("first_release_date")))} for row in results]

    def details(self, kind, identifier, language):
        rows = self.query(f"fields {self.full_fields}; where id = {int(identifier)}; limit 1;")
        if not rows:
            raise ProviderError("The selected provider title could not be found.")
        row = rows[0]
        companies = row.get("involved_companies", [])
        metadata = {"title": row["name"], "description": row.get("summary"),
                    "original_title": names(row.get("alternative_names", [])[:1]),
                    "storyline": row.get("storyline"), "genres": names(row.get("genres", [])),
                    "franchise": names(row.get("franchises", [])), "modes": names(row.get("game_modes", [])),
                    "developers": names([c["company"] for c in companies if c.get("developer") and c.get("company")]),
                    "publishers": names([c["company"] for c in companies if c.get("publisher") and c.get("company")]),
                    "community_rating": row.get("rating"), "community_rating_scale": 100,
                    "community_rating_count": row.get("rating_count"),
                    "platform_releases": [{"platform": (r.get("platform") or {}).get("name"),
                                           "date": timestamp(r.get("date"))} for r in row.get("release_dates", [])],
                    "links": [link["url"] for link in row.get("websites", []) if link.get("url")],
                    **date_fields(timestamp(row.get("first_release_date")))}
        artwork = {"cover": self.art(row.get("cover"), "cover_big_2x"),
                   "backdrop": self.art((row.get("artworks") or [None])[0], "1080p"),
                   "screenshots": [self.art(s, "screenshot_big") for s in row.get("screenshots", [])]}
        return metadata, artwork, f"https://www.igdb.com/games/{row.get('slug', identifier)}"

    def test(self):
        self.query("fields name; limit 1;")


class TMDB:
    name = "tmdb"

    def __init__(self):
        self.http = Transport(self.name, 2.9, 1)
        self.image_config = None
        self.config_lock = threading.Lock()

    def get(self, path, **params):
        token = credentials(self.name)["token"]
        if not token:
            raise ProviderError("Enter a TMDB read-access token in Settings.")
        return self.http.request("GET", f"https://api.themoviedb.org/3/{path}", params=params,
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})

    def art(self, path, field, limit):
        if not path or not re.fullmatch(r"/[a-zA-Z0-9_.-]+", path):
            return None
        with self.config_lock:
            if self.image_config is None or time.monotonic() >= self.image_config[0]:
                self.image_config = (time.monotonic() + 86400, self.get("configuration")["images"])
            images = self.image_config[1]
        widths = [size for size in images.get(field, []) if re.fullmatch(r"w\d+", size)]
        if not widths:
            return None
        smaller = [size for size in widths if int(size[1:]) <= limit]
        size = max(smaller, key=lambda size: int(size[1:])) if smaller else min(widths, key=lambda size: int(size[1:]))
        url = f"{images['secure_base_url']}{size}{path}"
        return url if image_url_allowed(url) else None

    def search(self, kind, query, language):
        movies = kind == "movie"
        rows = self.get(f"search/{kind}", query=query, language=language, include_adult="false")["results"]
        return [{"id": str(row["id"]), "title": row["title" if movies else "name"], "type": kind,
                 "original": row.get("original_title" if movies else "original_name"),
                 "desc": row.get("overview", "")[:250], "thumb": self.art(row.get("poster_path"), "poster_sizes", 185),
                 **date_fields(row.get("release_date" if movies else "first_air_date"))} for row in rows]

    def details(self, kind, identifier, language):
        movies = kind == "movie"
        row = self.get(f"{kind}/{int(identifier)}", language=language,
                       append_to_response="credits,release_dates" if movies else "credits,content_ratings")
        credits = row.get("credits", {})
        metadata = {
            "title": row.get("title" if movies else "name"),
            "original_title": row.get("original_title" if movies else "original_name"),
            "description": row.get("overview"), "genres": names(row.get("genres", [])),
            "community_rating": row.get("vote_average"), "community_rating_scale": 10,
            "community_rating_count": row.get("vote_count"), "original_language": row.get("original_language"),
            "cast": names(credits.get("cast", [])[:12]),
            "production": names(row.get("production_companies", []) + row.get("networks", [])),
            **date_fields(row.get("release_date" if movies else "first_air_date")),
        }
        if movies:
            classifications = [entry["certification"] for country in row.get("release_dates", {}).get("results", [])
                               if country.get("iso_3166_1") == "GB" for entry in country.get("release_dates", [])
                               if entry.get("certification")]
            metadata.update(runtime_minutes=row.get("runtime"), country=", ".join(row.get("origin_country", [])),
                            director=names([c for c in credits.get("crew", []) if c.get("job") == "Director"]),
                            classification=classifications[0] if classifications else None)
        else:
            ratings = row.get("content_ratings", {}).get("results", [])
            classification = next((r["rating"] for r in ratings if r.get("iso_3166_1") == "GB" and r.get("rating")), None)
            metadata.update(classification=classification, runtime_minutes=(row.get("episode_run_time") or [None])[0],
                            last_air_date=row.get("last_air_date"), status=row.get("status"),
                            seasons=row.get("number_of_seasons"), episodes=row.get("number_of_episodes"),
                            season_info=[{key: s.get(key) for key in ("name", "season_number", "air_date", "episode_count")}
                                         for s in row.get("seasons", [])])
        artwork = {"cover": self.art(row.get("poster_path"), "poster_sizes", 780),
                   "backdrop": self.art(row.get("backdrop_path"), "backdrop_sizes", 1280)}
        return metadata, artwork, f"https://www.themoviedb.org/{kind}/{identifier}"

    def season(self, identifier, number, language):
        row = self.get(f"tv/{int(identifier)}/season/{number}", language=language)
        episodes = [{"number": entry.get("episode_number"), "title": entry.get("name"),
                     "summary": entry.get("overview"), "image": self.art(entry.get("still_path"), "still_sizes", 300)}
                    for entry in row.get("episodes") or []]
        return self.art(row.get("poster_path"), "poster_sizes", 342), episodes

    def artwork(self, kind, identifier, language):
        images = self.get(f"{kind}/{int(identifier)}/images", include_image_language=f"{language.split('-')[0]},en,null")
        source = f"https://www.themoviedb.org/{kind}/{identifier}"
        choices = []
        for role, category, limit in (("cover", "poster", 780), ("backdrop", "backdrop", 1280)):
            for row in images.get(category + "s", [])[:8]:
                path = row.get("file_path")
                url = self.art(path, f"{category}_sizes", limit)
                if url:
                    choices.append({"url": url, "thumb": self.art(path, f"{category}_sizes", 300),
                                    "role": role, "width": row.get("width"), "height": row.get("height"),
                                    "source": source})
        return choices

    def test(self):
        self.get("configuration")


class ProviderService:
    def __init__(self, root, version):
        from .libretro import Libretro
        from .open_providers import TVmaze, Wikidata

        self.adapters = {adapter.name: adapter for adapter in (IGDB(), TMDB(), TVmaze(version), Wikidata(version), Libretro(root))}
        self.cache = {}
        self.thumbnails = {}
        self.cache_lock = threading.RLock()
        self.search_locks = {name: threading.Lock() for name in self.adapters}
        self.thumbnail_locks = {name: threading.Lock() for name in self.adapters}

    def available(self, kind, prefs):
        return [provider for provider in ordered(kind, prefs) if prefs.get(f"{provider}_enabled")]

    def adapter(self, kind, prefs, provider=None):
        available = self.available(kind, prefs)
        if provider is None and available:
            provider = available[0]
        if provider not in available:
            raise ProviderError("This provider is disabled or does not support the selected media type.")
        return self.adapters[provider]

    def clear(self):
        with self.cache_lock:
            self.cache.clear()
            self.adapters["wikidata"]._last_lookup = None
            self.thumbnails.clear()

    def search_one(self, provider, kind, query, year, platform, prefs, platform_id=None, strict_platform=False):
        adapter = self.adapter(kind, prefs, provider)
        platform_key = platform if provider == "libretro" else None
        key = (provider, kind, query.casefold(), prefs["language"], platform_key)
        with self.search_locks[provider]:
            with self.cache_lock:
                cached = self.cache.get(key)
            if cached and cached[0] > time.monotonic():
                rows = cached[1]
            else:
                args = (kind, query, prefs["language"])
                rows = adapter.search(*args, platform=platform) if provider == "libretro" else adapter.search(*args)
                rows = list({str(row["id"]): row for row in reversed(rows)}.values())[::-1]
                with self.cache_lock:
                    if len(self.cache) >= 64:
                        self.cache.pop(next(iter(self.cache)))
                    self.cache[key] = (time.monotonic() + 300, rows)

        def ranking(row):
            if provider == "igdb" and platform_id:
                matching = platform_id in row.get("platform_ids", [])
            else:
                matching = not platform or platform.lower() in row.get("platforms", "").lower()
            return not matching, bool(year and row.get("release_year") != year)

        if strict_platform and platform:
            rows = [row for row in rows if not ranking(row)[0]]
        return [row | {"provider": provider} for row in sorted(rows, key=ranking)]

    def search(self, kind, query, year, platform, prefs, platform_id=None, selector="preferred", strict_platform=False):
        choices = self.available(kind, prefs) if selector in {"preferred", "all"} else [selector]
        if not choices:
            raise ProviderError("Enable a provider for this media type in Settings.")
        errors, results = {}, []
        for provider in choices:
            try:
                rows = self.search_one(provider, kind, query, year, platform, prefs, platform_id, strict_platform)
                results.extend(rows)
                if rows and selector == "preferred":
                    break
            except (ProviderError, KeyError, TypeError, ValueError) as exc:
                errors[provider] = str(exc) if isinstance(exc, ProviderError) else "The provider response was invalid."
        if len(errors) == len(choices):
            raise ProviderError(" ".join(f"{PROVIDERS[key].name if key in PROVIDERS else key}: {value}"
                                         for key, value in errors.items()))
        return results, errors

    def thumbnail(self, adapter, url):
        with self.thumbnail_locks[adapter.name]:
            with self.cache_lock:
                existing = self.thumbnails.get(url)
            if existing and existing[0] > time.monotonic():
                return existing[1]
            raw = adapter.http.request("GET", url, image=True)
            from .images import encode
            encoded, _ = encode(io.BytesIO(raw), "thumbnail", {"image_quality": 78})
            with self.cache_lock:
                if len(self.thumbnails) >= 64:
                    self.thumbnails.pop(next(iter(self.thumbnails)))
                self.thumbnails[url] = (time.monotonic() + 300, encoded)
            return encoded

    def artwork(self, adapter, kind, identifier, language):
        if hasattr(adapter, "artwork"):
            return adapter.artwork(kind, identifier, language)
        _, images, source = adapter.details(kind, identifier, language)
        return [{"url": url, "thumb": url, "role": role, "source": source}
                for role, entries in (("cover", [images.get("cover")]), ("backdrop", [images.get("backdrop")]),
                                      ("screenshot", images.get("screenshots", [])))
                for url in entries if url and image_url_allowed(url)]

    def download(self, adapter, url):
        return io.BytesIO(adapter.http.request("GET", url, image=True))
