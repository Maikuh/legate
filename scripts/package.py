#!/usr/bin/env python3
"""Build the Decky install archive and, optionally, release notes for the current version.

Run after `pnpm run build`. Writes build/Legate-VERSION.zip and its .sha256.
"""
import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import NoReturn

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT
OUT = ROOT / "build"
FILES = ["main.py", "plugin.json", "package.json", "dist/index.js", "README.md", "FAN.md"]
# Fixed timestamp keeps the archive byte-identical for identical inputs.
EPOCH = (1980, 1, 1, 0, 0, 0)


def fail(message) -> NoReturn:
    sys.exit(f"package: {message}")


def version():
    return json.loads((PLUGIN / "package.json").read_text())["version"]


def check(current, tag):
    if tag and tag != "v" + current:
        fail(f"tag {tag} does not match package.json version {current}")
    if json.loads((PLUGIN / "plugin.json").read_text())["name"] != "Legate":
        fail("plugin.json name is not Legate")
    bundle = PLUGIN / "dist/index.js"
    if not bundle.exists() or f'version = "{current}"' not in bundle.read_text():
        fail("dist/index.js is missing or stale; run pnpm run build")
    sources = [PLUGIN / "package.json", PLUGIN / "plugin.json", *(PLUGIN / "src").rglob("*.ts*")]
    newer = [p.name for p in sources if p.stat().st_mtime > bundle.stat().st_mtime]
    if newer:
        fail(f"{', '.join(newer)} changed after dist/index.js was built; run pnpm run build")


def archive(current):
    members = FILES + sorted(p.relative_to(PLUGIN).as_posix() for p in (PLUGIN / "py_modules").glob("*.py"))
    OUT.mkdir(exist_ok=True)
    target = OUT / f"Legate-{current}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in members:
            info = zipfile.ZipInfo(f"Legate/{name}", EPOCH)
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, (PLUGIN / name).read_bytes())
        info = zipfile.ZipInfo("Legate/LICENSE", EPOCH)
        info.external_attr = 0o644 << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(info, (ROOT / "LICENSE").read_bytes())
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    (OUT / f"{target.name}.sha256").write_text(f"{digest}  {target.name}\n")
    return target, digest


def notes(current):
    text = (ROOT / "CHANGELOG.md").read_text()
    match = re.search(rf"^## \[{re.escape(current)}\][^\n]*\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    if not match or not match.group(1).strip():
        fail(f"CHANGELOG.md has no notes for {current}")
    return match.group(1).strip() + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="fail unless this tag names the package.json version, e.g. v0.1.0")
    parser.add_argument("--notes", type=Path, help="also write this version's CHANGELOG section here")
    args = parser.parse_args()
    current = version()
    check(current, args.tag)
    target, digest = archive(current)
    if args.notes:
        args.notes.write_text(notes(current))
    print(f"{target.relative_to(ROOT)}  sha256 {digest}")


if __name__ == "__main__":
    main()
