# Changelog

All notable changes to Legate. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Legate can update itself: at the bottom of the panel, _Check now_ becomes _Update to vX.Y.Z_ when GitHub has a newer release. It downloads and verifies the new version, then Decky asks before installing it. _Check for updates_, on by default, looks when Legate starts and every 6 hours, and notifies once per version.
- _Cooling_ and _Virtual gamepad_ can be hidden again after opening them.
- _Forget firmware default_ in the fan curve editor, for when another tool's curve was recorded as the firmware's.
- _Wheel click_: pressing the right controller's wheel can send a gamepad button or a key instead of a middle click. Needs InputPlumber. Off by default; scrolling is not changed.
- Lighting: _Match power profile_ gives the stick rings the power button light's colour (blue for Quiet, white for Balanced, red for Performance, purple for Custom) and follows profile changes. Off by default.

### Changed

- Legate no longer checks the power limits every two seconds while boost is off.
- Saving several trigger, dead zone and curve changes reconnects the controller once instead of once per setting.
- `legate-check.py` shows the controller firmware and whether back buttons can be remapped on it.
- Changing one setting reads back only what it affects, so it no longer queries every controller setting twice.

### Fixed

- _Restore brightness after sleep_ could leave the rings dark or very dim when the controller reconnected a second time after wake, and gave up for good when the device went back to sleep before the rings were restored.
- Saving a preference no longer follows links planted in the settings folder, and a damaged preferences file no longer breaks the panel.
- After the virtual gamepad stopped with an error, _Windows mode_ refused to switch until Legate was restarted.
- Notifications raised while Steam restarts its interface are shown once it is back.
- Closing or updating Legate during a controller read or write now cuts it short and hands the controller back, instead of risking Decky killing it halfway.
- An unexpected error no longer stops _Restore my curve at startup_, _Restore brightness after sleep_ or boost until Legate restarts.
- Back buttons stay editable when the kernel driver passes the controller's replies through.
- Back-button edits keep only the last five recovery files in `/var/tmp`, in a format `--restore-rear` accepts.
- Moving _Brightness_ and _Speed_ within half a second of each other lost the first change.
- Errors appear under the setting that failed instead of at the bottom of the panel.
- The panel says when no controller was found, and shows power and fan switches the firmware did not answer for as unavailable instead of hiding them.
- _Firmware default_ is no longer offered as an empty fan curve before Legate has seen the firmware's own.
- The custom colour picker follows a colour changed by Steam or another program.

## [0.5.0] - 2026-12-21

### Added

- _Slow boost (SPPT)_ and _Fast boost (FPPT)_ under Cooling let power go 3, 5 or 10 W above the TDP limit set in Steam, which otherwise caps boost at the TDP. Slow boost can hold for minutes, so it works like a higher TDP; Fast boost is for short bursts. Off by default; expect more heat and battery use.
- _Sleep after_ has a _Never_ choice that turns off controller auto-sleep, as Legion Space's switch does.

## [0.4.1] - 2026-12-20

### Changed

- Lighting controls sit behind _Change lighting in Legate_, off by default, with a note that Steam re-applies its own ring colour and brightness each time it starts. _Restore brightness after sleep_ stays available.

## [0.4.0] - 2026-12-19

### Added

- The fan curve editor keeps your last edited curve as *My curve*, so trying a preset or Firmware default no longer loses it.
- A *Battery* section shows charge, power draw, battery health and charge cycles.

### Changed

- Fan speeds show as percent with rpm (for example 60% · 4500 rpm). 100% is Legion Space's top speed; the firmware's own curve reaches 115%.
- Each fan curve point is a notched slider instead of a dropdown, with the same Legion Space speeds.

### Fixed

- *Restore brightness after sleep* did nothing after a long sleep (overnight), because the system clock it used to tell Steam's fade from a chosen 0 kept running for part of the sleep.

## [0.3.1] - 2026-12-18

### Changed

- *Restore brightness after sleep* fades the rings in about half a second after the controller's driver is ready, instead of switching them on several seconds later.

### Fixed

- *Restore brightness after sleep* did nothing when the brightness had been changed shortly before sleep. It now remembers the brightness from before Steam's fade, asks the controller for its real brightness after wake (the driver's value can show a write that never reached it), and retries up to three times.
- The panel showed values from before sleep until something was changed. It now reads the controller again when reopened after 30 seconds.

## [0.3.0] - 2026-12-18

### Added

- Lighting: *Restore brightness after sleep*, on by default. Steam fades the rings to 0 before sleep, and its restore can be lost while the controller reconnects after wake; Legate then puts back the brightness from before the fade.
- `tools/legate-wake-log.py`: a log of the controller across boot, sleep and wake for diagnosing controllers or rings that stay off.

## [0.2.0] - 2026-12-18

### Changed

- Lighting hides *Speed* while the effect is Monocolor, which has no animation.

## [0.1.1] - 2026-12-18

### Added

- A Steam notification when *Restore my curve at startup* restores or re-applies the curve, or fails, even with the Legate panel closed.

### Fixed

- *Restore my curve at startup* did nothing when a Legion Space curve was already active the first time the fan editor opened: that curve was recorded as the firmware default, so saving it left nothing to restore. A Legion Space curve is no longer taken as the firmware default, and a wrongly recorded one is discarded.
- *Restore my curve at startup* now keeps checking and re-applies the saved curve when the firmware goes back to its default table later, not only once after boot. It never overwrites a curve written by another tool.
- The note under *Restore my curve at startup* says when there is no saved curve to restore.

## [0.1.0] - 2026-12-18

First release.

### Added

- Back buttons: firmware mapping for Y1, Y2, Y3, M2, M3 and the controller's Windows/Linux mode, hidden while InputPlumber passes the back buttons to Steam.
- Layout, triggers & sticks: Legion Space's *Switch button layout*, trigger travel, stick dead zones and curves, with readback after every write and an optional *Read when panel opens*.
- Lighting: effects, brightness, 15 colour presets and a Custom colour picked by hue/saturation strip or hex code.
- Controller: rumble, touchpad, touch feedback, alerts, left and right gyro, and *Sleep after* for both controllers. Right gyro is sent to the controller directly because the kernel driver's right gyro switch controls IMU bypass.
- Power: 80% charge limit, power button light and light while asleep.
- Cooling: live CPU temperature and fan RPM, the firmware power profile (read-only when the system manages it), full fan speed, a fan curve editor using Legion Space's temperature points and speeds, and opt-in *Restore my curve at startup*.
- Optional virtual gamepad for software remapping.
