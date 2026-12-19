"""Run from the project root with Playwright and Edge installed."""

from pathlib import Path
from tempfile import TemporaryDirectory
import errno
import hashlib
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
from zipfile import ZipFile
import time
from urllib.request import urlopen

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright, expect

def add_test_backdrops(profile):
    root = Path(profile)
    with sqlite3.connect(root / "shelfspace.sqlite3") as database:
        for title, background, foreground in (
            ("Page Film 60", "#e8e6df", "#9f804b"),
            ("Page Film 61", "#241c42", "#6e539a"),
        ):
            image = Image.new("RGB", (960, 540), background)
            drawing = ImageDraw.Draw(image)
            drawing.ellipse((540, 15, 930, 405), fill=foreground)
            drawing.polygon([(350, 540), (700, 195), (960, 440), (960, 540)], fill=foreground)
            stream = io.BytesIO()
            image.save(stream, format="WEBP")
            raw = stream.getvalue()
            digest = hashlib.sha256(raw).hexdigest()
            path = f"backdrops/{digest}.webp"
            (root / path).write_bytes(raw)
            asset = database.execute(
                "INSERT INTO artwork_assets (path, digest, role, width, height, size) "
                "VALUES (?, ?, 'backdrop', 960, 540, ?)", (path, digest, len(raw))).lastrowid
            database.execute("INSERT INTO title_artwork (title_id, asset_id) "
                             "SELECT id, ? FROM media_titles WHERE title = ?", (asset, title))


root = Path.cwd()
def wait_for_page_check(page, expression):
    # Server CSP disallows the in-page eval used by Playwright's wait_for_function.
    deadline = time.monotonic() + 10
    while not page.evaluate(expression):
        if time.monotonic() >= deadline:
            raise AssertionError(f"Page check timed out: {expression}")
        page.wait_for_timeout(100)


launcher = [sys.executable, "launcher.py", "--no-browser"]
server_archive = os.environ.get("SHELFSPACE_SMOKE_SERVER_ZIP")
packaged_desktop = os.environ.get("SHELFSPACE_SMOKE_PACKAGED")
if server_archive and packaged_desktop:
    raise RuntimeError("Choose one edition's package for the smoke test.")
with TemporaryDirectory(ignore_cleanup_errors=True) as temporary, socket.socket() as busy:
    try:
        busy.bind(("127.0.0.1", 8765))
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE and getattr(exc, "winerror", None) not in (10013, 10048):
            raise
    else:
        busy.listen()
    launch_directory = root
    if packaged_desktop:
        launch_directory = Path(temporary) / "desktop copy"
        launch_directory.mkdir()
        executable = shutil.copy2(root / os.environ.get("SHELFSPACE_SMOKE_EXE", "dist/Shelfspace.exe"), launch_directory)
        launcher = [str(executable), "--no-browser"]
    if server_archive:
        launch_directory = Path(temporary) / "server copy"
        with ZipFile(server_archive) as archive:
            archive.extractall(launch_directory)
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            server_port = available.getsockname()[1]
        url = f"http://127.0.0.1:{server_port}"
        launcher = [sys.executable, "server.py", "--host", "127.0.0.1", "--port", str(server_port)]
    env = os.environ | {"SHELFSPACE_DATA_DIR": temporary}
    process = subprocess.Popen(launcher, env=env, cwd=launch_directory)
    try:
        state = Path(temporary) / "running.json"
        for _ in range(120):
            if process.poll() is not None:
                raise RuntimeError(f"Launcher exited with {process.returncode}")
            if server_archive:
                try:
                    with urlopen(url + "/health", timeout=.3) as response:
                        assert json.load(response)["application"] == "Shelfspace: Server Edition"
                    break
                except OSError:
                    pass
            elif state.exists():
                try:
                    info = json.loads(state.read_text())
                    url = f"http://127.0.0.1:{info['port']}"
                    with urlopen(url + "/health", timeout=.3) as response:
                        assert json.load(response)["instance"] == info["instance"]
                    break
                except (OSError, ValueError):
                    pass
            time.sleep(.15)
        else:
            raise RuntimeError("Launcher did not become ready")

        if server_archive:
            duplicate = subprocess.run(launcher, env=env, cwd=launch_directory, capture_output=True, timeout=30)
            assert duplicate.returncode != 0 and b"using this data directory" in duplicate.stderr
            assert not state.exists()
        else:
            assert info["port"] != 8765
            subprocess.run(launcher, env=env, cwd=launch_directory, check=True, timeout=30)
            assert json.loads(state.read_text()) == info
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(url)
            expect(page.locator(".blade")).to_have_count(5)
            page.goto(url + "/about")
            assert abs(page.locator("footer").bounding_box()["y"] + page.locator("footer").bounding_box()["height"]
                       - page.evaluate("window.innerHeight")) < 1
            page.goto(url)
            initial_width = page.locator(".blade").first.bounding_box()["width"]
            page.locator(".blade").first.hover()
            page.wait_for_timeout(350)
            assert page.locator(".blade").first.bounding_box()["width"] > initial_width
            page.get_by_role("heading", name="Shelfspace.").click()
            menu = page.locator(".menu-toggle")
            expect(menu).to_have_attribute("aria-expanded", "false")
            menu.click()
            expect(menu).to_have_attribute("aria-expanded", "true")
            page.locator("#library-nav").get_by_role("link", name="Settings").click()
            settings_heading = page.locator(".settings-heading")
            expect(settings_heading.get_by_role("heading", name="Settings")).to_be_visible()
            page.set_viewport_size({"width": 1920, "height": 900})
            header_box = settings_heading.bounding_box()
            assert header_box["x"] == page.locator("#library-nav").bounding_box()["width"]
            assert header_box["x"] + header_box["width"] == page.evaluate("document.documentElement.clientWidth")
            assert abs(settings_heading.locator("h1").bounding_box()["x"] - page.locator(".settings-layout").bounding_box()["x"]) < 1
            page.get_by_role("navigation", name="Settings sections").get_by_role("link", name="Software Updates").click()
            expect(page.get_by_role("heading", name="Software Updates")).to_be_visible()
            expect(page.get_by_text("ShaneM9/shelfspace", exact=True)).to_be_visible()
            expect(page.get_by_role("button", name="Check for updates")).to_be_enabled()
            if server_archive:
                expect(page.get_by_role("link", name="Manual deployment and rollback")).to_be_visible()
                polls = []

                def restarting(route):
                    polls.append(route.request.url)
                    if len(polls) == 1:
                        route.abort("connectionrefused")
                    else:
                        route.fulfill(json={"checking": False, "updater": {"connected": True, "busy": False}})

                def poll_on_entry(route):
                    response = route.fetch()
                    body = response.text().replace('data-update-poll="no"', 'data-update-poll="yes"')
                    route.fulfill(response=response, body=body)

                page.route("**/api/updates/status", restarting)
                page.route("**/settings/updates", poll_on_entry, times=1)
                page.reload()
                expect(page.locator("[data-update-live]")).to_contain_text("Waiting to reconnect")
                expect(page.locator("[data-update-poll]")).to_have_attribute("data-update-poll", "no")
                assert len(polls) == 2
                page.unroute("**/api/updates/status", restarting)
            else:
                expect(page.get_by_text("Host updater", exact=True)).to_have_count(0)
            page.goto(url + "/settings")
            page.get_by_role("link", name="Metadata Providers").click()
            preference_order = page.locator('[data-provider-panel="preference-order"] > summary')
            expect(preference_order).to_have_css("color", "rgb(196, 181, 253)")
            expect(page.locator("[data-provider-panel][open]")).to_have_count(0)
            assert settings_heading.bounding_box()["y"] == page.locator(".topbar").bounding_box()["height"]
            assert page.locator("#integrations").bounding_box()["y"] >= settings_heading.bounding_box()["height"]

            tvmaze = page.locator('[data-provider-panel="tvmaze"]')
            wikidata = page.locator('[data-provider-panel="wikidata"]')
            tvmaze.locator("summary").click()
            wikidata.locator("summary").click()
            wikidata.locator("summary").click()
            tvmaze.get_by_role("button", name="Save provider").click()
            expect(tvmaze).to_have_attribute("open", "")
            expect(page.locator("[data-provider-panel][open]")).to_have_count(1)
            notification = page.get_by_role("status", name="", exact=True).filter(has_text="Provider settings saved.")
            expect(notification).to_be_in_viewport()
            page.get_by_role("link", name="Backup and restore").click()
            expect(notification).to_be_in_viewport()
            assert settings_heading.bounding_box()["y"] == page.locator(".topbar").bounding_box()["height"]
            page.get_by_role("button", name="Dismiss notification").click()
            expect(notification).to_have_count(0)
            settings_heading.get_by_role("link", name="Home").click()
            page.locator(".hero").get_by_role("link", name="Add item").click()
            dialog = page.locator("#app-dialog")
            expect(dialog).to_be_visible()
            dialog.get_by_label("Title", exact=True).fill("Night Transit")
            page.once("dialog", lambda prompt: prompt.dismiss())
            page.mouse.click(3, 3)
            expect(dialog).to_be_visible()
            platform = dialog.get_by_label("Platform")
            platform.select_option(label="Sega Dreamcast")
            platform.hover()
            expect(platform).to_have_css("appearance", "none")
            expect(platform).to_have_css("cursor", "pointer")
            year = dialog.get_by_role("spinbutton", name="Release year")
            year.fill("2004")
            increase_year = dialog.get_by_role("button", name="Increase Release year")
            input_box = year.bounding_box()
            button_box = increase_year.bounding_box()
            assert input_box["y"] < button_box["y"]
            assert button_box["y"] + button_box["height"] < input_box["y"] + input_box["height"]
            increase_year.click()
            expect(year).to_have_value("2005")
            dialog.get_by_role("button", name="Decrease Release year").click()
            expect(year).to_have_value("2004")
            year.press("ArrowUp")
            expect(year).to_have_value("2005")
            def provider_search(route):
                from urllib.parse import parse_qs, urlsplit
                provider = parse_qs(urlsplit(route.request.url).query).get("provider", ["preferred"])[0]
                results = [{"id": "42", "title": "Night Transit", "type": "game", "provider": "libretro",
                            "selection": "mock-preview", "region": "Japan"}]
                if provider == "all":
                    results.append({"id": "Q42", "title": "Night Transit", "type": "game",
                                    "provider": "wikidata", "selection": "another-mock-preview"})
                route.fulfill(json={"results": results})

            page.route("**/api/metadata/search?*", provider_search)
            dialog.get_by_role("button", name="Search for metadata").click()
            results = page.locator("#provider-dialog")
            expect(results.get_by_role("radio")).to_have_count(1)
            expect(results.get_by_role("button", name="Use selected result")).to_be_disabled()
            results.get_by_role("radio").check()
            expect(results.get_by_role("button", name="Use selected result")).to_be_enabled()
            results.get_by_role("combobox").select_option("all")
            results.get_by_role("button", name="Search", exact=True).click()
            expect(results.get_by_role("radio")).to_have_count(2)
            expect(results.get_by_role("button", name="Use selected result")).to_be_disabled()
            results.get_by_role("button", name="Cancel").click()
            expect(dialog.get_by_label("Title", exact=True)).to_have_value("Night Transit")
            dialog.get_by_role("button", name="Save manually").click()
            expect(dialog.get_by_role("heading", name="Night Transit")).to_be_visible()
            dialog.get_by_role("link", name="More info").click()
            page.get_by_role("link", name="Manage lists").click()
            page.get_by_label("New list").fill("Evening shelf")
            page.get_by_role("button", name="Add to list").click()
            expect(page.get_by_text("List membership updated.")).to_be_visible()
            page.get_by_role("link", name="Move to wishlist").click()
            dialog.get_by_role("button", name="Confirm move").click()
            page.get_by_role("link", name="Move to collection").click()
            dialog.get_by_label("Purchase price", exact=True).fill("12.50")
            dialog.get_by_role("button", name="Increase Purchase price").click()
            expect(dialog.get_by_role("spinbutton", name="Purchase price", exact=True)).to_have_value("12.51")
            dialog.get_by_role("button", name="Decrease Purchase price").click()
            dialog.get_by_role("button", name="Confirm move").click()
            page.get_by_text("Ownership", exact=True).click()
            expect(page.get_by_text("12.50")).to_be_visible()
            expect(dialog).not_to_be_visible()
            page.locator(".topbar").get_by_role("link", name="Search").click()
            dialog.get_by_role("searchbox").fill("Night Transit")
            dialog.get_by_role("link", name="Night Transit").click()
            expect(dialog.get_by_role("heading", name="Night Transit")).to_be_visible()
            page.keyboard.press("Escape")
            page.locator("#library-nav").get_by_role("link", name="Games").click()
            expect(page.get_by_role("heading", name="Currently Playing")).to_be_visible()
            expect(page.locator(".toolbar")).to_have_count(0)
            page.locator(".landing-library .blade").first.click()
            expect(page.get_by_role("link", name="Night Transit")).to_be_visible()
            platform_id = page.url.rsplit("/", 1)[-1]
            csrf = page.locator('meta[name="csrf-token"]').get_attribute("content")
            response = page.request.post(url + "/item/new", form={"csrf": csrf, "title": "The Zenith", "kind": "game", "platform_id": platform_id})
            assert response.ok
            page.reload()
            page.get_by_role("link", name="Night Transit").click()
            expect(dialog.get_by_role("heading", name="Night Transit")).to_be_visible()
            assert page.locator("html").evaluate("element => getComputedStyle(element).overflowY") == "hidden"
            next_title = dialog.get_by_role("button", name="Next title")
            previous_title = dialog.get_by_role("button", name="Previous title")
            panel_box = dialog.locator(".dialog-surface").bounding_box()
            next_box = next_title.bounding_box()
            previous_box = previous_title.bounding_box()
            assert next_box["x"] >= panel_box["x"] + panel_box["width"]
            assert previous_box["x"] + previous_box["width"] <= panel_box["x"]
            assert abs(next_box["y"] + next_box["height"] / 2 - (panel_box["y"] + panel_box["height"] / 2)) < 1
            next_title.click()
            expect(dialog.get_by_role("heading", name="The Zenith")).to_be_visible()
            dialog.get_by_role("button", name="Favourite").click()
            expect(dialog.get_by_role("button", name="Favourite")).to_have_attribute("aria-pressed", "true")
            dialog.get_by_role("button", name="Previous title").click()
            expect(dialog.get_by_role("heading", name="Night Transit")).to_be_visible()
            page.mouse.click(3, 3)
            expect(dialog).not_to_be_visible()
            page.goto(url + "/lists/favourites/game")
            expect(page.get_by_role("link", name="The Zenith")).to_be_visible()
            snapshots = os.environ.get("SHELFSPACE_SMOKE_SNAPSHOTS")
            for index in range(62):
                response = page.request.post(url + "/item/new", form={
                    "csrf": csrf, "title": f"Page Film {index:02}", "kind": "movie", "release_year": "1998",
                })
                assert response.ok
            add_test_backdrops(temporary)
            page.locator("#library-nav").get_by_role("link", name="Movies").click()
            expect(page.locator(".toolbar")).to_have_count(0)
            page.locator(".landing-library .blade").click()
            expect(page.locator("[data-browse-item]")).to_have_count(48)
            expect(page.get_by_role("navigation", name="Collection pages")).to_have_count(0)
            with page.expect_request(lambda request: "fragment=1" in request.url):
                page.route("**/*fragment=1*", lambda route: route.abort(), times=1)
                page.get_by_role("link", name="Load more").scroll_into_view_if_needed()
            expect(page.get_by_role("link", name="Retry")).to_be_visible()
            expect(page.locator("[data-browse-item]")).to_have_count(48)
            page.get_by_role("link", name="Retry").click()
            expect(page.locator("[data-browse-item]")).to_have_count(62)
            assert page.locator("[data-browse-item]").evaluate_all(
                "cards => new Set(cards.map(card => card.dataset.browseItem)).size") == 62
            expect(page.locator("[data-shelf-status]")).to_contain_text("End of collection")
            target = page.get_by_role("link", name="Page Film 60")
            target.scroll_into_view_if_needed()
            position = page.evaluate("window.scrollY")
            target.click()
            expect(dialog.locator(".item-backdrop")).to_be_visible()
            dialog.locator(".item-backdrop").evaluate("image => image.decode()")
            if snapshots:
                page.screenshot(path=str(Path(snapshots) / "stage5-bright.png"))
            dialog.get_by_role("button", name="Next title").click()
            expect(dialog.get_by_role("heading", name="Page Film 61")).to_be_visible()
            expect(dialog.get_by_role("button", name="Read More")).not_to_be_visible()
            with page.expect_response("**/personal"):
                dialog.get_by_label("Watch status").select_option("In Progress")
            expect(dialog.locator(".meter")).to_have_attribute("value", "50")
            page.keyboard.press("Escape")
            expect(page.locator("[data-browse-item]")).to_have_count(62)
            expect(page.get_by_role("link", name="Page Film 61").get_by_text("In Progress")).to_be_visible()
            assert abs(page.evaluate("window.scrollY") - position) < 25
            page.get_by_role("button", name="Back to top").click()
            expect(page.locator(".back-top")).to_be_hidden()
            expect(page.locator(".page-heading")).to_be_in_viewport()
            assert page.evaluate("window.scrollY") < 1
            page.goto(url + "/home")
            active = page.get_by_role("region", name="In Progress")
            expect(active.get_by_role("link", name="Page Film 61")).to_be_visible()
            active.get_by_role("link", name="Page Film 61").click()
            expect(dialog.get_by_label("Watch status")).to_have_value("In Progress")
            page.keyboard.press("Escape")
            csrf = page.locator('[name="csrf-token"]').get_attribute("content")
            edited = page.request.post(url + active.get_by_role("link", name="Page Film 61").get_attribute("href") + "/edit",
                                       form={"csrf": csrf, "description": "A detailed overview. " * 90, "original_language": "ko"})
            assert edited.ok
            active.get_by_role("link", name="Page Film 61").click()
            expect(dialog.get_by_role("link", name="More info")).to_be_visible()
            expect(dialog.locator("[data-play]")).to_have_css("opacity", "0")
            dialog.locator(".poster").hover()
            expect(dialog.locator("[data-play]")).to_have_css("opacity", "1")
            page.evaluate("window.playCount = 0; document.addEventListener('shelfspace:play', () => window.playCount++)")
            dialog.locator(".poster").click(position={"x": 12, "y": 12})
            assert page.evaluate("window.playCount") == 0
            dialog.locator("[data-play]").click()
            assert page.evaluate("window.playCount") == 1
            dialog.locator(".item-backdrop").evaluate("image => image.decode()")
            if snapshots:
                page.screenshot(path=str(Path(snapshots) / "stage5-title.png"))
            for width, height in ((390, 844), (1280, 720), (1366, 768), (1920, 1080)):
                page.set_viewport_size({"width": width, "height": height})
                assert dialog.locator(".dialog-surface").bounding_box()["height"] <= height
            page.set_viewport_size({"width": 1920, "height": 900})
            dialog.get_by_role("link", name="More info").click()
            expect(page.locator(".title-copy .description")).to_have_text("A detailed overview. " * 90)
            wait_for_page_check(page, 'document.querySelector(".movie-flag use")?.getBBox().width > 0')
            page.goto(url + "/home")
            page.locator("#library-nav").get_by_role("link", name="TV Shows").click()
            page.locator(".page-heading").get_by_role("link", name="Add item").click()
            dialog.get_by_label("Title", exact=True).fill("Night Station")
            dialog.get_by_role("button", name="Save manually").click()
            dialog.get_by_role("link", name="More info").click()
            page.locator("#seasons .section-heading [data-add-season]").click()
            season_dialog = page.locator(".season-dialog")
            season_dialog.get_by_label("Total seasons").fill("3")
            season_dialog.get_by_role("button", name="Save season count").click()
            page.locator("#seasons .section-heading [data-add-season]").click()
            expect(season_dialog.locator("select[name=number] option")).to_have_count(3)
            expect(season_dialog.locator("input[type=number], [name=provider]")).to_have_count(0)
            season_dialog.get_by_label("Season number").select_option("2")
            season_dialog.get_by_role("button", name="Add season").click()
            page.wait_for_url("**#seasons")
            show_url = page.url.split("#")[0]
            quick = page.locator(".quick-season")
            page.get_by_role("button", name="Quick add Season 03").click()
            expect(quick.get_by_role("heading")).to_have_text("Add Season 03")
            quick.get_by_role("button", name="Add to wishlist").click()
            expect(page.locator("#season-3 .wishlisted")).to_be_visible()
            page.goto(url + "/collection/wishlist/tv")
            page.get_by_role("link", name="Night Station").click()
            dialog.get_by_role("link", name="More info").click()
            expect(page).to_have_url(show_url)
            expect(page.locator(".season-card.wishlisted")).to_contain_text("Season 03")
            page.get_by_role("button", name="Remove Season 03").click()
            quick.get_by_role("button", name="Cancel").click()
            page.get_by_role("button", name="Remove Season 03").click()
            quick.get_by_role("button", name="Remove from wishlist").click()
            page.get_by_role("button", name="Quick add Season 03").click()
            quick.get_by_role("button", name="Add to collection").click()
            expect(page.get_by_role("link", name="Season 03")).to_be_visible()
            page.get_by_role("button", name="Remove Season 03").click()
            quick.get_by_role("button", name="Remove from collection").click()
            expect(page.get_by_role("button", name="Quick add Season 03")).to_be_visible()
            page.get_by_role("link", name="Season 02").click()
            page.get_by_label("Episode count").fill("8")
            page.get_by_role("button", name="Save season").click()
            expect(page.locator(".episode")).to_have_count(8)
            expect(page.locator(".episode [data-play]")).to_have_count(8)
            page.locator(".season-edit summary").click()
            expect(page.get_by_role("button", name="Refresh season")).to_be_visible()
            page.goto(url + "/settings#storage")
            page.get_by_role("button", name="Download missing TV artwork").click()
            expect(page.locator("[data-offline-art] output")).to_contain_text("No missing images")
            page.locator(".brand").click()
            page.locator(".analytics-tiles").get_by_role("link", name="Stats for Nerds").click()
            expect(page.get_by_role("heading", name="Stats for Nerds")).to_be_visible()
            wait_for_page_check(page, "() => Boolean(window.Chart && Chart.getChart(document.querySelector('canvas')))")
            for width, height in ((390, 844), (1280, 720), (1366, 768), (1920, 1080),
                                  (2560, 1440), (3840, 2160)):
                page.set_viewport_size({"width": width, "height": height})
                wait_for_page_check(page, "() => document.documentElement.scrollWidth === document.documentElement.clientWidth")
            page.set_viewport_size({"width": 1920, "height": 900})
            snapshots = os.environ.get("SHELFSPACE_SMOKE_SNAPSHOTS")
            if snapshots:
                page.screenshot(path=str(Path(snapshots) / "analytics-overview.png"))
            tabs = page.get_by_role("navigation", name="Statistics sections")
            tabs.get_by_role("link", name="Ratings").click()
            expect(page.get_by_role("heading", name="Rating coverage by media")).to_be_visible()
            tabs.get_by_role("link", name="Storage").click()
            expect(page.get_by_text("Actual application storage", exact=True)).to_be_visible()
            expect(page.locator("[data-storage-result] table")).to_be_attached()
            page.locator("[data-quality-profile]").select_option("custom")
            expect(page.get_by_role("spinbutton", name="Custom bitrate (Mbps)")).to_be_visible()
            page.locator("#library-nav").get_by_role("link", name="Home").click()
            page.locator(".analytics-tiles").get_by_role("link", name="Just for Fun").click()
            expect(page.get_by_role("heading", name="Just for Fun")).to_be_visible()
            if snapshots:
                page.screenshot(path=str(Path(snapshots) / "analytics-fun.png"))
            year_browser = page.locator("[data-year-url]")
            year_browser.get_by_role("button", name="Movies").click()
            expect(year_browser.locator("[data-year-status]")).to_have_text("8 titles from 1998")
            expect(year_browser.locator("[data-year-result] a")).to_have_count(8)
            assert year_browser.evaluate("""panel =>
                getComputedStyle(panel, "::before").backgroundSize.endsWith("cover") &&
                Math.abs(panel.querySelector("[data-year-result]").getBoundingClientRect().right -
                    panel.querySelector("[data-year-result] a:last-child").getBoundingClientRect().right) < 2
            """)
            year_browser.locator("[data-year-result] a").first.click()
            expect(dialog).to_be_visible()
            page.keyboard.press("Escape")
            page.emulate_media(reduced_motion="reduce")
            page.reload()
            page.get_by_role("button", name="View slideshow").click()
            expect(page.locator("[data-wrap]")).to_be_visible()
            page.keyboard.press("ArrowRight")
            expect(page.locator("[data-wrap-counter]")).to_have_text("2 / " + str(page.locator("[data-wrap-slide]").count()))
            page.keyboard.press("Escape")
            expect(page.locator("[data-wrap]")).to_be_hidden()
            page.get_by_role("button", name="Pick a game").click()
            expect(page.locator("[data-picker-result] a")).to_be_visible()
            page.locator("[data-picker-result] a").click()
            expect(dialog).to_be_visible()
            page.keyboard.press("Escape")
            page.locator("#library-nav").get_by_role("link", name="Home").click()
            page.get_by_role("link", name="Pick a random title").click()
            expect(page.locator(".title-page h1")).to_be_visible()
            page.get_by_role("link", name="Settings").click()
            with page.expect_download() as download:
                page.get_by_role("button", name="Create portable backup").click()
            assert download.value.suggested_filename.endswith(".zip")
            backup = Path(temporary) / "download.zip"
            download.value.save_as(backup)
            picker = page.locator("#backup").get_by_label("Shelfspace backup", exact=True)
            picker.hover()
            picker_background = picker.evaluate(
                'input => getComputedStyle(input, "::file-selector-button").backgroundColor')
            assert picker_background != "rgb(239, 239, 239)"
            picker.set_input_files(backup)
            page.get_by_label("Replace collection with this backup").check()
            page.get_by_role("button", name="Restore backup").click()
            expect(page.get_by_text("Backup restored.", exact=False)).to_be_visible()
            page.get_by_role("link", name="Shelfspace Transfer", exact=True).click()
            expect(page.get_by_role("heading", name="Shelfspace Transfer")).to_be_visible()
            page.get_by_role("button", name="Prepare export").click()
            expect(page.get_by_text("Your verified Shelfspace Transfer archive is ready to download.")).to_be_visible()
            with page.expect_download() as transfer_download:
                page.get_by_role("link", name="Download .shelfspace archive").click()
            assert transfer_download.value.suggested_filename.endswith(".shelfspace")
            transferable = Path(temporary) / "collection.shelfspace"
            transfer_download.value.save_as(transferable)
            page.get_by_label("Shelfspace Transfer archive").set_input_files(transferable)
            page.get_by_role("button", name="Validate archive").click()
            expect(page.get_by_text("Archive validated", exact=True)).to_be_visible()
            page.get_by_role("button", name="Cancel import").click()
            expect(page.get_by_text("Import cancelled.", exact=False)).to_be_visible()
            page.get_by_label("Shelfspace Transfer archive").set_input_files(transferable)
            page.get_by_role("button", name="Validate archive").click()
            expect(page.get_by_text("Archive validated", exact=True)).to_be_visible()
            page.get_by_label("Replace the current collection").check()
            page.get_by_role("button", name="Replace collection").click()
            expect(page.get_by_text("Collection imported.", exact=False)).to_be_visible()
            if server_archive:
                expect(page.get_by_role("button", name="Exit Shelfspace")).to_have_count(0)
            else:
                page.get_by_role("button", name="Exit Shelfspace").click()
                expect(page.get_by_role("heading", name="Shelfspace is closing")).to_be_visible()
            assert not errors, errors
            browser.close()
        if not server_archive:
            process.wait(timeout=12)
            assert not state.exists()
        print("Browser and launcher smoke passed.")
    finally:
        if process.poll() is None:
            if os.name == "nt" and packaged_desktop:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
            else:
                process.terminate()
            process.wait(timeout=10)
