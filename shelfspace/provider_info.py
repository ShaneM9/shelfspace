from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    description: str
    types: tuple
    fields: str
    artwork: str
    website: str
    license: str
    license_url: str
    credentials: tuple = ()
    blocked: str = ""


ALL_TYPES = ("game", "movie", "tv")
CC_BY_SA_4 = "https://creativecommons.org/licenses/by-sa/4.0/"
PROVIDERS = {
    "tvmaze": ProviderInfo("TVmaze", "Public television catalogue", ("tv",),
                           "Premiere, description, status, genres, rating, runtime, networks, cast, seasons and episodes",
                           "Posters", "https://www.tvmaze.com/api", "CC BY-SA 4.0", CC_BY_SA_4),
    "wikidata": ProviderInfo("Wikidata", "Open structured metadata", ALL_TYPES,
                             "Release dates, genres, credits, platforms, runtime, countries, languages and external IDs",
                             "Individually licensed Wikimedia Commons files", "https://www.wikidata.org/",
                             "CC0 1.0", "https://creativecommons.org/publicdomain/zero/1.0/"),
    "libretro": ProviderInfo("Libretro", "Locally indexed retro game releases", ("game",),
                             "Release title, region, alternate spelling and platform",
                             "Artwork access pending permission", "https://github.com/libretro/libretro-database",
                             "CC BY-SA 4.0", CC_BY_SA_4),
    "igdb": ProviderInfo("IGDB", "Optional enhanced videogame data", ("game",),
                         "Release dates, credits, genres, series, description, ratings and links",
                         "Covers, backdrops, screenshots", "https://www.igdb.com/",
                         "IGDB and Twitch developer terms", "https://api-docs.igdb.com/",
                         ("client_id", "client_secret")),
    "tmdb": ProviderInfo("TMDB", "Optional enhanced film and television data", ("movie", "tv"),
                         "Release dates, description, runtime, credits, seasons, genres and ratings",
                         "Posters and backdrops", "https://www.themoviedb.org/",
                         "TMDB API terms", "https://www.themoviedb.org/api-terms-of-use", ("token",)),
    "launchbox": ProviderInfo("LaunchBox", "Videogame metadata catalogue", ("game",), "Catalogue metadata",
                              "Pending permission", "https://gamesdb.launchbox-app.com/", "Pending permission",
                              "https://gamesdb.launchbox-app.com/",
                              blocked="Third-party catalogue and artwork use permission has not been established."),
}
DEFAULT_ORDERS = {"game": ("libretro", "wikidata", "igdb"), "movie": ("wikidata", "tmdb"),
                  "tv": ("tvmaze", "wikidata", "tmdb")}


def ordered(kind, prefs):
    supported = DEFAULT_ORDERS[kind]
    configured = prefs.get(f"provider_order_{kind}", ())
    return tuple(dict.fromkeys(key for key in (*configured, *supported) if key in supported))
