"""Personal consumption state, independent of ownership and provider metadata."""
from datetime import date

from .models import now

LEGACY_OPTIONS = {
    "sports": ("In Progress", "Rewatching"),
    "music": ("In Progress",),
    "game": ("Unplayed", "Playing", "Completed", "On hold", "Abandoned", "Replaying"),
    "movie": ("Unwatched", "Watching", "Watched", "On hold", "Dropped", "Rewatching"),
    "tv": ("Unwatched", "Watching", "Up to date", "Completed", "On hold", "Dropped", "Rewatching"),
}
STATUS_OPTIONS = {
    "sports": ("Unwatched", "Watching", "Watched"),
    "music": ("Not listened", "Listening", "Listened"),
    "game": ("Unplayed", "In Progress", "Completed"),
    "movie": ("Unwatched", "In Progress", "Watched"),
    "tv": ("Unwatched", "In Progress", "Watched"),
}
ACTIVE = ("Listening", "In Progress", "Playing", "Watching", "Replaying", "Rewatching")
COMPLETED = ("Listened", "Completed", "Watched", "Up to date")
DATES = {
    "progress_started_on": "Started on",
    "progress_completed_on": "Completed on",
    "progress_last_on": "Last watched or played on",
}


def progress_value(status):
    return 100 if status in COMPLETED else 50 if status in ACTIVE else 0


def save_progress(item, form):
    changes = {}
    if "progress" in form:
        status = form["progress"].strip() or None
        if status == "In progress" and item.title.media_type == "game":
            status = "Playing"
        kind = item.title.media_type
        if status and status != item.progress and status not in STATUS_OPTIONS[kind] + LEGACY_OPTIONS[kind]:
            raise ValueError("Choose a status for this media type.")
        # Editing unrelated metadata must not replace a legacy status with its display equivalent.
        if not (form.get("preserve_legacy_status") and item.progress not in STATUS_OPTIONS[kind]
                and progress_value(status) == progress_value(item.progress)):
            changes["progress"] = status
    if "progress_percent" in form:
        raw = form["progress_percent"].strip()
        try:
            percent = int(raw) if raw else None
        except ValueError:
            raise ValueError("Enter a whole percentage from 0 to 100.") from None
        if percent is not None and not 0 <= percent <= 100:
            raise ValueError("Enter a whole percentage from 0 to 100.")
        changes.update(progress_percent=percent, progress_source="manual" if percent is not None else None)
    for field, label in DATES.items():
        if field in form:
            try:
                changes[field] = date.fromisoformat(form[field]) if form[field] else None
            except ValueError:
                raise ValueError(f"Enter a valid date for {label.lower()}.") from None
    if "progress_notes" in form:
        notes = form["progress_notes"].strip()
        if len(notes) > 2000:
            raise ValueError("Progress notes can contain up to 2,000 characters.")
        changes["progress_notes"] = notes or None
    if any(getattr(item, field) != value for field, value in changes.items()):
        for field, value in changes.items():
            setattr(item, field, value)
        item.progress_updated_at = now()
