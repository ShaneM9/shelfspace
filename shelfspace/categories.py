"""Per-copy organisation, independent of genres, provider credits and custom lists."""
import unicodedata

from flask import abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func, select

from .config import CATEGORY_LABELS
from .models import Category, db
from .routes import bp, locked


def category_choices(kind=None):
    query = select(Category).order_by(Category.position, Category.id)
    if kind:
        query = query.where(Category.media_type == kind)
    return db.session.scalars(query).all()


def category_for(kind, identifier):
    if kind not in CATEGORY_LABELS or not identifier or not 0 < identifier < 2**63:
        abort(404)
    row = db.get_or_404(Category, identifier)
    if row.media_type != kind:
        abort(404)
    return row


def category_name(value):
    name = " ".join(value.split())
    if not 1 <= len(name) <= 100:
        raise ValueError("Enter a category name of 1 to 100 characters.")
    key = unicodedata.normalize("NFKC", name).casefold()
    if key == "uncategorised":
        raise ValueError("Uncategorised is reserved for items without a category.")
    return name, key


def save_category(kind, value, row=None):
    name, key = category_name(value)
    existing = db.session.scalar(select(Category).where(Category.media_type == kind, Category.name_key == key))
    if existing and existing != row:
        raise ValueError("That name already exists in this collection. Choose the existing category or another name.")
    if row is None:
        last = db.session.scalar(select(func.max(Category.position)).where(Category.media_type == kind))
        row = Category(media_type=kind, position=(last or 0) + 1)
        db.session.add(row)
    row.name, row.name_key = name, key
    return row


def assign_categories(item, form):
    kind = item.title.media_type
    if kind not in CATEGORY_LABELS or not any(key in form for key in ("categories_present", "category_id", "new_category")):
        return
    raw = form.getlist("category_id")
    if any(not value.isdecimal() or len(value) > 18 for value in raw):
        raise ValueError("Choose valid categories.")
    ids = {int(value) for value in raw}
    query = select(Category).where(Category.media_type == kind, Category.id.in_(ids))
    selected = db.session.scalars(query).all() if ids else []
    if len(selected) != len(ids):
        raise ValueError("A category is unavailable for this collection. Review the selection.")
    if form.get("new_category", "").strip():
        selected.append(save_category(kind, form["new_category"]))
    item.categories = selected


@bp.route("/browse/<any(sports,music):kind>/categories", methods=["GET", "POST"])
@locked
def manage_categories(kind):
    if request.method == "POST":
        action = request.form.get("action")
        row = None if action == "create" else category_for(kind, request.form.get("id", type=int))
        try:
            if action in ("create", "rename"):
                save_category(kind, request.form.get("name", ""), row)
            elif action == "delete":
                db.session.delete(row)
                flash("Category removed. All collection items have been kept.")
            elif action in ("up", "down"):
                rows = category_choices(kind)
                index = rows.index(row)
                other = index + (-1 if action == "up" else 1)
                if 0 <= other < len(rows):
                    neighbour = rows[other]
                    row.position, neighbour.position = neighbour.position, row.position
            else:
                abort(400)
            db.session.commit()
            return redirect(url_for("main.manage_categories", kind=kind))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "error")
    return render_template("categories.html", kind=kind, rows=category_choices(kind)), 422 if request.method == "POST" else 200
