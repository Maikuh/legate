# Legate

Decky Loader plugin with controller, lighting, power and fan settings for the original Lenovo Legion Go (8APU1) on SteamOS-style Linux, covering many of the same settings as Lenovo's Legion Space app. It talks to the hardware through the kernel's `hid-lenovo-go` driver, the controller's own configuration protocol and Lenovo's ACPI methods.

Developed against one handheld: Legion Go 8APU1, BIOS N3CN40WW, CachyOS (kernel 7.3, InputPlumber, power-profiles-daemon). Other setups may work but are untested.

## Requirements

| Feature                                                   | Needs                                                      |
| --------------------------------------------------------- | ---------------------------------------------------------- |
| Lighting, rumble, touchpad, gyro, sleep timer             | The `hid-lenovo-go` kernel driver                          |
| Back buttons, triggers, sticks, button layout, right gyro | The controller's configuration interface (USB `17ef:61eb`) |
| Cooling, power button light, full fan speed               | `acpi_call` (`/proc/acpi/call`)                            |
| Charge limit                                              | The kernel's battery charge types, otherwise `acpi_call`   |

Legate shows each section only when its interface exists, so a missing requirement hides that section rather than breaking the plugin.

### Check your system

Download the check script attached to every release and run it on the handheld (Desktop Mode terminal or SSH). It only reads, and tells you how to fix anything missing:

```bash
curl -fsSLO https://github.com/Maikuh/legate/releases/latest/download/legate-check.py
```

```bash
python3 legate-check.py
```

Or check each requirement yourself:

| Requirement   | Command                                         | Good result                                                       |
| ------------- | ----------------------------------------------- | ----------------------------------------------------------------- |
| Kernel driver | `ls /sys/bus/hid/drivers/hid-lenovo-go/`        | An entry starting with `0003:17EF:61EB`                           |
| Controller    | `lsusb -d 17ef:61eb`                            | One line listing the Lenovo controller                            |
| acpi_call     | `ls /proc/acpi/call`                            | The path is printed, not "No such file or directory"              |
| Charge limit  | `cat /sys/class/power_supply/BAT*/charge_types` | The list includes `Long_Life` (otherwise Legate uses `acpi_call`) |

If the **kernel driver** is missing, your kernel is too old or built without it; CachyOS kernels include it. If the **controller** is missing, attach both controllers and set them to XInput mode.

If **acpi_call** is missing, load it when your kernel already ships the module:

```bash
sudo modprobe acpi_call
```

If that fails, install it for your exact kernel. On Arch-based systems that is the `acpi_call-dkms` package plus the headers for your running kernel, then the `modprobe` above. To load it at every boot:

```bash
echo acpi_call | sudo tee /etc/modules-load.d/acpi_call.conf
```

After a kernel update, run the check again: "Invalid module format" means the module was built for another kernel, and "Key was rejected" means your system only loads signed modules.

## Install

1. In Decky, enable developer mode and use **Install Plugin from ZIP** with `Legate-VERSION.zip` from the [releases page](https://github.com/Maikuh/legate/releases).
2. Open Legate from the Quick Access menu. Legate writes to the device only when you change a setting, with one exception: after sleep it puts back the ring brightness Steam faded to 0. Turn off _Restore brightness after sleep_ to stop that. _Match power profile_, off by default, also writes the ring colour whenever the profile changes.

Legate runs its backend as root, because controller configuration, `/proc/acpi/call` and some sysfs nodes need it. Read `main.py` and `py_modules/` before installing if that matters to you.

### Update

Versions after 0.5.0 update from the panel; 0.5.0 and older need the ZIP installed by hand once more. When a newer release exists, _Check now_ at the bottom of the panel becomes **Update to vX.Y.Z**. Legate downloads it, checks it against the SHA-256 GitHub publishes for the file, and hands it to Decky, which asks before installing. Your settings are kept.

_Check for updates_, above that button, asks GitHub's API for the latest release when Legate starts and every 6 hours. It sends nothing about you or your device beyond what any web request does, and you can turn it off and use _Check now_ instead.

## What it does

The panel is one scrolling list.

| Section                       | Settings                                                                                                                                                                                                                                                                                                   | Status on the test unit                                                                                         |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| **Back buttons**              | Firmware mapping for Y1, Y2, Y3, M2, M3 and the controller's Windows/Linux mode. Hidden while InputPlumber runs, because Steam then gets the back buttons as paddles; remap them in Steam instead.                                                                                                         | Mappings verified with the diagnostic CLI                                                                       |
| **Wheel**                     | _Wheel click_ sends a gamepad button or key instead of a middle click (off by default). Needs InputPlumber.                                                                                                                                                                                                | Click signal measured; the mapping has not been tried on hardware                                               |
| **Layout, triggers & sticks** | Legion Space's _Switch button layout_ (View ↔ Legion L, Menu ↔ Legion R), trigger travel, stick dead zones and response curves. Optional _Read when panel opens_.                                                                                                                                          | Layout swap verified; analog writes verified by readback                                                        |
| **Lighting**                  | Effect, brightness, 15 colour presets and Custom (hue/saturation strip or hex code), behind _Change lighting in Legate_ (off by default). _Restore brightness after sleep_ puts back the brightness Steam's sleep fade leaves at 0. _Match power profile_ gives the rings the power button light's colour. | Verified, including restore after sleep; _Match power profile_ not yet tried on hardware                        |
| **Controller**                | Rumble strength and style, alerts, touchpad, touch feedback, left and right gyro, _Sleep after_ (5–60 min or Never, both controllers).                                                                                                                                                                     | _Sleep after_ Never verified; the rest not yet verified on hardware                                             |
| **Power**                     | Limit charging to 80%, power button light, light while asleep.                                                                                                                                                                                                                                             | Verified                                                                                                        |
| **Battery**                   | Charge, charging state and power draw, battery health (full charge vs design capacity, in Wh), charge cycles. Read only, from the kernel.                                                                                                                                                                  | Fields confirmed on the test unit                                                                               |
| **Cooling**                   | Live CPU temperature and fan RPM, power profile, full fan speed, fan curve editor (Custom profile only), _Restore my curve at startup_, _Slow boost (SPPT)_ and _Fast boost (FPPT)_ above Steam's TDP (off by default).                                                                                    | Readout, full speed, curve editor, startup restore and Fast boost verified; Slow boost control not yet verified |
| **Virtual gamepad**           | Optional software remapping through a virtual pad (collapsed by default).                                                                                                                                                                                                                                  | Offline tests only                                                                                              |

### Things to know

- **The fan curve only applies in Lenovo's Custom profile.** When the system manages the profile (Steam's performance settings, power-profiles-daemon), Legate shows it read-only. The firmware reloads its default curve at every boot; turn on _Restore my curve at startup_ to re-apply your last saved curve once Custom is active. See [FAN.md](FAN.md).
- **Back buttons can be remapped only on verified controller firmware:** MCU `260422a` with both halves on `260310a`. On other versions Legate shows the mappings read-only, because writing them has not been tested there. The [requirements check](#check-your-system) prints your versions; a [hardware report](https://github.com/Maikuh/legate/issues/new?template=hardware_report.yml) helps to add more.
- **Only the wheel's click can be remapped, not scrolling.** On the test unit the controller often reports the wrong scroll direction, so mapping it would misfire. Holding the wheel for 5 seconds is Lenovo's own switch that turns the wheel off and on, so do not map it to something you hold.
- **Boost goes above Steam's TDP limit.** Steam sets the sustained, slow and fast limits to the same value, so its slider is normally a hard cap. _Slow boost_ and _Fast boost_ raise the last two. Slow boost works like a higher TDP: under a constant load, power stayed near the raised limit for the whole 5-minute test. Steam still owns the TDP, and boost only applies in the Custom profile.
- **Steam applies its own ring lighting** each time it starts (boot, and switching to and from Desktop Mode), so set your everyday colour and brightness in Steam's lighting setting. Changes made in Legate last until Steam restarts, which is why Legate's lighting controls are off by default. _Match power profile_ is the exception: it puts its colour back after Steam's.
- **Right gyro is written directly to the controller.** The kernel driver's right-side gyro switch controls IMU bypass instead (a driver bug in Linux 7.3 and master), so Legate sends the controller's own command.
- **Reading controller settings can pause input for about a second** when the kernel driver does not pass the reply through; Legate then claims the vendor interface briefly.
- **Do not run another tool that writes the same settings** (Handheld Daemon's power or fan options, other lighting or mapping plugins). Two writers will undo each other.
- Uninstalling Legate does not revert device settings.

## Troubleshooting

Errors appear under the setting that failed, and problems reading the controller at the top of the panel. Decky's plugin log for Legate has the full traceback.

If a section you expect is missing, run the [requirements check](#check-your-system). When reporting a bug, include the output of `python3 legate-check.py --details`.

## More detail

- [FAN.md](FAN.md): fan curve model, profile ownership, startup restore, ACPI methods and rollback.
- [docs/architecture.md](docs/architecture.md): code map, where each setting comes from, write rules, transports.
- [docs/protocol.md](docs/protocol.md): controller and Lenovo ACPI formats with their evidence.
- [docs/hardware-record.md](docs/hardware-record.md): what has been verified on the test unit, and known gaps.
- [tools/README.md](tools/README.md): the requirements check, the wake logger and the controller diagnostic.
- [CHANGELOG.md](CHANGELOG.md): release notes.

## Development

### Repository layout

| Path                                              | Contents                                                                                                                                                                                        |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `main.py`, `py_modules/`                          | Python backend (Decky RPCs, controller protocol, ACPI, power, virtual gamepad)                                                                                                                  |
| `src/`                                            | React frontend for the Quick Access panel                                                                                                                                                       |
| `plugin.json`, `package.json`, `rollup.config.js` | Decky plugin manifest and build (Decky's Rollup preset)                                                                                                                                         |
| `tests/`                                          | Python tests against simulated hardware and the compiled-bundle UI flow test                                                                                                                    |
| `preview/`                                        | Optional browser preview with a simulated backend                                                                                                                                               |
| `docs/`                                           | Developer documentation                                                                                                                                                                         |
| `tools/`                                          | `legate-check.py` (read-only requirements check attached to each release), `legate-wake-log.py` (sleep and wake logger) and `legate-diagnostic.py` (controller diagnostic and mapping recovery) |
| `scripts/`                                        | `changelog.mjs` (changelog step of a release) and `package.py` (install archive and release notes)                                                                                              |
| `.github/workflows/`                              | CI and tag-triggered release                                                                                                                                                                    |

### Build and test

Needs Node 24, pnpm (version pinned in `package.json`; `corepack enable` or a matching install) and Python 3.12 or newer. pnpm matches the toolchain Decky's plugin store builds with. All tests run offline against simulated hardware.

```bash
pnpm install --frozen-lockfile --ignore-scripts
```

```bash
pnpm lint && pnpm fmt:check && pnpm exec tsc --noEmit && pnpm run build && node tests/test-ui.mjs && python3 -m unittest
```

The Python linter and type checker are pinned in `requirements-dev.txt`; install them in a virtual environment:

```bash
pip install -r requirements-dev.txt
```

```bash
ruff check . && mypy
```

```bash
python3 scripts/package.py
```

`package.py` writes `build/Legate-VERSION.zip` (install with Decky's _Install Plugin from ZIP_) plus a SHA-256 file. It refuses a bundle built for another version or older than the files in `src/`.

```bash
pnpm run preview
```

This builds the panel and serves it with a simulated backend at `http://127.0.0.1:8766/`; the query parameters listed in `preview/mock.js` select failure scenarios. It is not a substitute for checking the real Decky panel.

### Release

Every change that users would notice gets a line under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md). Releases are cut locally from an up-to-date `main` by the maintainer, whose push is allowed past the branch's pull-request rule:

```bash
pnpm run release patch
```

`pnpm run release` is `pnpm version` with a conventional commit message. It refuses to run with nothing under `## [Unreleased]` (`preversion`), bumps `package.json`, moves the Unreleased notes under the new version (`version`), commits `chore(release): vX.Y.Z`, creates the tag and pushes both (`postversion`). Use `minor` or `major` instead of `patch` as needed.

Pushing a `vX.Y.Z` tag starts the **Release** workflow, which checks that the tag matches `package.json`, runs the full test suite and publishes the release with notes taken from the changelog.

### Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, `chore:`) and conventional branch names (`feat/…`, `fix/…`).
- Hardware claims in docs say whether they were observed on the test unit or inferred from code.
- Never commit Lenovo binaries, decompiled code or controller backups.

## Contributing

Bug reports, hardware reports from other setups and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md), and report security problems as described in [SECURITY.md](SECURITY.md).

## License

Legate is free software under the [GNU General Public License v3.0 or later](LICENSE). Bundled dependencies keep their own licenses (`@decky/api` LGPL-2.1, `react-icons` MIT, `tslib` 0BSD).
