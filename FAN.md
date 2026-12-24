# Legate fan control on the original Legion Go

**The custom fan curve only applies in Lenovo's Custom power profile.** In Quiet, Balanced and Performance the firmware uses its own fan behaviour. Handheld Daemon and Legion Space also tie the curve to Custom. On the test unit (8APU1) a saved curve survives switching profiles, but the firmware reloads its default curve at every boot. See [Restore at startup](#restore-at-startup).

## Requirements

- Lenovo 8APU1 (original Legion Go). Other models get no Cooling section.
- `/proc/acpi/call` from the [acpi_call](https://github.com/nix-community/acpi_call) module, built in or loaded. The plugin installs nothing and makes no firmware calls at startup unless _Restore my curve at startup_ is on. See [Requirements](README.md#requirements) for setting it up.

Check from a terminal (read only):

```sh
python3 legate-check.py --details
```

The [requirements check](README.md#check-your-system) reports the model, BIOS, whether `/proc/acpi/call` exists and which tools manage power. If the endpoint is missing, install the `acpi_call` build for your **exact distribution and running kernel** (for example `acpi_call-dkms` with matching headers on Arch-based systems), or leave fan control off. After a kernel update, check again: "Invalid module format" means a build mismatch, and "Key was rejected" means the system requires a signed module.

## Who owns the power profile

| System                                                                                                                                                             | Profile control in Legate                                                                                                                                                                                                                                                                                                                                            |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Kernel exposes a platform profile (`lenovo-wmi-gamezone` under `/sys/class/platform-profile/`; CachyOS and SteamOS with power-profiles-daemon and steamos-manager) | **Read only.** The panel shows the firmware's own mode (what the fan follows), refreshed every 2 s while Cooling is open, and notes when the kernel reports something else. Change it in Steam's Performance settings. Setting a TDP limit there usually puts the firmware in Custom. The plugin refuses to switch the profile itself so it never fights the system. |
| No kernel profile                                                                                                                                                  | Dropdown under Cooling. Switching reads the profile back. It can change platform power limits, noise and battery draw.                                                                                                                                                                                                                                               |

## Edit the curve

The editor mirrors Legion Space's fan page for the original Go. Everything below comes from Legion Space 1.4.4.21 (`constants-*.js`, and `LGSettingFanControl::SetFanTable` and `WinSdk::SetFanTableEx` decompiled with Kuna):

- The firmware stores **fan levels = RPM ÷ 75** (Legion Space computes `round(rpm / 75)`).
- There are nine editable points, labelled with CPU temperatures 45, 50, 55, 63, 69, 72, 75, 80 and 83 °C. The firmware's table indexes them 10–90, and the tenth entry repeats the ninth.
- Each point offers only Legion Space's speeds:

| Point         | Choices (rpm)    |
| ------------- | ---------------- |
| 45, 50, 55 °C | 3300, 3600, 4125 |
| 63 °C         | 4125, 4500       |
| 69 °C         | 4500, 5325       |
| 72 °C         | 5325, 5925, 6525 |
| 75, 80, 83 °C | 5925, 6525, 7500 |

(Legion Space shows 4100, 5300 and 5900 rpm; the stored levels 55, 71 and 79 are ×75 here.)

1. Open **Legate → Cooling → Show power and fan settings**. The **Now** line shows CPU temperature and fan RPM while the section is open.
2. With the profile at **Custom**, press **Edit fan curve**. The current table opens as-is. The first table read that is not one of Legion Space's curves is saved as **Firmware default** (a Legion Space curve can only be one a tool wrote earlier). Another tool's own curve can still be mistaken for it: turn off _Restore my curve at startup_, reboot, then use **Forget firmware default** and open the editor again. On the test unit it is 375, 375, 375, 750, 2250, 4125, 5250, 6375, 7500, 8625 rpm: much quieter at low temperatures than anything Legion Space offers.
3. Pick a **Curve** (Legion Space default, Quietest, Maximum, My curve, Firmware default) or move single points: each point is a slider with one notch per allowed speed. On the firmware default, whose speeds are not among them, a slider sits on the closest notch. Changing a point moves the others onto allowed speeds so the curve keeps rising. Speeds show as percent with rpm: the percent is the firmware level, so 100% is Legion Space's top speed (7500 rpm) and the firmware default reaches 115%. **My curve** appears once you save a curve that is not one of the others, and holds your last such curve, even after you save a preset or Firmware default.
4. **Save fan curve** checks that the table hasn't changed since it was read, writes it, then reads it back. **Discard** returns to the current table. **Done** closes the editor.

Only Legion Space curves or the exact Firmware default can be written. Every Legion Space curve runs the fan at 3300 rpm or more even when cool, so expect more noise than the firmware default. Watch temperatures after a change.

Run only one fan or power tool that writes these settings at a time. The ACPI endpoint shares one response buffer across processes, and Handheld Daemon writes the same table.

## Restore at startup

**Restore my curve at startup** (off by default) keeps the curve you last saved in place. The plugin remembers each curve whose readback verified; saving Firmware default clears it. Every 10 s while the firmware reports Custom with Full fan speed off, it compares the firmware table with the saved curve. After boot it writes the saved curve once if they differ. Later it writes it again only if the firmware has gone back to its own default table (for example after a reset), never over a curve another tool wrote. Every write is verified by readback. Each restore, re-apply or failure also shows as a Steam notification, even when the Legate panel is closed. A failure stops further attempts until the next boot or until the toggle is turned on again. The note under the toggle shows the current state, including when there is nothing to restore yet.

Legion Space does the same from a different trigger. It keeps saved curves on disk (`fanCurve` in its ini) and re-sends the saved curve whenever its Performance settings page loads or refreshes, only in Custom with full speed off, capping levels at 100 and without readback. No write at Windows boot or sign-in was found. Legate's curves never exceed 100, and the firmware's own table (up to 115) is never restored because saving it clears the saved curve.

## Full fan speed

**Full fan speed** (under Cooling) runs the fan at maximum, like Legion Space's Full speed fan mode. It uses Lenovo's Other Mode feature `0x04020000` (`WMAE 0x11` read, `0x12` write, 0 off / 1 on), the call Legion Space's `WinSdk::FullSpeedFanEnableSet` makes, and is confirmed by reading it back. Turn it off to return to the profile and curve. It is separate from the fan table: the Maximum curve is a table, this is an override.

## Method reference

| Operation                                      | Lenovo ACPI method    | Data                                                                                     |
| ---------------------------------------------- | --------------------- | ---------------------------------------------------------------------------------------- |
| Read profile                                   | `\_SB.GZFD.WMAA 0x2D` | 1 Quiet, 2 Balanced, 3 Performance, 255 Custom                                           |
| Switch profile (only without a kernel profile) | `\_SB.GZFD.WMAA 0x2C` | One of the four values                                                                   |
| Read fan table                                 | `\_SB.GZFD.WMAB 0x05` | 88 bytes: count 10, ten 32-bit levels (RPM ÷ 75), count 10, table indexes 10–100         |
| Write fan table                                | `\_SB.GZFD.WMAB 0x06` | 52 bytes: `FF 01`, count 10, ten 16-bit levels, `01`, count 10, ten 16-bit indexes, `00` |

The header and separator bytes (`FF 01`, `01`) follow Legion Space's own `Fan_Set_Table` template. [Handheld Daemon](https://github.com/hhd-dev/adjustor/blob/master/src/adjustor/core/lenovo.py) sends `00 00` and `00` there, with the same layout otherwise. Its "minimum curve" 44, 48, 55, 60, 71, 79, 87, 87, 100, 100 is Legion Space's default template, not a firmware limit. Fan RPM, temperature, charge limit and the power light are documented in [docs/protocol.md](docs/protocol.md).

Tested on the test unit: the profile reads Custom through the kernel, and the firmware table reads back as shown above. Writing Legion Space default (the fan spun up) and restoring Firmware default both worked. The fan hit the selected RPM at the 55 and 63 °C points at idle. The curve survives profile changes and resets at reboot. Other points under load are not measured.
