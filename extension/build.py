"""Package the same practice client for Chromium and Tampermonkey."""
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
manifest = json.loads((HERE / "manifest.json").read_text())
version = manifest["version"]
script = (ROOT / "hiraku.user.js").read_text()
assert f"@version      {version}\n" in script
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
out = ROOT / "downloads"
out.mkdir(exist_ok=True)
with ZipFile(out / f"Caruana-Bullet-{version}-Chrome.zip", "w", ZIP_DEFLATED) as bundle:
    for name in ("manifest.json", "popup.html", "popup.js"):
        bundle.write(HERE / name, name)
    bundle.writestr("content.js", prefix + content + "\n})();\n")
    bundle.writestr("README.md", guide)
with ZipFile(out / f"Tal-Caruana-{version}.zip", "w", ZIP_DEFLATED) as bundle:
    bundle.writestr("hiraku.user.js", script)
    bundle.writestr("Copy-Paste.txt", script)
    bundle.writestr("README.md", guide)
