# Architecture

How Legate is put together and the rules the code follows. Wire formats are in [protocol.md](protocol.md); what has been proven on hardware is in [hardware-record.md](hardware-record.md).

## Scope

Legate is a Decky plugin with controller, lighting, power and fan settings for the original Legion Go (83E1) on SteamOS-style Linux, modelled on what Legion Space offers. It favours the stock kernel, native firmware settings and minimal setup.

- In scope: lighting, vibration, touchpad, gyro, sleep timer, rear-button mapping, trigger travel, stick dead zones and curves, button layout, power-button light, charge limit, fan profile and curve, boost headroom.
- Out of scope: game launcher, resolution and frame limiting, BIOS settings (including UMA frame buffer), firmware updates, Go S and Go 2.
- The optional virtual gamepad is a fallback for software remapping. Native settings never depend on it.
- The implementation is independent of Legion Space's binaries. They were only analysed to learn the protocol; the decompiled output and research notes stay with the maintainer, not in this repository.

## Code map

| Path                                                                | Role                                                                                                                                                          |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `main.py`                                                           | Decky entry point. RPCs under one asyncio `LOCK`, device discovery, settings snapshot, writes, preferences, startup fan restore.                              |
| `py_modules/legion_native.py`                                       | Controller configuration protocol: field table, packet encoding, decoding, validation and the read → write → readback transaction over hidraw.                |
| `py_modules/legion_usb.py`                                          | Direct USB transport (libusb through ctypes): claiming the vendor interface, exchanging reports, and cutting operations short on unload.                      |
| `py_modules/legion_rear.py`                                         | Rear-mapping table operations, OS mode handling, verified firmware versions and recovery files.                                                               |
| `py_modules/legion_buttons.py`                                      | Button codes shared by the modules above, the virtual gamepad and the diagnostic.                                                                             |
| `tools/legate-diagnostic.py`                                        | Command-line controller diagnostic and mapping recovery. Not part of the install archive.                                                                     |
| `py_modules/legion_fan.py`                                          | Lenovo ACPI profile and fan table, Legion Space's curve model.                                                                                                |
| `py_modules/legion_power.py`                                        | Charge limit, power-button lights, full fan speed, CPU and fan telemetry.                                                                                     |
| `py_modules/legion_boost.py`                                        | Boost headroom above Steam's TDP limit.                                                                                                                       |
| `py_modules/legion_input.py`                                        | Optional virtual gamepad (uinput relay with exclusive grab).                                                                                                  |
| `src/store.ts`                                                      | Module-level UI state and RPC wrappers. State lives outside React so Decky remounts keep it.                                                                  |
| `src/index.tsx`                                                     | Panel shell: sections in order, footer with firmware versions.                                                                                                |
| `src/Controller.tsx` · `Device.tsx` · `Cooling.tsx` · `Virtual.tsx` | Back buttons and analog settings; driver controls, lighting and power; cooling; virtual gamepad.                                                              |
| `tests/test_*.py` · `tests/test-ui.mjs`                             | Python tests against simulated sysfs, hidraw, USB and ACPI; UI flow test that renders the compiled bundle with stub Decky components and a simulated backend. |

## Where each setting comes from

The backend prefers kernel interfaces and only falls back to talking to the hardware itself.

| Source                                                               | Used for                                                                                                                              |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `hid-lenovo-go` sysfs                                                | Rumble, touchpad, touch feedback, rumble style and alerts, left gyro, sleep timer, firmware versions, controller OS mode.             |
| LED class (`go:rgb:joystick_rings`)                                  | Lighting effect, brightness, colour.                                                                                                  |
| Controller vendor interface (`17ef:61eb`, usage page FFA0, report 5) | Rear mappings, triggers, dead zones, curves, button layout, right gyro.                                                               |
| Battery `charge_types`                                               | Charge limit when the kernel offers `Long_Life`.                                                                                      |
| `/sys/class/platform-profile/` (`lenovo-wmi-gamezone`)               | Power profile when the kernel manages it. Read only in Legate.                                                                        |
| hwmon (`k10temp`, `lenovo_wmi_other`)                                | CPU temperature; fan RPM when the kernel registers it.                                                                                |
| `lenovo-wmi-other-0` firmware attributes                             | Slow and fast power limits for boost headroom. The sustained limit is read only in Legate.                                            |
| `/proc/acpi/call` (Lenovo `\_SB.GZFD` methods)                       | Fan table, profile without a kernel owner, power-button lights, full fan speed, charge limit and fan RPM fallbacks. LENOVO 83E1 only. |
| Legacy `17ef:6182` output reports                                    | Older controller firmware: send-only presets with no readback.                                                                        |

Sections only appear when their interface exists.

## Write rules

Every hardware write follows the same pattern, and tests enforce it.

1. **Read first.** A write carries the token (raw bytes) of the record the user saw. If the device now holds something else, the write is refused and the user is asked to read again.
2. **One SET.** A SET is never repeated automatically and never resent through another transport, because the first one may have succeeded.
3. **Read back.** The write only counts when a fresh read returns exactly the written value. Readback GETs may retry (60 ms, 0.3 s, 0.6 s); the SET does not.
4. **Confirm elsewhere when needed.** After the button-layout SET the controller stops answering on the claimed interface, so that record is confirmed on a new session after 1 s (`CONFIRM_ON_NEW_SESSION`). An acknowledged write whose readback fails gets the same one fresh-session check before it is reported as unverified.
5. **Unknown formats are read only.** A record that does not decode (an unexpected zero curve, an unknown layout value, a mapping with a target outside the action list) is shown read-only or hidden, never written.
6. **One writer.** All RPCs share one lock, so the startup fan restore, telemetry polling and user writes never interleave on the ACPI buffer or the controller.

## Controller transport

Legate tries hidraw first. The `hid-lenovo-go` driver consumes the controller's replies to commands it does not recognise (its raw event handler returns an error, so HID core never delivers them to hidraw), which makes trigger, dead-zone, curve, mapping and layout GETs time out on hidraw. Feature-status replies (gyro) and zero-status SET acknowledgements do reach hidraw.

On a GET timeout, a settings read falls back to **Direct USB**: Legate claims only the vendor interface through system `libusb-1.0.so.0`, checks bus and address, does the whole batch in one session, releases the interface and checks that `usbhid` and a new hidraw node came back. Claiming the interface rebinds the driver, so input, gyro or lighting can pause for about a second. For that reason:

- reading controller settings is explicit (_Load controller settings_) or opt-in once per session (_Read when panel opens_);
- the right-gyro row in the regular settings refresh reads over hidraw only and is hidden on timeout instead of falling back;
- writes use the transport that produced the current record.

A source-only kernel patch that would let those replies through was drafted during research but never built, installed or committed; it is not needed.

### Controller OS mode

The controller's own Windows/Linux mode is separate from the host OS, XInput mode and the FPS switch. Firmware mappings only emit on the Xbox pad in Windows mode. A driver rebind can reset the mode to Linux; the source of every reset is not known. Before its own Direct USB operations Legate samples the mode and, if Windows was active and Linux appears after release on the same device, requests Windows again and verifies it. There is no background enforcement and no reset when the panel closes.

### InputPlumber

On systems running InputPlumber (CachyOS handheld edition), InputPlumber hides the controller's Xbox pad, reads hidraw interface 2 of `61eb` and gives Steam Y1, Y2, Y3, M2 and M3 as paddles of a virtual Elite controller. Firmware rear mappings would emit on the hidden pad, so Legate hides the rear-mapping editor and the OS mode toggle while InputPlumber runs and points to Steam's paddle remapping instead.

## Kernel driver gap: right gyro

In `hid-lenovo-go` (Linux 7.3 and master) the right controller's `imu_enabled` node is declared with the IMU bypass feature instead of IMU enable, so it reads and writes bypass. Legate does not offer that node. It sends the controller's own feature-status command for right gyro instead (see [protocol.md](protocol.md#feature-status)). The one-line kernel fix is to declare `imu_enabled_right` with `FEATURE_IMU_ENABLE`; it has not been sent upstream.

## Power profile ownership

When the kernel exposes a platform profile, power-profiles-daemon and Steam's performance settings own it. Legate then shows the firmware's own mode read-only (what the fan follows), refreshed every 2 s while Cooling is open, and notes when the `lenovo-wmi-gamezone` handler reports something else. It refuses to switch the profile over ACPI so it never fights the system. The legacy `/sys/firmware/acpi/platform_profile` file is only a fallback, because it reads `custom` whenever the registered handlers disagree.

## Power limit ownership

`steamos-manager` owns the TDP. Its device file for the 83E1 uses `lenovo-wmi-other-0` in the Custom profile: each time Steam sets a TDP it writes that value to `ppt_pl1_spl`, `ppt_pl2_sppt` and `ppt_pl3_fppt`, and it reads back only `ppt_pl1_spl` (read from its source, commit `2c51fc82`). Legate therefore never writes `ppt_pl1_spl` or switches the profile. `legion_boost.py` adds the chosen headroom to the other two, capped at the firmware's maximums, with SPL ≤ SPPT ≤ FPPT.

While a boost is on, `boost_loop` checks every 2 s, under the lock:

- It writes only when each limit holds Steam's flat value or one Legate left there. Anything else belongs to another tool and stays.
- Every write is read back. Three failures in a row, or more than five re-applications at the same TDP within a minute (another tool resetting the limits), stop it until a boost setting changes.
- Turning boost off, or unloading the plugin, puts the flat limits back if they are still Legate's.

## Preferences and startup work

Preferences live in `$DECKY_PLUGIN_SETTINGS_DIR/prefs.json`: `auto_load`, `fan_restore`, `fan_original` (the first fan table read that is not a Legion Space curve, so the firmware's own table can be restored), `boost_slow` and `boost_fast` (watts above the TDP), and `fan_saved` (the last verified curve write, cleared when that was the firmware's own table).

`_main` starts the fan restore loop. While _Restore my curve at startup_ is on it checks every 10 s, under the lock, for firmware Custom with full speed off and compares the table with `fan_saved`. The first time after boot it writes the saved curve if they differ; afterwards only when the table has gone back to the firmware's own (`fan_original`, or any table that is not a Legion Space curve when that is unknown), so it never overwrites another tool's curve. Every write is verified by readback and logged. A failed write stops the loop until the next boot or until the toggle is turned on again. Its status reaches the panel through the telemetry RPC. Writes and failures also raise a Steam toast: the backend emits a `toast` event, which the frontend registers for when Decky loads the plugin (not when the panel opens). Toasts raised before the frontend has loaded are queued (last three) and handed over by the `frontend_ready` RPC it calls at load.

## Errors

Decky Loader's frontend reads `error.error` while its backend sends `error.message`, so plugin exceptions arrive without a message. `store.ts` takes the last line of `pythonTraceback` instead, and every failing RPC is logged with its traceback through `decky.logger`.
