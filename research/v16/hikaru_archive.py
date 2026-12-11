"""Cache all published Hikaru standard Bullet and Blitz games by archive month."""
import argparse
import gzip
import json
from pathlib import Path
import time
from urllib.request import Request, urlopen

INDEX = "https://api.chess.com/pub/player/hikaru/games/archives"


def get(url):
    for attempt in range(3):
        try:
            request = Request(url, headers={"User-Agent": "MaiaBot offline research"})
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    archives = get(INDEX)["archives"]
    print(f"{len(archives)} published months", flush=True)
    counts = dict(bullet=0, blitz=0)
    failed = []
    for index, archive in enumerate(reversed(archives), 1):
        month = "-".join(archive.split("/")[-2:])
        path = args.directory / f"{month}.json.gz"
        try:
            if not path.exists():
                games = [g for g in get(archive)["games"] if g.get("rules") == "chess"
                         and g.get("time_class") in counts and g.get("pgn")]
                with gzip.open(path.with_suffix(".tmp"), "wt", encoding="utf-8") as handle:
                    json.dump(games, handle, separators=(",", ":"))
                path.with_suffix(".tmp").replace(path)
                time.sleep(.2)
            else:
                with gzip.open(path, "rt", encoding="utf-8") as handle:
                    games = json.load(handle)
            for game in games:
                counts[game["time_class"]] += 1
        except (OSError, ValueError, KeyError) as exc:
            failed.append(month)
            print(f"{month}: {exc}", flush=True)
        if index % 20 == 0:
            print(index, counts, flush=True)
    report = {"months": len(archives), "failed": failed, **counts}
    (args.directory / "inventory.json").write_text(json.dumps(report, indent=2) + "\n")
    print(report, flush=True)
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
