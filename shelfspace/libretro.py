import hashlib
import re
import sqlite3
import threading
import unicodedata
from contextlib import closing
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import quote

from .providers import ProviderError, Transport

SOURCE = "https://github.com/libretro/libretro-database"
RAW = "https://raw.githubusercontent.com/libretro/libretro-database/master/metadat/no-intro/"
PLATFORMS = {
    "Atari 2600": "Atari - 2600",
    "NES": "Nintendo - Nintendo Entertainment System",
    "SNES": "Nintendo - Super Nintendo Entertainment System",
    "Nintendo 64": "Nintendo - Nintendo 64",
    "Game Boy": "Nintendo - Game Boy",
    "Game Boy Color": "Nintendo - Game Boy Color",
    "Game Boy Advance": "Nintendo - Game Boy Advance",
    "Nintendo DS": "Nintendo - Nintendo DS",
    "Sega Master System": "Sega - Master System - Mark III",
    "Sega Mega Drive / Genesis": "Sega - Mega Drive - Genesis",
    "Sega Game Gear": "Sega - Game Gear",
}


def normalise(name):
    folded = unicodedata.normalize("NFKD", name).casefold()
    plain = "".join(char for char in folded if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w]+", " ", plain).split())


def parse_catalogue(content, platform):
    fields = None
    releases = {}
    for line in content.decode("utf-8-sig").splitlines():
        line = line.strip()
        if line == "game (":
            fields = {}
        elif fields is not None and line == ")":
            original = fields.get("name")
            if original:
                base = re.split(r"\s+\(", original, maxsplit=1)[0]
                title = base
                article = re.search(r", (The|A|An)$", base)
                if article:
                    title = f"{article[1]} {base[:article.start()]}"
                identifier = hashlib.sha256(f"{platform}\0{original}".encode()).hexdigest()[:32]
                releases[identifier] = (identifier, platform, title, original, normalise(title),
                                        fields.get("region"), fields.get("language"))
            fields = None
        elif fields is not None:
            match = re.fullmatch(r'(name|region|language) "(.{1,500})"', line)
            if match:
                fields[match[1]] = match[2]
    if not releases:
        raise ProviderError("The Libretro catalogue did not contain any valid releases.")
    return releases.values()


class Libretro:
    name = "libretro"

    def __init__(self, root):
        self.path = Path(root) / "libretro-catalogue.sqlite3"
        self.http = Transport(self.name, 1, 1)
        self.refresh_lock = threading.Lock()

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return closing(connection)

    def status(self):
        if not self.path.is_file():
            return {"count": 0, "updated": None, "bytes": 0}
        with self.connect() as connection:
            count = connection.execute("SELECT COUNT(*) FROM releases").fetchone()[0]
            updated = connection.execute("SELECT MAX(checked_at) FROM catalogues").fetchone()[0]
        return {"count": count, "updated": updated, "bytes": self.path.stat().st_size}

    def test(self):
        if not self.status()["count"]:
            raise ProviderError("Select a platform and download its Libretro index to search it offline.")

    def refresh(self, platform):
        if platform not in PLATFORMS:
            raise ProviderError("Select a supported Libretro platform.")
        with self.refresh_lock, self.connect() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS catalogues (
                    platform TEXT PRIMARY KEY, etag TEXT, modified TEXT, checked_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS releases (
                    id TEXT PRIMARY KEY, platform TEXT NOT NULL, title TEXT NOT NULL,
                    alternate TEXT NOT NULL, normalized TEXT NOT NULL, region TEXT, language TEXT
                );
                CREATE INDEX IF NOT EXISTS libretro_platform_title ON releases(platform, normalized);
                CREATE INDEX IF NOT EXISTS libretro_title ON releases(normalized);
            """)
            previous = connection.execute("SELECT * FROM catalogues WHERE platform = ?", (platform,)).fetchone()
            headers = {}
            if previous:
                if previous["etag"]:
                    headers["If-None-Match"] = previous["etag"]
                if previous["modified"]:
                    headers["If-Modified-Since"] = previous["modified"]
            url = RAW + quote(PLATFORMS[platform], safe="") + ".dat"
            content, response_headers = self.http.request("GET", url, headers=headers, catalogue=True)
            stamp = datetime.now(timezone.utc).isoformat(timespec="minutes")
            with connection:
                if content is None:
                    if previous is None:
                        raise ProviderError("Libretro returned an empty catalogue.")
                    connection.execute("UPDATE catalogues SET checked_at = ? WHERE platform = ?", (stamp, platform))
                else:
                    releases = parse_catalogue(content, platform)
                    connection.execute("DELETE FROM releases WHERE platform = ?", (platform,))
                    connection.executemany("INSERT INTO releases VALUES (?, ?, ?, ?, ?, ?, ?)", releases)
                    connection.execute("INSERT OR REPLACE INTO catalogues VALUES (?, ?, ?, ?)",
                                       (platform, response_headers.get("ETag"), response_headers.get("Last-Modified"), stamp))
            return self.status()

    def search(self, kind, query, language, platform=None):
        self.test()
        query = normalise(query)
        if not query:
            return []
        exact_platform = platform if platform in PLATFORMS else None
        where = " WHERE platform = ?" if exact_platform else ""
        with self.connect() as connection:
            records = connection.execute(
                "SELECT * FROM releases" + where, (exact_platform,) if exact_platform else ()).fetchall()
        matches = []
        for row in records:
            name = row["normalized"]
            if query in name or query in normalise(row["alternate"]):
                rank = 2 if name == query else 1
            else:
                rank = SequenceMatcher(None, query, name, autojunk=False).ratio()
                if len(query) < 4 or rank < .64:
                    continue
            matches.append((rank, row))
        matches.sort(key=lambda pair: (-pair[0], pair[1]["title"], pair[1]["alternate"]))
        return [{"id": row["id"], "title": row["title"], "original": row["alternate"],
                 "type": kind, "platforms": row["platform"], "region": row["region"], "thumb": None}
                for _, row in matches[:20]]

    def details(self, kind, identifier, language):
        self.test()
        with self.connect() as connection:
            row = connection.execute("SELECT * FROM releases WHERE id = ?", (identifier,)).fetchone()
        if row is None:
            raise ProviderError("This release is unavailable in the local Libretro catalogue.")
        metadata = {"title": row["title"], "original_title": row["alternate"],
                    "platform_releases": [{"platform": row["platform"], "region": row["region"]}]}
        if row["language"]:
            metadata["original_language"] = row["language"]
        return metadata, {}, SOURCE

    def artwork(self, kind, identifier, language):
        return []
