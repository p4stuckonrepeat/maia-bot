"""Build the standalone userscript with the pinned historical Tal book embedded."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
BOOK_BLOB = "604483f84d8244e722bd64892d40569771a9a8af"


def build(output, key_source=None, template=None):
    raw = (ROOT/"book-tal.json").read_bytes()
    digest = hashlib.sha1(f"blob {len(raw)}\0".encode()+raw).hexdigest()
    if digest != BOOK_BLOB:
        raise ValueError("unexpected historical book; review and pin before packaging")
    book = json.loads(raw)
    flat = {}
    for side in ("white", "black"):
        for fen, entries in book[side].items():
            if fen.split()[1] != ("w" if side == "white" else "b"):
                raise ValueError("book side mismatch")
            usable = [[u,n] for u,n in sorted(entries.items()) if isinstance(n,(int,float)) and n > 0]
            if usable:
                flat[fen] = usable
    source = Path(template or ROOT/"extensions/tal-v10.user.js").read_text()
    payload = json.dumps(flat, separators=(",", ":"), ensure_ascii=True)
    source, n = re.subn(r"/\*<tal-book>\*/.*?/\*</tal-book>\*/",
                        lambda _: "/*<tal-book>*/ "+payload+"; /*</tal-book>*/", source, flags=re.S)
    if n != 1:
        raise ValueError("exactly one book placeholder is required")
    if key_source is not None:
        match = re.search(r"const API_KEY = '([^']*)';", key_source.read_text())
        if not match or not match[1]:
            raise ValueError("the supplied private configuration has no API key")
        source = source.replace("const API_KEY = ''; // Set your private API key; never commit it.",
                                "const API_KEY = "+json.dumps(match[1])+"; // Your existing private API key.")
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(source)
    return {"file": output.name, "bytes": output.stat().st_size, "book_positions": len(flat),
            "book_blob": BOOK_BLOB}


if __name__ == "__main__":
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--output", type=Path, required=True)
    a.add_argument("--key-source", type=Path)
    args = a.parse_args()
    print(json.dumps(build(args.output, args.key_source)))
