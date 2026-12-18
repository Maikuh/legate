// Changelog step of `pnpm version`, wired through the preversion and version scripts.
//   check    fail unless CHANGELOG.md has notes under [Unreleased]
//   release  move those notes under the version pnpm just set, dated today
import { readFileSync, writeFileSync } from "node:fs";

const file = new URL("../CHANGELOG.md", import.meta.url);
const text = readFileSync(file, "utf8");
const unreleased = /^## \[Unreleased\]\n([\s\S]*?)(?=^## \[|(?![\s\S]))/m.exec(text);

if (!unreleased?.[1].trim()) {
  console.error("changelog: nothing under [Unreleased] in CHANGELOG.md");
  process.exit(1);
}

const mode = process.argv[2];
if (mode === "release") {
  const version = process.env.npm_package_version;
  if (!version) {
    console.error("changelog: run through pnpm version");
    process.exit(1);
  }
  const today = new Date().toISOString().slice(0, 10);
  const head = `## [Unreleased]\n\n## [${version}] - ${today}\n\n${unreleased[1].trim()}\n\n`;
  const rest = text.slice(unreleased.index + unreleased[0].length);
  writeFileSync(file, text.slice(0, unreleased.index) + head + rest);
} else if (mode !== "check") {
  console.error("changelog: expected check or release");
  process.exit(1);
}
