"""Profile-local Jellyfin access. Network I/O never runs in the collection write transaction."""
import json
import os
import secrets
from datetime import datetime, timedelta
from tempfile import TemporaryFile
from threading import Lock, Thread

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for
from sqlalchemy import func

from .editions import Edition
from .jellyfin_api import AUTH, INVALID, Client, Problem
from .jellyfin_match import LABELS, rebuild
from .models import DigitalMatch, DigitalMedia, Item, JellyfinConfig, Title, db, now
from .routes import bp, get, locked

CONNECTED = "Connected"
BUSY = "Refresh in progress"
INTERRUPTED = "Refresh interrupted"


def stamp():
    return now().isoformat(timespec="seconds")


def config():
    row = db.session.get(JellyfinConfig, 1)
    return row.data.copy() if row else {}


def save(data):
    db.session.merge(JellyfinConfig(id=1, data=data))
    db.session.commit()


def active():
    if "digital_config" not in g:
        saved = config()
        g.digital_config = saved if saved.get("enabled") else {}
    return g.digital_config


def stale(data):
    return bool(data.get("success") and (data.get("stale") or
                datetime.fromisoformat(data["success"]) < now() - timedelta(days=7)))


def credential(device, value=None):
    """Random per-login slot. Never load a token from a collection database."""
    try:
        if current_app.config["EDITION"] == Edition.DESKTOP:
            from .desktop_credentials import credentials
            return credentials(["access"], "jellyfin." + device,
                               {"access": value} if value else None, remove=value == "").get("access")
        path = current_app.config["DATA_DIR"] / ("jellyfin-" + device + ".token")
        if value == "":
            path.unlink(missing_ok=True)
        elif value is not None:
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf8") as f:
                f.write(value)
        elif path.is_file():
            return path.read_text("utf8")
    except Exception:
        raise Problem("Credential store unavailable. Check profile permissions or unlock the system keyring.", INVALID) from None


def forget(device):
    try:
        credential(device, "")
    except Problem:
        return False
    return True


def saved_client(data):
    token = credential(data["device"])
    if not token:
        raise Problem("Saved session unavailable. Sign in again.", AUTH)
    return Client(data["url"], data["device"], token, seconds=900)


def check(client, data):
    return client.public(data["server"]) | client.libraries(data["user"])


def retire(data):
    """Best effort on replacement. A restored collection cannot use this slot."""
    if data and not forget(data["device"]):
        flash("The previous token could not be removed. Revoke the session in Jellyfin.", "warning")


def sign_in(old, form):
    user, password = form.get("username", "").strip(), form.get("password", "")
    url = form.get("url", "").strip().rstrip("/")
    if not user or len(user) > 200 or len(password) > 1024:
        raise Problem("Enter a Jellyfin username and check the password.", INVALID)
    if old and url != old["url"]:
        raise Problem("Disconnect before changing the server address.", INVALID)
    device = secrets.token_hex(16)
    client = Client(url, device)
    data = client.public(old.get("server"))
    try:
        uid = client.login(user, password, data["server"])
        if old and old["user"] != uid:
            raise Problem("Disconnect before changing the Jellyfin account.", INVALID)
        data.update(client.libraries(uid))
        credential(device, client.token)
        if credential(device) != client.token:
            raise Problem("The secure credential store did not save the session. Check the keyring.", INVALID)
        save(old | data | dict(url=url, user=uid, device=device, enabled=True,
                               selected=old.get("selected", []), status=CONNECTED, error=""))
    except Exception:
        if client.token:
            forget(device)
            try:
                client.request("/Sessions/Logout", body={})
            except Problem:
                pass
        raise
    if old:
        try:
            previous = saved_client(old)
            previous.public(old["server"])
            previous.request("/Sessions/Logout", body={})
        except Problem:
            flash("Revoke the previous session in Jellyfin if it is still listed.", "warning")
        retire(old)


def discover(client, data):
    data.update(check(client, data))
    selected = [key for key in data["selected"] if key in data["libraries"]]
    # The spool bounds RAM. No live table is touched until every page succeeds.
    with TemporaryFile(dir=current_app.config["DATA_DIR"] / "temporary") as spool:
        seen = set()
        for page in client.pages(data["server"], data["user"], selected):
            clean = []
            for row in page:
                if row is None:
                    continue
                if row["id"] in seen:
                    raise Problem("Jellyfin returned overlapping pages. Retry after library changes finish.")
                seen.add(row["id"])
                clean.append(row)
            if clean:
                spool.write(json.dumps(clean).encode() + b"\n")
        spool.seek(0)
        with current_app.extensions["storage_lock"]:
            db.session.execute(db.delete(DigitalMedia))
            for line in spool:
                db.session.execute(db.insert(DigitalMedia), json.loads(line))
            rebuild(data)
            data.update(status=CONNECTED, error="", stale=False, success=stamp(),
                        count=len(seen), selected=selected, snapshot=secrets.token_hex(12))
            save(data)


def failed(data, error):
    db.session.rollback()
    if data:
        save(data | dict(status=error.status, error=str(error), stale=True))


class Refresh:
    """The launcher holds the process-wide instance lock for this profile."""
    def __init__(self):
        self.gate = Lock()
        self.thread = None

    def start(self, data):
        app = current_app._get_current_object()
        access = app.extensions["profile_access"]
        if not access.acquire(False):
            raise Problem("A profile operation is active. Retry later.")
        try:
            data.update(status=BUSY, attempted=stamp(), error="")
            save(data)
            self.thread = Thread(target=self.run, args=(app, data), daemon=True)
            self.thread.start()
        except Exception:
            access.release(False)
            raise

    def run(self, app, data):
        try:
            with app.app_context():
                try:
                    discover(saved_client(data), data.copy())
                except Problem as error:
                    failed(data, error)
                except Exception:
                    failed(data, Problem("Could not save discovery. Check free space and retry.", INTERRUPTED))
        finally:
            app.extensions["profile_access"].release(False)
            self.gate.release()


def initialise(app):
    app.extensions["jellyfin"] = Refresh()
    if app.config["AUTO_MIGRATE"]:
        data = config()
        if data.get("status") == BUSY:
            save(data | dict(status=INTERRUPTED, stale=True, error="Restart interrupted discovery. Refresh again."))


@bp.post("/settings/jellyfin")
def jellyfin_settings():
    action = request.form.get("action")
    job = current_app.extensions["jellyfin"]
    back = url_for("main.settings", _anchor="jellyfin")
    if not job.gate.acquire(False):
        flash("A Jellyfin operation is already running.", "warning")
        return redirect(back, 303)
    started = False
    data = {}
    try:
        data = config()
        db.session.remove()
        if action == "connect":
            sign_in(data, request.form)
        elif not data:
            abort(400)
        elif action == "disconnect":
            revoked = False
            try:
                client = saved_client(data)
                client.public(data["server"])
                client.request("/Sessions/Logout", body={})
                revoked = True
            except Problem:
                pass
            with current_app.extensions["storage_lock"]:
                for table in (DigitalMatch, DigitalMedia, JellyfinConfig):
                    db.session.execute(db.delete(table))
                db.session.commit()
            if not forget(data["device"]) or not revoked:
                flash("Disconnected locally. Revoke any remaining Shelfspace session in Jellyfin.", "warning")
        elif action in ("disable", "enable"):
            save(data | dict(enabled=action == "enable", stale=True))
        elif not data["enabled"]:
            abort(400)
        elif action == "test":
            result = check(saved_client(data), data)
            lost = set(data["selected"]).difference(result["libraries"])
            save(data | result | dict(status=CONNECTED, error="", stale=bool(lost or data.get("stale"))))
        elif action == "refresh":
            selected = sorted(set(request.form.getlist("library")))
            if (not selected and data["libraries"]) or not set(selected).issubset(data["libraries"]):
                raise Problem("Choose at least one accessible video library.", INVALID)
            job.start(data | dict(selected=selected))
            started = True
        else:
            abort(400)
    except Problem as error:
        if data and action != "connect":
            failed(data, error)
        else:
            flash(f"{error.status}. {error}", "error")
    finally:
        if not started:
            job.gate.release()
    return redirect(back, 303)


def overview():
    data = config()
    counts = dict(db.session.execute(db.select(DigitalMatch.state, func.count()).group_by(DigitalMatch.state)).all())
    total = db.session.scalar(db.select(func.count()).select_from(Item).join(Title).where(Title.media_type != "game"))
    matched = sum(counts.get(s, 0) for s in ("available", "partial", "unknown", "missing"))
    review = counts.get("review", 0)
    return dict(data=data, stale=stale(data), matched=matched, review=review, missing=counts.get("missing", 0),
                unmatched=total - matched - review, busy=data.get("status") == BUSY)


def presentation(items=()):
    data = active()
    return dict(jf=data, digital_labels=LABELS, digital_stale=stale(data), badges=badges(items))


def badges(items):
    data = active()
    if not data or not data.get("success"):
        return {}
    ids = [i.id for i in items]
    if not ids:
        return {}
    return dict(db.session.execute(db.select(DigitalMatch.item_id, DigitalMatch.state)
                                   .where(DigitalMatch.item_id.in_(ids), DigitalMatch.state != "none")).all())


def filter_shelf(query, value):
    if not active() or value not in LABELS:
        return query
    query = query.outerjoin(DigitalMatch, DigitalMatch.item_id == Item.id).where(Title.media_type != "game")
    return query.where(func.coalesce(DigitalMatch.state, "none") == value)


def detail(item):
    if item.title.media_type == "game" or not active():
        return None
    match = db.session.get(DigitalMatch, item.id)
    return dict(state=match.state if match else "none", **(match.details if match else {}))


def change(item, data, previous):
    key = request.form.get("media", "")
    action = request.form.get("action")
    links, rejected = dict(previous.get("links", {})), set(previous.get("rejected", []))
    if not data.get("snapshot") or request.form.get("snapshot") != data["snapshot"]:
        abort(400)
    if action == "remove" and key in links:
        del links[key]
        rejected.add(key)
    elif action == "reconsider" and key in rejected:
        rejected.remove(key)
    elif action in ("link", "replace", "reject") and db.session.get(DigitalMedia, key):
        if action == "reject":
            rejected.add(key)
            links.pop(key, None)
        else:
            if action == "replace":
                rejected.update(links)
                links.clear()
            rejected.discard(key)
            links[key] = "Manual"
    else:
        abort(400)
    db.session.merge(DigitalMatch(item_id=item.id, state="none",
                                  details=previous | dict(links=links, rejected=sorted(rejected))))
    db.session.flush()
    rebuild(data, only=item.id)
    db.session.commit()


@bp.route("/item/<int:item_id>/digital", methods=["GET", "POST"])
@locked
def digital(item_id):
    item = get(Item, item_id)
    current = detail(item)
    if current is None:
        abort(404)
    data = active()
    if request.method == "POST":
        change(item, data, current)
        return redirect(url_for("main.digital", item_id=item_id), 303)
    q = request.args.get("q", "").strip()[:160]
    series = request.args.get("series", "")
    offset = max(0, request.args.get("offset", 0, type=int))
    suggested = current.get("suggestions", [])
    stmt = db.select(DigitalMedia)
    if series:
        stmt = stmt.where(DigitalMedia.series == series).order_by(
            func.json_extract(DigitalMedia.info, "$.season"), func.json_extract(DigitalMedia.info, "$.index"))
    if q:
        stmt = stmt.where(DigitalMedia.title.icontains(q, autoescape=True) |
                          (DigitalMedia.id == q))
    elif not series and suggested:
        stmt = stmt.where(DigitalMedia.id.in_(suggested))
    rows = db.session.scalars(stmt.order_by(DigitalMedia.title, DigitalMedia.year, DigitalMedia.id)
                              .offset(offset).limit(31)).all()
    excluded = current.get("rejected", [])
    names = dict(db.session.execute(db.select(DigitalMedia.id, DigitalMedia.title)
                                    .where(DigitalMedia.id.in_(excluded))).all())
    return render_template("digital.html", item=item, jf=data, digital=current, rows=rows[:30],
                           digital_stale=stale(data), rejected_names=names,
                           more=len(rows) > 30, offset=offset, q=q, series=series)
