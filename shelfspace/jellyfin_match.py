"""Deterministic discovery index and per-copy decisions, independent of playback."""
from collections import defaultdict
from difflib import SequenceMatcher

from sqlalchemy.orm import joinedload, selectinload

from .libretro import normalise
from .models import DigitalMatch, DigitalMedia, Item, Title, db
from .seasons import season_counts

LABELS = {"available": "Digitally available", "partial": "Partially available",
          "unknown": "Linked · coverage unknown", "review": "Review match",
          "missing": "No longer accessible", "none": "No association"}
ROOTS = ("Movie", "Series", "MusicVideo", "Video")


def normal(value):
    return normalise((value or "").replace("_", " "))


def keys(name, original):
    return {normal(name), normal(original)} - {"", "untitled"}


def identifiers(title):
    result = defaultdict(set)
    for row in title.external:
        namespace = row.source_kind
        if namespace not in ("movie", "tv"):
            continue
        if row.provider.lower() in ("tmdb", "tvdb", "imdb"):
            result[namespace, row.provider.lower()].add(row.provider_id.lower())
        for key, value in (row.identifiers or {}).items():
            kind = {"TMDB movie": "movie", "TMDB TV": "tv"}.get(key, namespace)
            provider = key.split(" ")[0].lower()
            if value and provider in ("tmdb", "tvdb", "imdb"):
                result[kind, provider].add(str(value).lower())
    return result


class Index:
    def __init__(self, rows):
        self.media = {}
        self.names = defaultdict(set)
        self.words = defaultdict(set)
        self.external = defaultdict(set)
        for row in rows:
            self.media[row.id] = row
            for name in keys(row.title, row.info["original"]):
                self.names[name].add(row.id)
                for word in name.split():
                    if len(word) >= 4:
                        self.words[word].add(row.id)
            kind = {"Movie": "movie", "Series": "tv"}.get(row.kind)
            if kind:
                for provider, value in row.info["providers"].items():
                    self.external[kind, provider, value].add(row.id)

    def suggest(self, title, rejected):
        allowed = {"movie": ("Movie",), "tv": ("Series",)}.get(title.media_type, ROOTS)
        names = keys(title.title, title.original_title)
        ids = identifiers(title)
        strong, exact, review = set(), set(), set()
        pool = set()
        for (kind, provider), values in ids.items():
            for value in values:
                pool.update(self.external.get((kind, provider, value), ()))
        for name in names:
            pool.update(self.names.get(name, ()))
            for word in name.split():
                others = self.words.get(word, ())
                if len(others) <= 30:
                    pool.update(others)
        for key in pool.difference(rejected):
            other = self.media[key]
            if other.kind not in allowed:
                continue
            ns = {"Movie": "movie", "Series": "tv"}.get(other.kind)
            common = [(ids[ns, p], v) for p, v in other.info["providers"].items() if (ns, p) in ids]
            same = any(v in values for values, v in common)
            conflict = any(values != {v} for values, v in common)
            if ids and not any(kind == ns for kind, provider in ids):
                conflict = True
            candidates = keys(other.title, other.info["original"])
            if same and not conflict:
                strong.add(key)
            elif (names & candidates and other.year and title.release_year == other.year and not conflict):
                exact.add(key)
            elif (same or names & candidates or any(SequenceMatcher(None, a, b).ratio() >= .76
                                                   for a in names for b in candidates)):
                review.add(key)
        best = strong or exact
        if len(best) == 1:
            return {next(iter(best)): "Provider ID" if strong else "Title and year"}, []
        return {}, (sorted(best) + sorted(review))[:20]


def coverage(item, series, children):
    """Count distinct numbered regular episodes, never assume an empty series is complete."""
    expected = season_counts(item)
    seen = defaultdict(set)
    uncertain = set()
    special = unknown = 0
    season_map = {r.id: r.info["index"] for r in children if r.kind == "Season" and r.info["index"] is not None}
    for row in children:
        info = row.info
        if row.kind == "Season":
            if info["index"] and info["index"] <= 999:
                seen[info["index"]]
            continue
        if row.kind != "Episode":
            continue
        n, first, last = info["season"], info["index"], info["end"]
        if info.get("season_id") and info["season_id"] in season_map:
            assigned = season_map[info["season_id"]]
            if n is None:
                n = assigned
            elif n != assigned:
                unknown += 1
                continue
        if n == 0:
            special += 1
        elif (not n or n > 999 or not first or first > 5000 or
              (last is not None and not first <= last <= min(first + 100, 5000))):
            unknown += 1
        else:
            seen[n].update(range(first, (last or first) + 1))
    for n, numbers in seen.items():
        if not expected.get(n) or max(numbers, default=0) > expected[n]:
            uncertain.add(n)
    order = series.info["order"].lower()
    compatible = order in ("", "aired", "official") and not unknown and not uncertain
    comparable = bool(expected) and all(expected.values()) and compatible
    counts = []
    for n in sorted(set(seen) | set(expected)):
        count = len(seen[n])
        total = expected.get(n) if compatible else None
        counts.append(f"S{n} · {count}/{total}" if total else f"S{n} · {count} discovered")
    if special:
        counts.append(f"Specials · {special}")
    if unknown:
        counts.append(f"Other numbering · {unknown}")
    regular = sum(map(len, seen.values()))
    state = "unknown"
    if not regular and not special and not unknown:
        counts = ["No accessible episodes discovered"] + counts
    if regular and comparable:
        state = "available" if regular == sum(expected.values()) else "partial"
    return state, counts or ["No accessible episodes discovered"]


def decide(item, previous, index, linked, children, config, decision):
    # All identifiers are scoped to one immutable server/user pair. Disconnect
    # clears the entire namespace before a different identity can be configured.
    saved = previous.details if previous else {}
    rejected = saved.get("rejected", [])
    links, suggestions = decision
    summary, states = [], set()
    for key, method in links.items():
        row = index.media.get(key) or linked.get(key)
        if not row:
            old = next((s for s in saved.get("summary", []) if s["id"] == key), {})
            summary.append(dict(id=key, title=old.get("title", "Previous link"), method=method,
                                note="Not returned or library excluded", state="missing", seasons=[]))
            states.add("missing")
            continue
        state, seasons = "available", []
        if row.kind == "Series":
            state, seasons = coverage(item, row, children.get(key, ()))
        elif row.kind == "Season" or item.title.media_type == "tv":
            state = "unknown"
        states.add(state)
        versions = row.info["versions"]
        note = " · ".join(filter(None, [row.kind, str(row.year or ""), config["libraries"].get(row.library),
                                        f"{versions} versions" if versions and versions > 1 else None]))
        summary.append(dict(id=key, title=row.title, method=method, note=note, state=state, seasons=seasons))
    if not states:
        state = "review" if suggestions else "none"
    elif len(states) == 1:
        state = next(iter(states))
    else:
        state = "partial" if "available" in states or "partial" in states else "unknown"
    return dict(item_id=item.id, state=state, details=dict(links=links, rejected=rejected,
                summary=summary, suggestions=suggestions))


def rebuild(config, only=None):
    current = db.select(DigitalMedia).where(DigitalMedia.kind.in_(ROOTS))
    # Confirming a particular recording needs only the linked rows.
    if only is not None:
        previous = db.session.get(DigitalMatch, only)
        if previous and previous.details.get("links"):
            current = current.where(DigitalMedia.id.in_(previous.details["links"]))
    index = Index(db.session.scalars(current.execution_options(yield_per=500)))
    query = (db.select(Item).join(Title).where(Title.media_type != "game")
             .options(joinedload(Item.title).joinedload(Title.tv), joinedload(Item.title).selectinload(Title.external)))
    if only is not None:
        query = query.where(Item.id == only)
    for group in db.session.scalars(query.execution_options(yield_per=300)).partitions(300):
        ids = [item.id for item in group]
        prior = {m.item_id: m for m in db.session.scalars(db.select(DigitalMatch).where(DigitalMatch.item_id.in_(ids)))}
        decisions = {}
        extra = set()
        series = set()
        for item in group:
            saved = prior[item.id].details if item.id in prior else {}
            links = saved.get("links", {})
            # Never silently swap a missing link for a different recording.
            if links and ("Manual" in links.values() or not links.keys() <= index.media.keys()):
                decisions[item.id] = links, []
            else:
                decisions[item.id] = index.suggest(item.title, saved.get("rejected", []))
            links = decisions[item.id][0]
            for key in links:
                if key not in index.media:
                    extra.add(key)
                elif index.media[key].kind == "Series":
                    series.add(key)
        linked = {}
        for start in range(0, len(extra), 500):
            for row in db.session.scalars(db.select(DigitalMedia).where(DigitalMedia.id.in_(sorted(extra)[start:start+500]))):
                linked[row.id] = row
        children = defaultdict(list)
        if series:
            for row in db.session.execute(db.select(DigitalMedia.id, DigitalMedia.series, DigitalMedia.kind, DigitalMedia.info)
                                          .where(DigitalMedia.series.in_(series))):
                children[row.series].append(row)
        results = [decide(item, prior.get(item.id), index, linked, children, config, decisions[item.id]) for item in group]
        db.session.execute(db.delete(DigitalMatch).where(DigitalMatch.item_id.in_(ids)))
        db.session.execute(db.insert(DigitalMatch), results)
