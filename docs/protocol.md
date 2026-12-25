# Protocol reference

Wire formats Legate uses, with the evidence behind each. Byte values are hex unless marked decimal. "Verified" means observed on the test unit (see [hardware-record.md](hardware-record.md)); everything else comes from static analysis of Legion Space 1.4.4.21 or kernel source.

## Controller configuration (`17ef:61eb`)

### Packets

Output reports are 64 bytes on the vendor interface (usage page FFA0, report 5):

```
05 | id | command | subcommand | device | data… | zero padding to byte 63
```

- `id`: `00` MCU configuration, `06` OS mode.
- `device`: `00` unspecified, `03` left controller, `04` right controller.
- Replies use report `04` and echo bytes 1–4; the body starts at byte 5. A SET reply's first body byte is the status (`00` success).
- Input report `04` is not always a reply: byte 1 distinguishes `00` MCU configuration, `06` OS mode and `3c` live gamepad data.

Legate matches replies on bytes 1–4 and length, requires status `00` after a SET and a matching fresh GET (see [architecture.md](architecture.md#write-rules)).

### Records

| Setting                     | GET                   | SET      | Body                                          | Status                                    |
| --------------------------- | --------------------- | -------- | --------------------------------------------- | ----------------------------------------- |
| Trigger travel              | `09 02`               | `0a 02`  | 2 bytes: start %, 100 − full %                | GET verified; writes verified by readback |
| Stick dead zone             | `0b 02`               | `0c 02`  | 2 bytes: dead zone − 1, second byte preserved | GET verified                              |
| Stick curve                 | `0b 03`               | `0c 03`  | `01 x1 y1 02 x2 y2` + 9 zero bytes            | GET verified                              |
| Button mapping (one source) | `11 0b`               | `12 0b`  | `01 source type t1 t2 t3 t4 t5`               | Verified for the rear buttons             |
| Button table (one side)     | `11 0a`               | `12 0a`  | paged rows, see below                         | Verified                                  |
| Button layout               | `11 06` (device `00`) | `12 06`  | 1 byte: `01` Standard, `02` Swapped           | Verified                                  |
| Feature status              | `03 sub`              | `04 sub` | 1 byte, see below                             | Right gyro untested                       |

Examples (prefixes, padded to 64 bytes):

| Operation                             | Bytes                                          |
| ------------------------------------- | ---------------------------------------------- |
| Left trigger, start 5 %, full at 80 % | `05 00 0a 02 03 05 14`                         |
| Right stick dead zone 10 %            | `05 00 0c 02 04 09 ff`                         |
| Left stick curve (30,20) (80,75)      | `05 00 0c 03 03 01 1e 14 02 50 4b`             |
| Read Y1                               | `05 00 11 0b 03 01 1c`                         |
| Y1 sends A                            | `05 00 12 0b 03 01 1c 01 12 00 00 00 00`       |
| Read left table                       | `05 00 11 0a 03 01`                            |
| Clear Y1                              | `05 00 12 0a 03 01 11 01 1c 01 00 00 00 00 00` |
| Read button layout                    | `05 00 11 06 00`                               |
| Swap button layout                    | `05 00 12 06 00 02`                            |
| Read right gyro                       | `05 00 03 05 04`                               |
| Right gyro off                        | `05 00 04 05 04 02`                            |

Notes on the values:

- **Trigger.** The wire stores the two excluded margins, so `00 00` is 0–100 % and start 5 / full 80 is `05 14`. Legion Space's reset is 5–95 % (`05 05`). This is travel, not a response curve.
- **Dead zone.** Legion Space displays byte 0 plus one, so `00 00` shows as 1 %. It writes `ff` as the second byte; Legate preserves whatever the controller holds.
- **Curve.** Two indexed points; Legion Space adds fixed (0,0) and (100,100) endpoints when drawing. The record `01 00 00 02 00 00` (both points at the origin) is what the test unit held; its real response is unmeasured, so Legate shows it read-only. Legion Space's reset is (60,60) (90,90).
- **Mapping rows.** Mode `01` is gamepad mapping. A row is source, type, then five target slots; a simple gamepad action is type `01` with unused slots zero. Source and destination codes match Legion Space's `LRH_*` table (`buttonSetKeys-*.js`): for example A `12`, B `13`, X `14`, Y `15`, LB `16`, RB `18` (24 decimal), Y1 `1c`, Y2 `1d`, Y3 `1e`, M2 `21`, M3 `22`.
- **Clearing a mapping** must use the table operation. In the clear example, `11` means page 1 of 1 and `01` one row. An individual SET with a zero target returns status `01` and leaves the old mapping in place. Legion Space's delete path (`RemoveTemplateKey` → `SetAllKeysMap2`, selector `73`) uses the table form.
- **RB and M1** both read type 1 with target 0, and both physically produce RB on the test unit. Legate labels this "Default (RB)" and keeps both read-only; the firmware reason is unknown.
- **Button layout** swaps View with Legion L and Menu with Legion R (Legion Space's "Switch Button Layout"). It is stored in the controller and survives switching between Windows and Linux. After the SET the controller does not answer on the claimed interface until it is claimed again.

### Feature status

`03`/`04` with subcommand `sub` and a side, body `01` on / `02` off (from `LEGOKZHandle.dll` templates and `hid-lenovo-go`):

| sub  | Feature                                                                                                               | Legate                            |
| ---- | --------------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| `03` | IMU bypass: sensor reporting to Legion Space for calibration and live preview (`SetGyroSensorDataReport2SpaceEnable`) | Not exposed                       |
| `04` | Gamepad data reporting to the OS (global)                                                                             | Not exposed                       |
| `05` | Gyro enable (per side)                                                                                                | Right gyro (left uses the driver) |
| `06` | Temporary gyro enable                                                                                                 | Not exposed                       |
| `07` | Touchpad enable                                                                                                       | Through the driver                |

Other templates from the same table, all reached through the driver or not exposed: gyro as device `05 00 0e 02` (1 off, 2 left stick, 3 right stick, 4 mouse), rumble strength `05 00 06 02` (1–4 = off/low/medium/high), per-side vibration alerts `06 03`, per-side rumble mode `06 04` (1–5 = FPS, racing, standard, SPG, RPG), touch feedback `06 05` and strength `06 06`.

### Live gamepad report

Report `04 3c` (64 bytes, about 125 Hz) carries the physical buttons, including the rear ones. Decimal offsets, hex masks: A byte 19 / `80`; Y1 byte 20 / `80`; Y2 byte 20 / `40`; Y3 byte 20 / `20`; M2 byte 20 / `08`; M3 byte 20 / `04`; wheel click byte 21 / `80`.

Byte 25 is the wheel's scroll: `80` at rest, `81` or `ff` for one report per tick. The sign is unreliable on the test unit (see [hardware-record.md](hardware-record.md#wheel)). The wheel has no row in the button table; Legion Space offers its click as a source (code 31) in FPS mode only.

### Legion Space entry points

For re-deriving any of the above (Legion Space 1.4.4.21, preferred image addresses):

- `SapientiaUsb/LEGOKZHandle.dll`: command table initialiser `0x180016670` (131 entries); sender `0x18003b670` inserts selector and value; PID check `0x1800299e6` (61eb–61ee, usage page FFA0); bulk mapping parser `0x18002ed40`; individual mapping GET/SET `0x180034ce0` / `0x180035040` (selectors `6b`/`74`); table SET selector `73` → `12 0a` at `0x180018f26`; layout selectors `68`/`6f` → `11 06`/`12 06` at `0x180018b53`/`0x180018dc2`.
- `LegionHandle.dll`: trigger getter/setter `0x180061680`/`0x1800616c0`; dead zone `0x18005fc50`/`0x18005fc80`; curve `0x18005fcd0`/`0x18005fd70`; gamepad mapping dispatch `0x180060aa0`; `RemoveTemplateKey` `0x18004ef60`.
- UI: `HTML/LegionGoGameController.js`, `TriggerEcharts-*.js`, `JoystickBack-*.js`, `buttonSetKeys-*.js`, `index-DHGeH2n1.js` (button layout, touchpad and vibration).

## Legacy controller (`17ef:6182`)

Older controller firmware uses a different output format with no readback; Legate sends presets only. Formats follow [Handheld Daemon's notes](https://github.com/hhd-dev/hwinfo/blob/master/devices/legion_go/peripherals/readme.md). Button layout is `05 06 69 04 01 {01,02} 01`, the same Standard/Swapped values as the newer protocol. No 6182 hardware has been tested.

## Lenovo ACPI (`\_SB.GZFD`)

Called through `/proc/acpi/call` on Legion Go 8APU1 only. Every write is followed by a read.

### Profile and fan

| Operation       | Method      | Data                                                                                     | Status                                    |
| --------------- | ----------- | ---------------------------------------------------------------------------------------- | ----------------------------------------- |
| Read profile    | `WMAA 0x2D` | 1 Quiet, 2 Balanced, 3 Performance, 255 Custom                                           | Verified                                  |
| Switch profile  | `WMAA 0x2C` | one of the above                                                                         | Not used when the kernel owns the profile |
| Read fan table  | `WMAB 0x05` | 88 bytes: count 10, ten 32-bit levels, count 10, ten indexes 10–100                      | Verified                                  |
| Write fan table | `WMAB 0x06` | 52 bytes: `FF 01`, count 10, ten 16-bit levels, `01`, count 10, ten 16-bit indexes, `00` | Verified                                  |

Fan level = RPM ÷ 75 (Legion Space `round(rpm / 75)`, divisor at `LegionSetting.dll` `0x1800bf158`). The model, the per-point choices and the write template are in [FAN.md](../FAN.md). Handheld Daemon writes the same layout with `00 00` / `00` separators. Legion Space replays its saved curve from its Performance page getter (`SettingPerformance::GetPerformanceAllInfo`, `LegionSetting.dll` `0x180071c60`, write at `0x180072010`) rather than at boot.

### Other Mode features (`WMAE`)

`WMAE 0 0x11 <feature>` reads, `WMAE 0 0x12 <feature><value>` writes (feature and value as 32-bit little-endian).

| Feature      | Meaning                                                       | Values | Legion Space call                 | Status                                       |
| ------------ | ------------------------------------------------------------- | ------ | --------------------------------- | -------------------------------------------- |
| `0x03010001` | Charge limit (fallback when the kernel has no `charge_types`) | 0 / 1  | `WinSdk::SetPowerChargeLimit`     | Untested; the test unit uses the kernel path |
| `0x04020000` | Full fan speed                                                | 0 / 1  | `WinSdk::FullSpeedFanEnable(Set)` | Verified                                     |
| `0x04030001` | Fan 1 RPM (read only)                                         | RPM    | `WinSdk::GetFanRPM`               | Verified                                     |

The kernel equivalents are battery `charge_types` = `Long_Life` (lenovo-wmi-other power-supply extension) and hwmon `lenovo_wmi_other` `fan1_input`. "80 %" is Legion Space's and Handheld Daemon's wording, not a measurement.

### Power-button light (`WMAF`)

| BIOS              | Read                                                                    | Write                                                                                                                                    |
| ----------------- | ----------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| N3CN32WW or later | `WMAF 0 0x01 0x04` (awake) / `0x24` (asleep); reply byte 1 is the level | `WMAF 0 0x02 b{id}{state}{level}`: awake id `04`, on = state `01` level `02`, off = `00 01`; asleep id `24`, on = `01 03`, off = `00 01` |
| Older             | `WMAF 0 0x01 0x03` (byte 0)                                             | `WMAF 0 0x02 b03{01,00}00`                                                                                                               |

From `LegionSetting.dll` `SettingCustomize::SetPowerLampEffectState` (`setPowerLightEx(4, on, on?2:1)` and `setPowerLightEx(0x24, on, on?3:1)` when `BiosDriverIsG32Version`), otherwise `WinSdk::SetPowerLight`. Handheld Daemon uses the same ids and levels but sends state `00` and switches at BIOS 35; Legate follows Legion Space. Legion Space never sets the sleep light on its own: its single toggle writes both, and its getter makes the sleep light follow the main one, so running Legion Space on Windows undoes a different sleep setting. Both lights are verified on the test unit (BIOS N3CN40WW).

## Kernel interfaces worth knowing

- `lenovo-wmi-other` exposes CPU power limits under `/sys/class/firmware-attributes/lenovo-wmi-other-0/attributes/` (`ppt_pl1_spl`, `ppt_pl2_sppt`, `ppt_pl3_fppt`, `ppt_cpu_cl`). Writes are refused outside the Custom profile. Steam owns the TDP; Legate only raises SPPT and FPPT (see [architecture.md](architecture.md#power-limit-ownership)). Its fan hwmon only registers when the firmware reports fan capability data, which the test unit's firmware does not.
- `hid-lenovo-go` command handling: `id 00` with `GET_VERSION_DATA 02`, `GET/SET_FEATURE_STATUS 03/04`, `GET/SET_MOTOR_CFG 05/06`, `GET/SET_DPI_CFG 07/08`, `SET_TRIGGER_CFG 0a`, `SET_JOYSTICK_CFG 0c`, `SET_GYRO_CFG 0e`, `GET/SET_RGB_CFG 0f/10`, `GET_DEVICE_STATUS a0`. Replies to anything else are dropped before hidraw.
