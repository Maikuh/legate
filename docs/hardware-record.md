# Hardware record

What has been observed on real hardware, and what has not. Everything here comes from one handheld. Where the code has changed since a result was observed, the entry says so.

## Test unit

| Item | Value |
|---|---|
| Model | Lenovo Legion Go 83E1 (original), BIOS N3CN40WW |
| OS | CachyOS, kernel `7.3.8-1-cachyos-deckify` |
| Running services | InputPlumber, power-profiles-daemon, steamos-manager (no Handheld Daemon) |
| Controller | USB `17ef:61eb`, XInput, FPS switch in gamepad position. MCU firmware `260422a`, left and right `260310a` |
| Controller interfaces | `hid-lenovo-go` on three HID nodes: IN `82`; OUT/IN `03`/`83` (vendor usage page FFA0, report 5); OUT/IN `04`/`84` |
| Kernel power interfaces | `platform_profile` via `lenovo-wmi-gamezone`; battery `BATT` with `charge_types`; `lenovo_wmi_other` bound but no fan hwmon; CPU power limits all 30 W; `acpi_call` built in |
| Input nodes | InputPlumber keyboard and mouse; the controller's keyboard, mouse and touchpad nodes; no IMU event node |

USB paths, hidraw and event numbers change between boots; the code discovers them each time.

## Feature status

| Feature | Observed | Not yet observed |
|---|---|---|
| Lighting | Presets, Custom by hue/saturation and by hex code change the rings; *Restore brightness after sleep* brings them back after wake (see [Sleep and wake](#sleep-and-wake)) | Time from wake to lit rings, measured |
| Button layout | Reads Swapped when set in Legion Space; off/on writes swap View/Legion L and Menu/Legion R; survives Windows ↔ Linux | Whether a hidraw reply exists for this record |
| Rear mappings | See [Rear buttons](#rear-buttons) | Chords, other pairings, persistence across power cycles, the full Decky edit flow end to end |
| Triggers, dead zones, curves | GETs on both sides (baseline below); writes verified by readback | Physical travel or response after a write |
| Rumble | GET returned High | Tactile effect of changes |
| Rumble mode | Both sides report a value outside 1–5 (shown as no selection) | Effect of choosing a mode |
| Left gyro, right gyro | — | Whether Steam's gyro stops when off; right gyro uses Legate's own command and has not been run |
| Sleep after | — | The unit of the driver value and whether 0 means never |
| Power-button light, light while asleep | Both toggle as labelled | — |
| Charge limit | Through the kernel's `charge_types` (`Long_Life`): charging stops at 80 % and Steam's battery icon switches from a percentage to a check mark | The ACPI fallback, used when the kernel has no `charge_types` |
| Power profile display | Firmware mode follows Steam's profile changes; with the `lenovo-wmi-gamezone` handler the kernel note only appears on a real disagreement | — |
| Fan readout | CPU temperature and fan RPM update; RPM rises with full speed | — |
| Full fan speed | Fan ramps to maximum and back | — |
| Fan curve | Firmware table reads `5 5 5 10 30 55 70 85 100 115` (×75 rpm); Legion Space default written (fan audibly faster, readback matched) and Firmware default restored; fan reached the selected speed at the 55 and 63 °C points at idle; a saved curve survives switching profiles; the firmware reloads its default curve at reboot; with *Restore my curve at startup* on in 0.1.0, the curve was still the firmware default after a reboot (inferred cause: a Legion Space curve still active from an earlier build was recorded as the firmware default, which left nothing to restore; a firmware reset after the boot-time restore would also explain it; both are handled after 0.1.0); with that fix the saved curve was restored after a reboot, confirmed by the panel note and by the Steam notification with the panel closed | Other points under load; re-apply after a later reset; behaviour after sleep |
| Virtual gamepad | — | Everything beyond offline tests |
| Legacy `6182` controller | — | No such hardware tested |

## Rear buttons

These results come from the standalone diagnostic (`py_modules/legion_usb.py --test-rear` and `--test-rear-multi`), which writes through the same protocol code the plugin uses.

- Each of Y1, Y2, Y3, M2 and M3 was assigned to A, produced Xbox A only while held, and was cleared again. Every assignment and clear was acknowledged with status `00`.
- All five held distinct assignments at the same time: Y1 → A, Y2 → B, Y3 → X, M2 → Y, M3 → LB. Each produced exactly its destination during its own hold, with a clean release, on the same HID instance in Windows mode.
- Afterwards all 30 original mapping rows matched again after a driver rebind, and the controller was back in Linux mode.

That establishes nine distinct source/destination pairs, five clears and one concurrent configuration. It does not establish chords, replacing an arbitrary non-zero assignment, the other possible pairs, or persistence across power cycles. M1 and RB were never written.

| Source | Code | Raw byte / mask (decimal / hex) |
|---|---|---|
| A (physical) | `12` | 19 / `80` |
| Y1 | `1c` | 20 / `80` |
| Y2 | `1d` | 20 / `40` |
| Y3 | `1e` | 20 / `20` |
| M2 | `21` | 20 / `08` |
| M3 | `22` | 20 / `04` |

### Why early results looked contradictory

1. A successful SET, a matching GET, an active runtime mapping and Xbox output are four separate facts. The firmware stores a mapping that only emits in the controller's Windows mode, so "Stored A" with no A in game was consistent.
2. Reading the event stream showed no events even for physical A; sampling held state with `EVIOCGKEY` on the physical pad worked. The reason was not established.
3. Report `04` is not always configuration; byte 1 separates configuration, OS mode and live gamepad data. Early scripts threw away the stream that carries the rear buttons.
4. RB and M1 both read target 0 but physically produce RB. Converting every zero target to "Disabled" would be wrong.
5. A fixed time window marked slow holds as failures. The diagnostic now waits up to 10 s for steady output and 6 s for release, and checks the raw source bit.
6. One early M2 clear was followed by an invalid table header; a later independent read matched all 30 rows. Snapshot retries now repeat GETs only.
7. With InputPlumber running, Steam never sees the Xbox pad that firmware mappings emit on (see [architecture.md](architecture.md#inputplumber)).

## Analog baseline

Both sides read identical records before any write: trigger `00 00` (0–100 %), dead zone `00 00` (shown as 1 %), curve `01 00 00 02 00 00` plus nine zero bytes (both points at the origin, kept read-only). See [protocol.md](protocol.md#records) for the encoding.

## Controller OS mode

A watcher saw instance `.003B` report Linux at 0 s and Windows at 9 s, disappear at 16 s, and instance `.003C` report Linux at 17 s: the reset to Linux coincided with the interface being recreated. Which process triggered that rebind was not identified. InputPlumber's Legion Go driver sends no controller writes, so it is not the source.

## Sleep and wake

Observed with `tools/legate-wake-log.py` and a `bpftrace` probe on `led_set_brightness`, 2026-12-18:

- About a second before suspend, Steam's `CLEDController` thread fades ring brightness to 0 through the LED's sysfs `brightness` (19 → 15 → … → 1, then repeated 0s). Effect and colour are left unchanged.
- On every wake the controller drops off USB and re-enumerates, absent for about 2–4 s. The kernel sets the departing LED to 0, and the re-created LED reports brightness 0.
- No later Steam write to the rings followed. The rings stayed dark with effect and colour kept until brightness was set by hand.
- At boot the controller briefly re-enumerated as `17ef:61ed` before returning to `61eb`, while InputPlumber started. The source of that mode change was not identified.

Inferred, not measured: Steam's restore on wake, if it tries one, lands while the LED is absent and is lost.

In the kernel log, one wake showed the disconnect before `PM: suspend exit` with no reset; another showed the USB core's reset (as with `persist`, on by default) and a disconnect 0.95 s later. Inferred: the controller restarts on wake, so host USB settings are unlikely to keep it connected. Not tested.

*Restore brightness after sleep* in 0.3.0 did not restore anything: in the wake logger's record, no ring write followed the wake and the rings stayed at 0 until set by hand. Brightness had been at 0 for 18 minutes and was then set to 50 and 70 less than 15 seconds before the sleep. Inferred cause: 0.3.0 only remembered a value that held for 10 s, polled under the plugin lock that panel writes held, and so still remembered the long 0. The fix after 0.3.0 remembers a value seen on two polls in a row or written by Legate, polls without the lock, and checks the controller's own brightness after wake. With that fix (`0a22de9`) the rings came back after wake, several seconds after the controller reappeared. With `f2b0696`, which writes 0.5 s after the driver binds and fades in over about 0.35 s, the rings faded in and felt faster; the time was not measured.

The panel showed the brightness from before sleep until a change made it read again: it only read the controller when first opened.

## Known gaps

Open questions, roughly in order of value:

- Run the newer, untested features once: left and right gyro in Steam, Sleep after, and whether the curve survives sleep.
- An integration test that drives the compiled UI and the real Python RPCs together against a simulated controller that loses Windows mode on rebind, replaying the five-pair sequence through Decky logic (one SET per change, stale tokens, remounts, panel closing mid-call).
- Show stored versus active state for rear mappings: last observed OS mode, when it was read, and whether physical output was verified.
- Durable, device-bound recovery records for interrupted mapping writes, instead of the plugin's plaintext row snapshots in `/var/tmp`.
- A guided analog capture (raw and evdev, neutral, range, monotonicity) before trusting trigger and stick writes beyond readback.
- Stock SteamOS, other kernels and firmware, and behaviour after OS updates, sleep, reconnect and reboot.
- Gyro as device, IMU bypass and CPU power limits are understood but deliberately not exposed.

## Hardware testing approach

Offline tests, simulated hardware and code inspection come first. A hardware check is worth asking for only when its result changes a decision; it should be one command or one short sequence, restore everything it changes, and produce a summary that can be pasted back. Results are recorded here with the build they came from, and measured results are kept apart from inference.

`tools/legate-check.py --details` is the read-only report of which interfaces each feature uses. The controller diagnostic CLI is described in [tools/README.md](../tools/README.md).
