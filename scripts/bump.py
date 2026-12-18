#!/usr/bin/env python3
"""Bump Legate's version everywhere it is recorded and close the changelog's Unreleased section.

    python3 scripts/bump.py patch|minor|major|X.Y.Z [--tag]

--tag also commits the bump as "chore(release): vX.Y.Z" and creates the annotated tag.
Pushing the tag starts the release workflow.
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "package.json"
LOCK = ROOT / "package-lock.json"
CHANGELOG = ROOT / "CHANGELOG.md"
SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def fail(message):
    sys.exit(f"bump: {message}")


def next_version(current, level):
    if SEMVER.fullmatch(level):
        if tuple(map(int, level.split("."))) <= tuple(map(int, current.split("."))):
            fail(f"{level} is not newer than {current}")
        return level
    major, minor, patch = map(int, SEMVER.fullmatch(current).groups())
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    if level == "patch":
        return f"{major}.{minor}.{patch + 1}"
    fail(f"unknown level {level}")


def replace_once(path, pattern, replacement):
    text = path.read_text()
    updated, count = re.subn(pattern, replacement, text, count=1)
    if count != 1:
        fail(f"version pattern not found in {path.relative_to(ROOT)}")
    path.write_text(updated)


def close_changelog(new, today):
    text = CHANGELOG.read_text()
    match = re.search(r"^## \[Unreleased\]\n(.*?)(?=^## \[|\Z)", text, re.S | re.M)
    if not match or not match.group(1).strip():
        fail("CHANGELOG.md has nothing under [Unreleased]")
    head = f"## [Unreleased]\n\n## [{new}] - {today}\n\n"
    CHANGELOG.write_text(text[:match.start()] + head + match.group(1).lstrip("\n").rstrip("\n") + "\n\n" + text[match.end():].lstrip("\n"))


def git(*args):
    subprocess.run(["git", "-C", str(ROOT), *args], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("level", help="patch, minor, major or an explicit X.Y.Z")
    parser.add_argument("--tag", action="store_true", help="commit the bump and create tag vX.Y.Z")
    args = parser.parse_args()

    if args.tag and subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"],
                                   capture_output=True, text=True, check=True).stdout.strip():
        fail("working tree is not clean; commit or stash first")

    current = json.loads(PACKAGE.read_text())["version"]
    new = next_version(current, args.level)
    today = datetime.date.today().isoformat()

    close_changelog(new, today)
    replace_once(PACKAGE, r'"version":\s*"[^"]+"', f'"version":"{new}"')
    lock = json.loads(LOCK.read_text())
    lock["version"] = new
    lock["packages"][""]["version"] = new
    LOCK.write_text(json.dumps(lock, indent=2) + "\n")
    print(f"{current} -> {new}")

    if args.tag:
        git("add", str(PACKAGE), str(LOCK), str(CHANGELOG))
        git("commit", "-m", f"chore(release): v{new}")
        git("tag", "-a", f"v{new}", "-m", f"Legate {new}")
        print(f"Tagged v{new}. Push with: git push --follow-tags")


if __name__ == "__main__":
    main()
