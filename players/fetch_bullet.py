"""Download Caruana's public standard 1+0 games, one month at a time."""
import json
from pathlib import Path
import sys
import time
import urllib.request

BASE = "https://api.chess.com/pub/player/fabianocaruana/games"


def fetch(url):
    request = urllib.request.Request(url, headers={
        "User-Agent": "maia-bot research github.com/p4stuckonrepeat/maia-bot"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def download(folder):
    folder.mkdir(exist_ok=True, parents=True)
    for url in reversed(fetch(BASE + "/archives")["archives"]):
        if not url.startswith(BASE + "/"):
            raise ValueError("Unexpected archive URL")
        target = folder / (url[-7:].replace("/", "-") + ".json")
        if target.exists():
            continue
        games = [g for g in fetch(url)["games"] if g["time_class"] == "bullet"
                 and g["rules"] == "chess" and g["time_control"] == "60"]
        target.write_text(json.dumps(games))
        time.sleep(.25)


if __name__ == "__main__":
    download(Path(sys.argv[1]))
