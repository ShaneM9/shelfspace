"""Run python -m tests.expansion_smoke [screenshot-folder] with Edge installed."""
import io
import logging
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from shelfspace import create_app
from shelfspace.models import db

FIXTURES = {
    "music": (
        ["Alpine Echo", "Mira Vale", "The Arches", "Northline", "Sora"],
        ["After Hours", "Bright Lights", "Echo Park", "High Tide", "Night Shift", "Open Air",
         "Red Sun", "Skyline", "Sound Waves", "The Encore", "West End", "Wildflower"],
        ["Indie", "Soul", "Pop", "Electronic", "Folk", "Ambient", "Rock", "Jazz"],
        "Live on tour, with a rare look behind the scenes and a new acoustic set recorded for this release.",
    ),
    "sports": (
        ["Endurance Racing", "Track Cycling", "Rally", "Snowboarding", "Surfing"],
        ["Apex", "Beyond Limits", "Chasing Time", "Drive", "First Light", "Flat Out",
         "From the Grid", "Last Lap", "Overtake", "Red Line", "The Sprint", "Velocity"],
        ["Season Review", "Highlights", "Documentary", "Interviews", "Finals", "Live", "Classic", "Archive"],
        "The decisive moments of the season, told by the athletes who were there, with exclusive archive footage.",
    ),
}


def fixture_cover(kind, title, index):
    # Original, synthetic test fixtures. No provider downloads or user images.
    ink, colour, light = [
        ("#24184b", "#8354ee", "#ffcc92"), ("#092832", "#118097", "#acffe0"),
        ("#32162b", "#dc345a", "#ffce83"), ("#122047", "#2764c0", "#ff9879"),
        ("#202423", "#437563", "#d2eb8b"), ("#481722", "#db552c", "#ffdd93"),
    ][index % 6]
    canvas = Image.new("RGB", (420, 600), ink)
    draw = ImageDraw.Draw(canvas)
    x, y = 130 + index * 47 % 200, 320 + index * 11 % 70
    if kind == "music":
        for r in range(287, 0, -8):
            draw.ellipse((x-r, y-r, x+r, y+r), outline=colour, width=3)
        draw.ellipse((x-89, y-89, x+89, y+89), fill=light)
        draw.ellipse((x-15, y-15, x+15, y+15), fill=ink)
        for i in range(12):
            draw.arc((x-185+i*7, y-185+i*7, x+185-i*7, y+185-i*7), 15+index*20, 106+index*20, light, 4)
    else:
        draw.ellipse((x-128, y-128, x+128, y+128), fill=light)
        for i in range(14):
            top = y + i * 18
            draw.polygon([(0, top+50), (420, top-140), (420, top-40), (0, top+120)], fill=ink)
            draw.line((0, top+50, 420, top-140), colour, 12)
        draw.line((0, y+187, 420, y-3), light, 9)
    font = ImageFont.truetype("arialbd.ttf", 24)
    draw.text((25, 24), f"{'ON TOUR' if kind == 'music' else 'SPORT'}    /    {2013+index}", fill=light, font=font)
    size = min(68, int(370 * 24 / font.getlength(title.upper())))
    draw.text((21, 60), title.upper(), fill="white", font=ImageFont.truetype("arialbd.ttf", size))
    draw.text((24, 550), f"VOL.  {1+index:02d}     /     SPECIAL EDITION", fill="white", font=font)
    stream = io.BytesIO()
    canvas.save(stream, "PNG")
    return stream.getvalue()


def capture(page, folder, name):
    page.mouse.move(0, 0)
    page.evaluate("Promise.all(Array.from(document.images, i => i.decode()))")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
    if folder:
        page.screenshot(path=folder / (name + ".png"), full_page=True, animations="disabled")


def exercise(page, url, folder):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    csrf = page.locator('[name="csrf-token"]').get_attribute("content")

    def post(path, **values):
        response = page.request.post(url + path, multipart={"csrf": csrf, **values}, max_redirects=0)
        assert response.status == 302, (response.url, response.status)
        return response.headers["location"]

    game = post("/item/new", kind="game", title="Test game", progress="Playing")
    page.goto(url + "/browse/game")
    page.locator(".watch-tile").click()
    dialog = page.locator("#app-dialog")
    expect(dialog.locator(".poster")).to_be_visible()
    expect(dialog.locator("[data-play]")).to_have_count(0)
    page.keyboard.press("Escape")
    page.goto(url + game)
    expect(page.locator("[data-play]")).to_have_count(0)

    for kind, (groups, titles, genres, description) in FIXTURES.items():
        landing = url + "/browse/" + kind
        page.goto(landing)
        expect(page.locator(".landing-library .ghosts")).to_be_visible()
        page.locator(".category-heading a").first.click()
        page.locator('input[name=name]').first.fill(groups[0])
        page.get_by_role("button", name="Create").click()
        expect(page.locator(".category-row")).to_have_count(1)
        for name in groups[1:]:
            post("/browse/" + kind + "/categories", action="create", name=name)
        page.reload()
        ids = page.locator(".category-row .inline-form [name=id]").evaluate_all("rows => rows.map(i => i.value)")
        for index, title in enumerate(titles):
            fields = dict(kind=kind, title=title, description=description, format_id="7",
                          release_year=str(2013 + index), genres=genres[index % 8],
                          image={"name": "art.png", "mimeType": "image/png", "buffer": fixture_cover(kind, title, index)})
            if index < 4:
                fields.update(progress="Listening" if kind == "music" else "Watching")
            post("/item/new", category_id=ids[0 if index < 7 else (index-7)//2+1], **fields)
        # Consume the flash notices from the synthetic fixture POSTs.
        page.request.get(landing)
        page.goto(landing)
        expect(page.locator(".blade")).to_have_count(5)
        expect(page.locator(".watch-tile")).to_have_count(4)
        capture(page, folder, kind)
        page.set_viewport_size({"width": 390, "height": 844})
        capture(page, folder, kind + "-mobile")
        page.set_viewport_size({"width": 1440, "height": 1000})
        page.locator(".blade").first.click()
        expect(page.locator(".case")).to_have_count(7)
        capture(page, folder, kind + "-category")
        page.set_viewport_size({"width": 390, "height": 844})
        capture(page, folder, kind + "-category-mobile")
        page.locator(".case").first.click()
        expect(dialog.locator(".poster")).to_be_visible()
        expect(dialog.locator("[data-play]")).to_have_count(0)
        page.keyboard.press("Escape")
        page.locator(".page-heading .button").click()
        expect(dialog.locator("[name=category_id]:checked")).to_have_count(1)
        dialog.locator("[name=title]").fill("Encore release")
        dialog.locator("[name=new_category]:visible").fill("Tour archive")
        dialog.locator("[data-add-submit]").click()
        expect(dialog.locator(".item-body")).to_be_visible()
        expect(dialog).to_contain_text("Tour archive")
        with page.expect_response("**/personal"):
            dialog.locator("[name=progress]").select_option(index=1)
        page.keyboard.press("Escape")
        expect(page.locator(".case")).to_have_count(8)
        page.goto(landing)
        expect(page.locator(".watch-tile")).to_have_count(5)
        page.locator(".category-heading a").first.click()
        page.locator(".category-row").last.get_by_role("button", name="Move Tour archive up").click()
        expect(page.locator(".category-row").nth(4).locator("[name=name]")).to_have_value("Tour archive")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.set_viewport_size({"width": 1440, "height": 1000})
    # Switching collections in the global form must clear old selections and keep category inputs scoped.
    page.goto(url + "/home")
    page.locator(".hero .button").click()
    dialog.locator("[name=kind]").select_option("music")
    dialog.locator("[name=title]").fill("The festival")
    dialog.locator("[name=category_id]:visible").first.check()
    dialog.locator("[data-provider]").click()
    results = page.locator("#provider-results .provider-result")
    expect(results).to_have_count(2)
    expect(results.nth(0)).to_contain_text("movie")
    expect(results.nth(1)).to_contain_text("TV")
    results.nth(0).click()
    page.locator("#provider-choose").click()
    dialog.locator("[data-clear-selection]").click()
    expect(dialog.locator("[name=description]")).to_be_visible()
    dialog.locator("[data-provider]").click()
    results.nth(1).click()
    page.locator("#provider-choose").click()
    dialog.locator("[data-add-submit]").click()
    expect(dialog.locator(".item-body")).to_contain_text("Alpine Echo")
    expect(dialog.locator(".item-body .crumb")).to_contain_text("Music")
    expect(dialog.locator(".item-description")).to_have_text("TV result")
    assert not errors, errors


def main(folder=None):
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp, sync_playwright() as playwright:
        app = create_app({"TESTING": True, "DATA_DIR": tmp})
        for key in ("tvmaze", "wikidata"):
            adapter = app.extensions["providers"].adapters[key]
            adapter.search = lambda source, *_: [{"id": "42", "title": "The festival"}]
            adapter.details = lambda source, *_: ({"title": "The festival", "description": source.upper() + " result"},
                                                  {}, "https://example.org/fixture")
        with make_server("127.0.0.1", 0, app, threaded=True) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1000})
                page.set_default_timeout(6000)
                exercise(page, f"http://127.0.0.1:{server.server_port}", folder)
            finally:
                browser.close()
                server.shutdown()
                thread.join()
                with app.app_context():
                    db.engine.dispose()
    print("Stage 5F browser smoke passed.")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
