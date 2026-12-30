"""Build Chrome separately. The source userscript remains on its original policy."""
import argparse
import json
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
manifest = json.loads((HERE / "manifest.json").read_text())
version = manifest["version"]
script = (ROOT / "hiraku.user.js").read_text()
parser = argparse.ArgumentParser()
parser.add_argument("--userscript", action="store_true", help="Also rebuild the unchanged userscript package")
args = parser.parse_args()
script_version = re.search(r"@version\s+([0-9.]+)", script).group(1)
guide = (ROOT / "Hiraku-userscript.md").read_text()
# Chromium content scripts have their own isolated JavaScript environment.
# Keep the existing key APIs private to that environment.
prefix = """(async () => {
  const values = await chrome.storage.local.get('hiraku.private.move-key.v1');
  const GM_getValue = (key, fallback) => values[key] ?? fallback;
  const GM_setValue = (key, value) => chrome.storage.local.set({[key]: value});
  const GM_deleteValue = key => chrome.storage.local.remove(key);
"""
content = script.split("// ==/UserScript==", 1)[1]
content = content.replace("mode:'rapid',personality:'tal'", "mode:'bullet',personality:'hiraku'", 1)
content = content.replace('by your userscript manager when supported', 'in extension storage')
# Only content.js opts in. Both preview and live requests use moveBody.
def chrome_only(original, replacement):
    global content
    if content.count(original) != 1:
        raise ValueError(f"Unexpected client source for {original!r}")
    content = content.replace(original, replacement)


chrome_only("return {fen:snap.state.fen,observed_positions:",
            "return {extension_policy:'chrome-ideas-1',fen:snap.state.fen,observed_positions:")
chrome_only("settings.mode==='bullet' && settings.personality==='hiraku'", "settings.mode==='bullet'")
chrome_only("if(!matches||d.personality", "if((d.toby_used&&d.gameplay!=='chrome-ideas-1')||!matches||d.personality")
chrome_guide = (HERE / "README.md").read_text() + "\n## Chrome or Edge" + guide.split("## Chrome or Edge", 1)[1]
chrome_guide = chrome_guide.replace("Version " + script_version, "Version " + version)
out = ROOT / "downloads"
out.mkdir(exist_ok=True)
with ZipFile(out / f"Toby-Alter-Ego-{version}-Chrome.zip", "w", ZIP_DEFLATED) as bundle:
    for name in ("manifest.json", "popup.html", "popup.js"):
        bundle.write(HERE / name, name)
    bundle.writestr("content.js", prefix + content + "\n})();\n")
    bundle.writestr("README.md", chrome_guide)
if args.userscript:
    with ZipFile(out / f"Tal-Hikaru-{script_version}.zip", "w", ZIP_DEFLATED) as bundle:
        bundle.writestr("hiraku.user.js", script)
        bundle.writestr("Copy-Paste.txt", script)
        bundle.writestr("README.md", guide)
