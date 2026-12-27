from flask import abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func, select

from . import preferences
from .config import CATEGORY_LABELS, FAVOURITES
from .images import cleanup, store
from .models import CustomList, Item, Membership, Title, db, now
from .routes import bp, display_shelf, get, item_url, list_cards, locked


def named_list(name):
    name = name.strip()[:200]
    if not name:
        raise ValueError("Enter a list name.")
    position = db.session.scalar(select(func.max(CustomList.position))) or 0
    return CustomList(name=name, position=position + 1)


@bp.get("/lists")
@bp.get("/browse/<any(sports,music):kind>/lists")
def lists(kind=None):
    query = select(CustomList)
    if kind:
        matching = select(Membership.list_id).join(Item).join(Title).where(Title.media_type == kind)
        query = query.where((CustomList.origin_kind == kind) | CustomList.id.in_(matching))
    rows = list_cards(query.order_by(CustomList.position, CustomList.name))
    return render_template("lists.html", lists=rows, section=kind,
                           favourites={kind: FAVOURITES[kind]} if kind else FAVOURITES)


@bp.get("/lists/favourites/<kind>")
def favourite_list(kind):
    if kind not in FAVOURITES:
        abort(404)
    return display_shelf(favourites_kind=kind)


@bp.get("/lists/<int:list_id>")
def list_view(list_id):
    return display_shelf(custom_list=get(CustomList, list_id))


@bp.route("/lists/new", methods=["GET", "POST"])
@bp.route("/lists/<int:list_id>/edit", methods=["GET", "POST"])
@locked
def list_edit(list_id=None):
    record = get(CustomList, list_id) if list_id else None
    if request.method == "GET":
        return render_template("list_form.html", record=record)
    try:
        name = request.form.get("name", "")
        new = named_list(name)
        if record is None:
            record = new
            if request.form.get("origin_kind") in CATEGORY_LABELS:
                record.origin_kind = request.form["origin_kind"]
            db.session.add(record)
        else:
            record.name = new.name
        record.description = request.form.get("description", "").strip()[:4000]
        if request.form.get("position", "").lstrip("-").isdigit():
            record.position = min(100_000, max(-100_000, int(request.form["position"])))
        upload = request.files.get("image")
        selected = request.form.get("cover_item", "")
        if upload and upload.filename:
            record.cover = store(upload.stream, "list", preferences())
        elif selected == "placeholder":
            record.cover = None
        elif selected:
            member = db.session.get(Membership, (record.id, int(selected))) if selected.isdecimal() else None
            if not member or not member.item.front:
                raise ValueError("Choose a title in this list that has a cover.")
            record.cover = member.item.front
        for member in record.memberships:
            position = request.form.get(f"position_{member.item_id}", "")
            if position.lstrip("-").isdigit():
                member.position = min(100_000, max(-100_000, int(position)))
        record.updated_at = now()
        db.session.commit()
        cleanup()
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
        return render_template("list_form.html", record=record), 422
    flash("List saved.")
    return redirect(url_for("main.list_view", list_id=record.id))


@bp.post("/lists/<int:list_id>/<action>")
@locked
def list_action(list_id, action):
    record = get(CustomList, list_id)
    if action == "delete":
        origin = record.origin_kind
        db.session.delete(record)
        db.session.commit()
        cleanup()
        flash("List deleted.")
        return redirect(url_for("main.lists", kind=origin))
    if action != "duplicate":
        abort(404)
    copy = named_list(f"{record.name} (copy)")
    copy.origin_kind = record.origin_kind
    copy.description = record.description
    copy.cover = record.cover
    db.session.add(copy)
    for member in record.memberships:
        copy.memberships.append(Membership(item_id=member.item_id, position=member.position))
    db.session.commit()
    flash("List duplicated.")
    return redirect(url_for("main.list_view", list_id=copy.id))


@bp.post("/item/<int:item_id>/lists")
@locked
def membership(item_id):
    item = get(Item, item_id)
    selected = request.form.get("list_id", type=int)
    try:
        if request.form.get("new_list", "").strip():
            record = named_list(request.form["new_list"])
            db.session.add(record)
            db.session.flush()
        else:
            record = get(CustomList, selected)
        member = db.session.get(Membership, (record.id, item.id))
        if request.form.get("action") == "remove":
            if member:
                db.session.delete(member)
        elif member is None:
            position = db.session.scalar(select(func.max(Membership.position)).where(Membership.list_id == record.id))
            db.session.add(Membership(custom_list=record, item=item,
                                      position=position + 1 if position is not None else 0))
        record.updated_at = now()
        db.session.commit()
        flash("List membership updated.")
    except ValueError as exc:
        flash(str(exc), "error")
    return redirect(item_url(item))
