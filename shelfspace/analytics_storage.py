"""Storage measurements and illustrative video projections."""
import math
import os
import re
import stat
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Thread

from .config import ROLES

PROFILES = {"saver": ("Space saver", 4), "balanced": ("Balanced HD", 8),
            "high": ("High quality HD", 15), "bluray": ("Blu-ray quality", 35), "custom": ("Custom", 8)}


@dataclass(frozen=True)
class Assumptions:
    profile: str = "balanced"
    bitrate: float = 8
    movie_minutes: int = 105
    episode_minutes: int = 42
    episodes: int = 10
    free_percent: int = 20
    extras_percent: int = 0
    estimate_missing: bool = False

    @classmethod
    def parse(cls, args):
        def number(key, default, lower, upper, kind=int):
            value = args.get(key, default, type=kind)
            return max(lower, min(upper, value)) if math.isfinite(value) else default

        profile = args.get("quality", "balanced")
        if profile not in PROFILES:
            profile = "balanced"
        bitrate = number("bitrate", 8, .5, 250, float) if profile == "custom" else PROFILES[profile][1]
        return cls(profile, bitrate, number("movie_minutes", 105, 1, 600),
                   number("episode_minutes", 42, 1, 240), number("episodes", 10, 1, 1000),
                   number("free_percent", 20, 0, 80), number("extras_percent", 0, 0, 100),
                   args.get("estimate_missing") == "yes")


def positive(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def selected_seasons(scope, selection):
    if scope not in ("Individual season", "Multiple seasons"):
        return None
    selection = re.sub(r"(?i)\bseasons?\b", "", selection or "").strip()
    if not re.fullmatch(r"\d{1,3}(?:\s*[-–]\s*\d{1,3})?(?:\s*,\s*\d{1,3}(?:\s*[-–]\s*\d{1,3})?)*", selection):
        return None
    numbers = set()
    for part in selection.split(","):
        ends = [int(value) for value in re.findall(r"\d+", part)]
        if len(ends) == 2 and ends[1] < ends[0]:
            return None
        numbers.update(range(ends[0], ends[-1] + 1))
    return numbers if scope == "Multiple seasons" or len(numbers) == 1 else None


def television_ownership(rows):
    first = rows[0]
    if any(row.scope == "Complete series" for row in rows):
        return positive(first.seasons), positive(first.episodes)
    season_numbers = set()
    saved_counts = {}
    for row in rows:
        saved = getattr(row, "saved_seasons", {})
        scope = "Individual season" if row.scope == "Season" else row.scope
        numbers = selected_seasons(scope, row.selection)
        if numbers is None and not saved:
            return None, None
        season_numbers.update(numbers or ())
        for key, count in saved.items():
            season_numbers.add(int(key))
            if positive(count):
                saved_counts[int(key)] = count
    episode_counts = {}
    for season in first.season_info or []:
        if isinstance(season, dict) and isinstance(season.get("season_number"), int):
            episode_counts[season["season_number"]] = positive(season.get("episode_count"))
    episode_counts.update(saved_counts)
    known = all(episode_counts.get(number) for number in season_numbers)
    return len(season_numbers), sum(episode_counts[number] for number in season_numbers) if known else None


def project(rows, assumptions=None, unique=True):
    assumptions = assumptions or Assumptions()
    titles = defaultdict(list)
    by_format = defaultdict(int)
    assumed_by_format = defaultdict(int)
    result = {kind: dict(total=0, known=0, estimated=0, minutes=None, bytes=None,
                         known_minutes=None, seasons=None, episodes=None, season_coverage=0, episode_coverage=0)
              for kind in ("movie", "tv")}

    def add(name, value, bucket):
        bucket[name] = (bucket[name] or 0) + value

    for row in rows:
        titles[row.title_id if unique else row.id].append(row)
    for copies in titles.values():
        row = copies[0]
        bucket = result[row.media_type]
        bucket["total"] += 1
        duration = positive(row.runtime_minutes)
        if row.media_type == "tv":
            seasons, episodes = television_ownership(copies)
            if seasons is not None:
                add("seasons", seasons, bucket)
                bucket["season_coverage"] += 1
            if episodes is not None:
                add("episodes", episodes, bucket)
                bucket["episode_coverage"] += 1
            known = duration is not None and episodes is not None
            minutes = (duration or assumptions.episode_minutes) * (episodes or assumptions.episodes)
        else:
            known = duration is not None
            minutes = duration or assumptions.movie_minutes
        if known:
            bucket["known"] += 1
            add("known_minutes", minutes, bucket)
        elif assumptions.estimate_missing:
            bucket["estimated"] += 1
        else:
            continue
        byte_count = round(minutes * 60 * assumptions.bitrate * 1_000_000 / 8)
        add("bytes", byte_count, bucket)
        add("minutes", minutes, bucket)
        formats = {copy.format or "Unspecified" for copy in copies}
        format_label = formats.pop() if len(formats) == 1 else "Multiple formats"
        by_format[format_label] += byte_count
        if not known:
            assumed_by_format[format_label] += byte_count

    total = sum(bucket["bytes"] or 0 for bucket in result.values()) or None
    capacity = math.ceil(total * (100 + assumptions.extras_percent) / (100 - assumptions.free_percent)) if total else None
    return dict(media=result, total=total, capacity=capacity, formats=sorted(by_format.items()),
                assumed_by_format=dict(assumed_by_format))


DATA_GROUPS = {
    "Database": ("Persistent user data", ("shelfspace.sqlite3",)),
    "SQLite auxiliary files": ("Temporary and regenerable", ("shelfspace.sqlite3-wal", "shelfspace.sqlite3-shm", "shelfspace.sqlite3-journal")),
    "Covers": ("Persistent user data", (ROLES["cover"],)),
    "Thumbnails": ("Temporary and regenerable", (ROLES["thumbnail"],)),
    "Backdrops": ("Persistent user data", (ROLES["backdrop"],)),
    "Screenshots": ("Persistent user data", (ROLES["screenshot"],)),
    "List artwork": ("Persistent user data", (ROLES["list"],)),
    "Platform logos": ("Persistent user data", (ROLES["logo"],)),
    "Metadata catalogues": ("Temporary and regenerable", ("libretro-catalogue.sqlite3",)),
    "Temporary files and caches": ("Temporary and regenerable", ("temporary", "cache")),
    "Logs": ("Persistent user data", ("shelfspace.log", "shelfspace.log.1", "shelfspace.log.2", "shelfspace.log.3")),
    "Backups": ("Backup storage", ("backups",)),
}


def measure_storage(root, executable=None):
    seen_dirs, seen_files = set(), set()
    skipped = 0

    def measure(path):
        nonlocal skipped
        try:
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                skipped += 1
                return 0
            identity = (info.st_dev, info.st_ino) if info.st_ino else path
            if stat.S_ISREG(info.st_mode) and identity not in seen_files:
                seen_files.add(identity)
                return info.st_size
            if stat.S_ISDIR(info.st_mode) and identity not in seen_dirs:
                seen_dirs.add(identity)
                with os.scandir(path) as children:
                    return sum(measure(Path(child.path)) for child in children)
        except FileNotFoundError:
            pass
        except OSError:
            skipped += 1
        return 0

    rows = [{"label": name, "group": group, "bytes": sum(measure(root / location) for location in locations)}
            for name, (group, locations) in DATA_GROUPS.items()]
    if executable:
        rows.append({"label": "Packaged executable", "group": "Installation", "bytes": measure(executable)})
    return dict(rows=rows, total=sum(row["bytes"] for row in rows), skipped=skipped,
                measured_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))


class StorageAnalysis:
    """A separate short-lived cache with a single background filesystem scan."""
    def __init__(self, root):
        self.root = root
        self.executable = Path(sys.executable) if getattr(sys, "frozen", False) else None
        self.lock = Lock()
        self.result = None
        self.pending = False
        self.expires = 0

    def snapshot(self, refresh=False):
        with self.lock:
            if not self.pending and (refresh or time.monotonic() >= self.expires):
                self.pending = True
                Thread(target=self._measure, daemon=True).start()
            return dict(result=self.result, pending=self.pending)

    def _measure(self):
        result = None
        try:
            result = measure_storage(self.root, self.executable)
        finally:
            with self.lock:
                self.result = result or self.result
                self.pending = False
                self.expires = time.monotonic() + 300
