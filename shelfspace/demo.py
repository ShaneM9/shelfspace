import click
from flask.cli import with_appcontext
from sqlalchemy import delete, select

from .models import CustomList, Format, Item, Membership, Platform, Title, db

DEMO = [
    ("game", "Signal from Europa", 1998, "PlayStation", "Physical", "Launch edition", "owned"),
    ("game", "Orchard Circuit", 2021, "Nintendo Switch", "Digital", None, "owned"),
    ("game", "Midnight Switchyard", 2001, "Sega Dreamcast", "Physical", None, "owned"),
    ("movie", "The Cities Below", 1986, None, "VHS", "Rental edition", "owned"),
    ("movie", "The Cities Below", 1986, None, "Blu-ray", "Restoration", "owned"),
    ("tv", "Weather Station Seven", 2012, None, "DVD", "Complete series", "owned"),
    ("movie", "Light on the Water", 2024, None, "4K Ultra HD Blu-ray", None, "wishlist"),
    ("game", "Cinder Atlas", 2023, "PC", "Digital", None, "wishlist"),
]


@click.command("demo")
@click.option("--remove", is_flag=True)
@with_appcontext
def demo_command(remove):
    if remove:
        db.session.execute(delete(CustomList).where(CustomList.demo.is_(True)))
        db.session.execute(delete(Item).where(Item.demo.is_(True)))
        db.session.commit()
        click.echo("Demo entries removed.")
        return
    if db.session.scalar(select(Item.id).where(Item.demo.is_(True)).limit(1)):
        click.echo("Demo data already exists.")
        return
    from .models import TelevisionOwnership
    titles = {}
    sample = CustomList(name="After Dark", description="A mixed-media demo shelf.", demo=True)
    db.session.add(sample)
    for position, (kind, name, year, platform, fmt, edition, status) in enumerate(DEMO):
        if name not in titles:
            titles[name] = Title(media_type=kind, title=name, release_year=year)
        item = Item(title=titles[name], edition=edition, ownership_status=status, demo=True,
                    platform=db.session.scalar(select(Platform).where(Platform.name == platform)),
                    format=db.session.scalar(select(Format).where(Format.name == fmt)))
        if kind == "tv":
            item.television = TelevisionOwnership(scope="Complete series")
        db.session.add(item)
        if position in (0, 3, 5, 6):
            db.session.add(Membership(custom_list=sample, item=item, position=position))
    db.session.commit()
    click.echo("Demo entries added.")
