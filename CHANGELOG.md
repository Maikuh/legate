# Changelog

All notable changes to Legate. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
