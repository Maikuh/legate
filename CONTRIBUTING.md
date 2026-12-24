# Contributing to Legate

Thanks for helping. Legate is developed and hardware-tested on a single Legion Go (see [docs/hardware-record.md](docs/hardware-record.md)), so reports and results from other units are as valuable as code.

## Ways to help

- **Report a bug** with the [bug report form](https://github.com/Maikuh/legate/issues/new?template=bug_report.yml). Include the output of `python3 legate-check.py --details` (see [Check your system](README.md#check-your-system)) and the Legate section of Decky's plugin log.
- **Report how Legate behaves on your setup** with the [hardware report form](https://github.com/Maikuh/legate/issues/new?template=hardware_report.yml), especially for features marked "not yet verified" in the README or for a BIOS, controller firmware, distro or kernel other than the test unit's.
- **Suggest a feature** with the [feature request form](https://github.com/Maikuh/legate/issues/new?template=feature_request.yml). Legate's scope is what Legion Space offers on the original Legion Go; settings Steam or the OS already handle well are usually out of scope.
- **Send a pull request.** For anything larger than a small fix, open an issue first so we can agree on the approach.

Security problems go through [SECURITY.md](SECURITY.md), not public issues.

## Development setup

Build, test and packaging commands are in the README's [Development](README.md#development) section, and [docs/architecture.md](docs/architecture.md) maps the code. Everything runs offline against simulated hardware, so you do not need a Legion Go to work on most changes.

Before opening a pull request, run the same checks as CI:

```bash
pnpm lint && pnpm fmt:check && pnpm exec tsc --noEmit && pnpm run build && node tests/test-ui.mjs && python3 -m unittest
```

```bash
ruff check . && mypy && python3 scripts/package.py
```

Ruff and mypy come from `requirements-dev.txt` (see [Build and test](README.md#build-and-test)). CI runs the Python tests on 3.12 and 3.14.

## Pull requests

- Branch from `main` with a [conventional branch](https://conventional-branch.github.io/) name (`feat/…`, `fix/…`, `docs/…`, `chore/…`).
- Use [conventional commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `chore:`, `test:`, `refactor:`). Keep each commit focused.
- Add a line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md) for every change a user would notice. Write it for users, not developers.
- Add or update tests in `tests/` for backend behaviour. New hardware paths need a simulated-hardware test.
- Update the docs your change touches (README, [FAN.md](FAN.md), files under `docs/`).
- Do not bump the version; releases are cut by the maintainer.

## Hardware changes

Legate runs as root and writes to firmware, ACPI and the controller, so changes that touch hardware get extra care:

- **Say how you know.** In code comments, docs and the pull request, state whether a behaviour was observed on hardware (which model, BIOS, controller firmware, kernel) or inferred from code, a protocol capture or another project.
- **Follow the [write rules](docs/architecture.md#write-rules).** Read first, send one SET, count it only after readback, and keep unknown formats read-only. Tests enforce this.
- **Untested on hardware is fine,** but mark it as such in the pull request so the maintainer can test it before release.

## What not to commit

- Lenovo binaries, decompiled Lenovo code or extracts from them. Describe the protocol in your own words in [docs/protocol.md](docs/protocol.md) instead.
- Controller backups, logs or captures that include serial numbers or other device identifiers.
- Build output (`dist/`, `build/`, archives).

## License

By contributing you agree that your contribution is licensed under the [GNU General Public License v3.0 or later](LICENSE), the same as the rest of Legate.
