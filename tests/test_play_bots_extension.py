"""Exercise the packaged popup and content script with simulated extension storage."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
version = json.loads((root / "extension/manifest.json").read_text())["version"]
fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
origin = "https://www.chess.com"
server = "https://maia-bot.fly.dev"

with TemporaryDirectory() as folder, sync_playwright() as pw:
    path = Path(folder) / "extension"
    with ZipFile(root / "downloads" / f"Toby-Alter-Ego-{version}-Chrome.zip") as bundle:
        bundle.extractall(path)
    manifest = json.loads((path / "manifest.json").read_text())
    assert manifest["manifest_version"] == 3 and manifest["permissions"] == ["storage"]
    script = path / manifest["content_scripts"][0]["js"][0]
    assert all(x not in script.read_text() for x in ("proveQueue", "genMoves", "applyMove", "practicalIdeas", "smartPremove")) and "repertoire" not in script.read_text()
    browser = pw.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE", "/usr/bin/chromium"),
                                 headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(6000)
    saved = {}
    page.expose_function("readStorage", lambda key: {key: saved.get(key)})
    page.expose_function("writeStorage", lambda values: saved.update(values))
    page.expose_function("removeStorage", lambda key: saved.pop(key, None))
    page.add_init_script("""window.chrome.storage = {local: {
        get: key=>window.readStorage(key), set: values=>window.writeStorage(values),
        remove: key=>window.removeStorage(key)
    }}""")
    page.route("https://fixture.test/popup.html", lambda r: r.fulfill(
        content_type="text/html", body=(path / manifest["action"]["default_popup"]).read_text()))
    page.route("https://fixture.test/popup.js", lambda r: r.fulfill(
        content_type="text/javascript", body=(path / "popup.js").read_text()))
    page.goto("https://fixture.test/popup.html")
    page.locator("#status").filter(has_text="required").wait_for()
    page.fill("#key", "fixture-key")
    page.click("button:text('Save')")
    page.locator("#status").filter(has_text="Key saved").wait_for()
    calls = []

    def respond(route):
        req = route.request
        headers = {"Access-Control-Allow-Origin": origin, "Access-Control-Allow-Headers": "content-type,x-move-key",
                   "Access-Control-Allow-Methods": "GET,POST,OPTIONS"}
        if req.method == "OPTIONS":
            route.fulfill(status=204, headers=headers)
            return
        if req.url == server + "/health":
            route.fulfill(json={"ok": True}, headers=headers)
            return
        assert req.headers.get("x-move-key") == "fixture-key"
        body = req.post_data_json
        if req.url == server + "/premoves":
            assert body["plan_version"] == 5 and body["personality"] == "hiraku"
            route.fulfill(json={"player":"hikaru", "plan_version":5, "fen":fen, "frames":[
                {"kind":"white","trigger":"c7c5","move":"g1f3","positions":[fen]},
                {"kind":"play","move":"g1f3","positions":[
                    "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"]}
            ]}, headers=headers)
            return
        calls.append((req.url, body))
        assert req.url == server + "/move"
        route.fulfill(json={"player":"hikaru","backend_model":"toby-2.1","backend_selector":"alter-ego-v1",
                            "personality":"hiraku","style_version":"tuned-v1","book_count":40,"uci":"b1c3"}, headers=headers)

    page.route(origin + "/**", lambda r: r.fulfill(content_type="text/html", body=
        f'<wc-chess-board orientation="white" fen="{fen}" style="display:block;width:500px;height:500px"></wc-chess-board>'))
    page.route(server + "/**", respond)
    page.goto(origin + "/play/computer")
    page.add_script_tag(path=str(script))
    page.locator('svg.bot-overlay line[stroke="#ffffff"][data-move="g1f3"]').wait_for()
    page.wait_for_timeout(180)
    assert not page.locator('svg.bot-overlay line[stroke="#ff4242"]').count()
    assert not calls
    assert "fixture-key" not in page.evaluate("JSON.stringify(localStorage)")
    page.locator("wc-chess-board").evaluate("(b,f) => b.setAttribute('fen',f)",
        "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
    page.locator('svg.bot-overlay line[stroke="#87e4d2"]').wait_for()
    assert not page.locator('svg.bot-overlay line[stroke="#ff4242"]').count()
    assert len(calls)==1
    assert page.locator('svg.bot-overlay line[stroke="#87e4d2"]').get_attribute("data-move")=="b1c3"
    page.keyboard.press("Escape")
    page.locator('svg.bot-overlay line[stroke="#87e4d2"]').wait_for()
    page.wait_for_timeout(250)
    assert len(calls) == 1 and calls[-1][1]["observed_positions"] == [fen]
    page.goto(origin + "/play/online")
    page.add_script_tag(path=str(script))
    page.wait_for_timeout(250)
    assert not page.locator("#hk-panel").count() and len(calls) == 1
    context.close()
    browser.close()
    print("ZIP assets, simulated key storage, CORS, Alter Ego reply and practice guard passed")
