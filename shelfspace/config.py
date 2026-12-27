import os
from pathlib import Path

from .editions import EDITIONS, Edition

PLATFORMS = (
    "Atari 2600|Commodore 64|ZX Spectrum|Amiga|NES|SNES|Nintendo 64|GameCube|Wii|Wii U|"
    "Nintendo Switch|Game Boy|Game Boy Color|Game Boy Advance|Nintendo DS|Nintendo 3DS|"
    "Sega Master System|Sega Mega Drive / Genesis|Sega Saturn|Sega Dreamcast|Sega Game Gear|"
    "PlayStation|PlayStation 2|PlayStation 3|PlayStation 4|PlayStation 5|PSP|PlayStation Vita|"
    "Xbox|Xbox 360|Xbox One|Xbox Series X/S|PC|Arcade|Other"
).split("|")
FORMATS = ("Physical", "Digital", "VHS", "Betamax", "LaserDisc", "Video CD", "DVD",
           "Blu-ray", "HD-DVD", "4K Ultra HD Blu-ray", "Other")
RATIOS = {"SNES": 1.38, "Nintendo 64": 1.38, "Game Boy": 1, "PlayStation": 1,
          "Sega Dreamcast": 1.08, "Nintendo Switch": .61, "LaserDisc": 1, "VHS": .58}
DEFAULTS = {
    "ignore_title_article": True, "igdb_native_artwork": True, "tmdb_native_artwork": True,
    "progress_indicators": "both", "blade_artwork": "collage",
    "startup": "home", "sort": "title", "view": "shelf", "currency": "GBP", "language": "en",
    "confirm": True, "accent": "#8B5CF6", "cover_size": "medium", "motion": True,
    "shelf_edges": True, "labels": True, "ratings": False, "formats": True, "hide_empty": True, "list_ownership": True,
    "keep_orphan_titles": True, "image_quality": 82, "high_res": False, "backdrops": False, "screenshots": False,
    "screenshot_limit": 5, "igdb_enabled": False, "tmdb_enabled": False,
    "tvmaze_enabled": True, "wikidata_enabled": True, "libretro_enabled": True,
}
CATEGORY_LABELS = {"sports": "Sports & Events", "music": "Artists"}
COLLECTIONS = {"game": "Games", "movie": "Movies", "tv": "TV", "sports": "Sports", "music": "Music"}
TYPES = COLLECTIONS | {"screen": "All"}
FAVOURITES = {"game": "Game Favourites", "movie": "Movie Favourites", "tv": "TV Favourites",
              "sports": "Sports Favourites", "music": "Music Favourites"}
ROLES = {"cover": "covers", "thumbnail": "thumbnails", "backdrop": "backdrops",
         "screenshot": "screenshots", "logo": "platform-logos", "list": "list-artwork"}


def data_directory(edition: Edition = Edition.DESKTOP):
    folder = EDITIONS[edition].data_folder
    override = os.environ.get("SHELFSPACE_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / folder
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / folder
