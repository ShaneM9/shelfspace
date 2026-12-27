import html
import re

from .providers import ProviderError, Transport, date_fields, image_url_allowed, names

from .version import version_for


def user_agent(version):
    return f"Shelfspace/{version or version_for('desktop')} (local media catalogue; https://github.com/ShaneM9/shelfspace)"


def text(value):
    return html.unescape(re.sub(r"<[^>]*>", " ", value or "")).strip()


def clean(fields):
    return {key: value for key, value in fields.items() if value not in (None, "", [], {})}


def poster(image, key):
    url = (image or {}).get(key)
    return url if url and image_url_allowed(url) else None


class TVmaze:
    name = "tvmaze"

    def __init__(self, version=None):
        self.http = Transport(self.name, 1, 1)
        self.user_agent = user_agent(version)

    def get(self, path, **params):
        return self.http.request("GET", f"https://api.tvmaze.com/{path}", params=params,
                                 headers={"User-Agent": self.user_agent})

    def test(self):
        self.get("search/shows", q="Shelfspace")

    def search(self, kind, query, language):
        rows = self.get("search/shows", q=query)
        return [{"id": str(show["id"]), "type": kind, "title": show["name"],
                 "desc": text(show.get("summary"))[:250], "thumb": poster(show.get("image"), "medium"),
                 **date_fields(show.get("premiered"))}
                for record in rows[:20] if (show := record.get("show")) and show.get("name")]

    def details(self, kind, identifier, language):
        show = self.get(f"shows/{int(identifier)}", **{"embed[]": ["cast", "seasons", "episodes"]})
        embedded = show.get("_embedded", {})
        seasons = embedded.get("seasons")
        episodes = embedded.get("episodes")
        network = show.get("network") or show.get("webChannel") or {}
        rating = (show.get("rating") or {}).get("average")
        metadata = clean({
            "title": show["name"], "description": text(show.get("summary")),
            "status": show.get("status"), "genres": ", ".join(show.get("genres") or []),
            "runtime_minutes": show.get("averageRuntime") or show.get("runtime"),
            "original_language": show.get("language"), "last_air_date": show.get("ended"),
            "community_rating": rating, "community_rating_scale": 10 if rating is not None else None,
            "production": network.get("name"), "cast": names([row.get("person") or {} for row in embedded.get("cast", [])[:20]]),
            "seasons": len(seasons) if seasons is not None else None,
            "episodes": len(episodes) if episodes is not None else None,
            "season_info": [{"name": row.get("name"), "season_number": row.get("number"),
                             "air_date": row.get("premiereDate"), "episode_count": row.get("episodeOrder")}
                            for row in seasons or []],
            **date_fields(show.get("premiered")),
        })
        return metadata, {"cover": poster(show.get("image"), "original")}, f"https://www.tvmaze.com/shows/{int(identifier)}"

    def season(self, identifier, number, language):
        rows = self.get(f"shows/{int(identifier)}/seasons")
        season = next((row for row in rows if row.get("number") == number), None)
        if not season:
            raise ProviderError("Season unavailable.")
        episodes = self.get(f"seasons/{int(season['id'])}/episodes")
        return poster(season.get("image"), "medium"), [
            {"number": row.get("number"), "title": row.get("name"), "summary": text(row.get("summary")),
             "image": poster(row.get("image"), "medium")} for row in episodes]

    def artwork(self, kind, identifier, language):
        source = f"https://www.tvmaze.com/shows/{int(identifier)}"
        rows = self.get(f"shows/{int(identifier)}/images")
        choices = []
        for row in rows:
            if row.get("type") != "poster":
                continue
            sizes = row.get("resolutions", {})
            image = sizes.get("original", {})
            url = image.get("url")
            if url and image_url_allowed(url):
                choices.append({"url": url, "thumb": poster({"preview": (sizes.get("medium") or image).get("url")}, "preview"),
                                "role": "cover", "width": image.get("width"), "height": image.get("height"),
                                "source": source, "credit": "TVmaze", "license": "See original image rights"})
            if len(choices) >= 12:
                break
        return choices


KIND_CLASSES = {"game": {"Q7889"}, "movie": {"Q11424"},
                "tv": {"Q5398426", "Q15416", "Q1259759", "Q526877"}}
PROPERTIES = {"P136": "genres", "P178": "developers", "P123": "publishers", "P57": "director",
              "P161": "cast", "P272": "production", "P407": "original_language", "P495": "country"}
EXTERNAL_IDS = {"P345": "IMDb", "P4947": "TMDB movie", "P4983": "TMDB TV", "P5794": "IGDB"}
WIKIMEDIA = "https://www.wikidata.org/w/api.php"
COMMONS = "https://commons.wikimedia.org/w/api.php"


def claim(entity, prop):
    return [value["value"] for row in entity.get("claims", {}).get(prop, [])
            if row.get("rank") != "deprecated" and (value := row.get("mainsnak", {}).get("datavalue"))
            and "value" in value]


def ids(entity, prop):
    return [value["id"] for value in claim(entity, prop) if isinstance(value, dict)
            and re.fullmatch(r"Q[1-9]\d*", value.get("id", ""))]


def entity_date(entity):
    values = []
    for item in claim(entity, "P577") + claim(entity, "P580"):
        match = re.fullmatch(r"\+(\d{4})-(\d{2})-(\d{2})T.*", item.get("time", ""))
        if match and item.get("precision", 0) >= 9:
            year, month, day = match.groups()
            values.append((int(year), f"{year}-{month}-{day}" if item["precision"] >= 11 and month != "00" and day != "00" else None))
    if not values:
        return {}
    year, date = min(values, key=lambda row: (row[0], row[1] is None, row[1] or ""))
    return clean({"release_year": year, "release_date": date})


def language_code(language):
    return language.split("-", 1)[0]


class Wikidata:
    name = "wikidata"
    _last_lookup = None

    def __init__(self, version=None):
        self.http = Transport(self.name, 1, 1)
        self.user_agent = user_agent(version)

    def get(self, endpoint, **params):
        response = self.http.request("GET", endpoint, params=params | {"format": "json", "maxlag": 5},
                                     headers={"User-Agent": self.user_agent})
        if "error" in response:
            raise ProviderError("Wikimedia is temporarily unable to serve this request.")
        return response

    def test(self):
        self.entities(["Q42"], "en", "labels")

    def entities(self, identifiers, language, props):
        identifiers = list(dict.fromkeys(identifiers))[:50]
        if not identifiers:
            return {}
        return self.get(WIKIMEDIA, action="wbgetentities", ids="|".join(identifiers),
                        languages=f"{language}|en" if language != "en" else "en", props=props).get("entities", {})

    @staticmethod
    def label(entity, language, fallback=None):
        labels = entity.get("labels", {})
        return (labels.get(language) or labels.get("en") or {}).get("value", fallback)

    def lookup(self, query, lang):
        # Movie and TV classification uses the same hit list. ProviderService serialises searches.
        import time
        key = (query.casefold(), lang)
        if self._last_lookup and self._last_lookup[0] == key and self._last_lookup[1] > time.monotonic():
            return self._last_lookup[2]
        hits = self.get(WIKIMEDIA, action="wbsearchentities", search=query, language=lang, limit=20).get("search", [])
        records = self.entities([row["id"] for row in hits], lang, "claims")
        types = {cls for entity in records.values() for cls in ids(entity, "P31")}
        parents = self.entities(sorted(types - set.union(*KIND_CLASSES.values())), lang, "claims")
        self._last_lookup = key, time.monotonic() + 300, (hits, records, parents)
        return hits, records, parents

    def search(self, kind, query, language):
        lang = language_code(language)
        hits, records, parents = self.lookup(query, lang)
        eligible = []
        for row in hits:
            item = records.get(row["id"], {})
            classes = set(ids(item, "P31"))
            related = classes | {parent for cls in classes for parent in ids(parents.get(cls, {}), "P279")}
            if related & KIND_CLASSES[kind]:
                eligible.append((row, item))
        platforms = self.entities([platform for _, item in eligible for platform in ids(item, "P400")], lang, "labels")
        return [{"id": row["id"], "title": row["label"], "type": kind,
                 "desc": row.get("description", ""), "thumb": None,
                 "platforms": ", ".join(filter(None, (self.label(platforms.get(key, {}), lang)
                                                       for key in ids(item, "P400")))),
                 **entity_date(item)} for row, item in eligible if row.get("label")]

    def details(self, kind, identifier, language):
        lang = language_code(language)
        item = self.entities([identifier], lang, "labels|claims").get(identifier, {})
        title = self.label(item, lang)
        if not title:
            raise ProviderError("This item has no title in your preferred language or English.")
        properties = {"P136", "P407"}
        properties |= {"P178", "P123", "P400"} if kind == "game" else {"P57", "P161", "P272", "P495"}
        linked = self.entities([linked_id for prop in sorted(properties) for linked_id in ids(item, prop)[:12]],
                               lang, "labels")
        metadata = {"title": title, **entity_date(item)}
        for prop in sorted(properties):
            if prop == "P400":
                continue
            labels = [self.label(linked.get(key, {}), lang) for key in ids(item, prop)[:12]]
            metadata[PROPERTIES[prop]] = ", ".join(dict.fromkeys(label for label in labels if label))
        if kind == "game":
            metadata["platform_releases"] = [{"platform": self.label(linked.get(key, {}), lang)}
                                             for key in ids(item, "P400") if self.label(linked.get(key, {}), lang)]
        runtime = claim(item, "P2047")
        if runtime and kind != "game" and runtime[0].get("unit", "").endswith("/Q7727"):
            try:
                metadata["runtime_minutes"] = max(0, int(float(runtime[0]["amount"])))
            except (ValueError, KeyError):
                pass
        original = claim(item, "P1476")
        if original and isinstance(original[0], dict):
            metadata["original_title"] = original[0].get("text")
        metadata["external_ids"] = {name: values[0] for prop, name in EXTERNAL_IDS.items()
                                    if (values := claim(item, prop))}
        return clean(metadata), {}, f"https://www.wikidata.org/wiki/{identifier}"

    def artwork(self, kind, identifier, language):
        item = self.entities([identifier], language_code(language), "claims").get(identifier, {})
        filenames = list(dict.fromkeys(name for prop in ("P3383", "P18") for name in claim(item, prop)
                                      if isinstance(name, str) and re.search(r"\.(png|jpg|jpeg|webp)$", name, re.I)))[:6]
        if not filenames:
            return []
        pages = self.get(COMMONS, action="query", titles="|".join(f"File:{name}" for name in filenames),
                         prop="imageinfo", iiprop="url|size|extmetadata", iiurlwidth=1000).get("query", {}).get("pages", {})
        choices = []
        for page in pages.values():
            for info in page.get("imageinfo", [])[:1]:
                meta = info.get("extmetadata", {})
                def value(key):
                    return (meta.get(key) or {}).get("value")
                license_name = value("LicenseShortName") or ""
                license_url = value("LicenseUrl") or ""
                if not re.fullmatch(r"CC (?:BY(?:-SA)? [1-4]\.0|0 1\.0)|Public domain", license_name, re.I):
                    continue
                if value("Restrictions"):
                    continue
                if license_url.startswith("http://creativecommons.org/"):
                    license_url = "https://" + license_url.removeprefix("http://")
                if license_name.lower() != "public domain" and not license_url.startswith("https://creativecommons.org/"):
                    continue
                url = info.get("thumburl") or info.get("url")
                source = info.get("descriptionurl") or ""
                if not url or not image_url_allowed(url) or not source.startswith("https://commons.wikimedia.org/wiki/File:"):
                    continue
                credit = text(value("Artist")) or text(value("Credit")) or None
                if license_name.upper().startswith("CC BY") and not credit:
                    continue
                choices.append({"url": url, "thumb": url, "role": "cover",
                                "width": info.get("thumbwidth") or info.get("width"),
                                "height": info.get("thumbheight") or info.get("height"),
                                "license": license_name, "license_url": license_url,
                                "source": source, "credit": credit})
        return choices
