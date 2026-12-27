"""python -m tests.jellyfin_smoke [folder]. Synthetic Shelfspace profile and mocked Jellyfin API."""
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from shelfspace import create_app, jellyfin_api as api
from shelfspace.editions import Edition
from shelfspace.models import Item, TVDetails, db
from tests.expansion_smoke import fixture_cover
from tests.test_jellyfin import Fake, LOGIN


def exercise(app, fake, page, url, output):
    def capture(name, locator=None):
        page.evaluate("Promise.all(Array.from(document.images, i => i.decode()))")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        if output:
            (locator or page).screenshot(path=output / (name + ".png"), animations="disabled")

    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    csrf = page.locator('[name="csrf-token"]').get_attribute("content")
    for index, title in enumerate(("After Hours", "Northline", "High Tide", "Bright Lights", "Apex", "Night Shift")):
        kind = ("movie", "tv", "movie", "music", "sports", "movie")[index]
        fields = dict(csrf=csrf, title=title, kind=kind, release_year="2024" if kind=="tv" else "2025",
                      description="An original recording from the Shelfspace demonstration library.",
                      image={"name":"art.png", "mimeType":"image/png",
                             "buffer":fixture_cover("music" if index in (0,1,3) else "sports", title, index)})
        response = page.request.post(url+"/item/new",multipart=fields,max_redirects=0)
        assert response.status == 302
        if kind in ("movie","tv"):
            page.request.post(url+response.headers["location"]+"/artwork",
                              multipart=dict(csrf=csrf,image=fields["image"]))
            page.request.post(url+response.headers["location"]+"/edit",
                              form=dict(csrf=csrf,description=fields["description"]))
        if kind=="tv":
            with app.app_context():
                item = db.session.get(Item,int(response.headers["location"].split("/")[-1]))
                item.title.tv = TVDetails(seasons=2,season_info=[dict(season_number=1,episode_count=3),
                                                                  dict(season_number=2,episode_count=4)])
                db.session.commit()
    page.request.get(url+"/home")
    page.goto(url+"/settings#jellyfin")
    panel = page.locator("#jellyfin")
    capture("settings", panel)
    for key in ("url","username","password"):
        panel.locator(f"input[name={key}]").fill(LOGIN[key])
    panel.get_by_text("Save and connect").click()
    panel.get_by_label("Cinema").check()
    panel.get_by_text("Save and refresh").click()
    page.wait_for_load_state()
    app.extensions["jellyfin"].thread.join(10)
    page.reload()
    expect(panel).to_contain_text("Connected")
    capture("connected", panel)
    page.goto(url+"/collection/owned/all")
    expect(page.locator(".digital-badge")).to_have_count(5)
    capture("grid")
    modal = page.locator("#app-dialog")
    for name, title in (("movie","After Hours"),("television","Northline"),("review","High Tide")):
        page.locator(".case").filter(has_text=title).first.click()
        expect(modal.locator(".digital-section")).to_be_visible()
        expect(modal.locator("[data-play]")).to_have_count(0)
        if name=="review":
            modal.get_by_text("Manage associations").click()
            expect(page.locator(".jf-row")).to_have_count(2)
            capture("review")
            page.locator(".jf-row").first.get_by_text("Link",exact=True).click()
            expect(page.locator(".jf-linked")).to_contain_text("Manual")
            capture("manual")
            break
        capture(name)
        if name=="television":
            page.set_viewport_size({"width":390,"height":844})
            capture("television-mobile")
            page.set_viewport_size({"width":1440,"height":1050})
        page.keyboard.press("Escape")
    fake.failure = api.Problem("Check the Jellyfin host, port and network. A request failed or timed out.", api.OFFLINE)
    page.goto(url+"/settings#jellyfin")
    panel.get_by_text("Test connection").click()
    expect(panel).to_contain_text("Temporarily unreachable")
    capture("offline",panel)
    assert not errors, errors


def main(output):
    if output:
        output.mkdir(parents=True,exist_ok=True)
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    fake = Fake()
    with TemporaryDirectory(ignore_cleanup_errors=True) as temp, sync_playwright() as p, patch.object(
            api.Client,"request",lambda self,*a,**kw:fake.request(self,*a,**kw)):
        app = create_app({"DATA_DIR":temp, "TESTING":True},edition=Edition.SERVER)
        with make_server("127.0.0.1",0,app,threaded=True) as server:
            thread = Thread(target=server.serve_forever,daemon=True)
            thread.start()
            browser = p.chromium.launch(channel="msedge",headless=True)
            try:
                page = browser.new_page(viewport={"width":1440,"height":1050})
                page.set_default_timeout(6000)
                exercise(app,fake,page,f"http://127.0.0.1:{server.server_port}",output)
            finally:
                browser.close()
                server.shutdown()
                thread.join()
                with app.app_context():
                    db.engine.dispose()
    print("Jellyfin UI smoke passed (mock API).")


if __name__=="__main__":
    main(Path(sys.argv[1]) if len(sys.argv)>1 else None)
